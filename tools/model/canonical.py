"""The canonical-selection check: what a selection must be before it is resolved or written.

A selection is canonical when every member it names exists where it names it, every choice is
one the model allows, and nothing the model implies is spelled out (a kind's own offers, a
service a backend brings). `resolve` and `answers` run this first and report its problems; they
never raise on a bad selection. Planned and deferred members are canonical (resolve notes them);
refused ones are not.
"""

import re

from jinja2.sandbox import SandboxedEnvironment

from tools.model.abstract import Status
from tools.model.kinds import PackageKind
from tools.model.model import TemplateModel
from tools.model.ports import BackendSource
from tools.model.selection import Selection, StackChoice


def kind_of(model: TemplateModel, sid: str, choice: StackChoice) -> PackageKind | None:
    """The stack's package kind the choice names, if it is one of that stack's."""
    return next((k for k in model.package_kinds if k.id == choice.kind and k.stack == sid), None)


def offered(model: TemplateModel, sid: str, choice: StackChoice) -> list[str]:
    """Every interface the stack offers: its kind's, then the chosen ones."""
    kind = kind_of(model, sid, choice)
    return list(dict.fromkeys((*(kind.offers if kind else ()), *choice.offers)))


def active_ports(model: TemplateModel, sid: str, choice: StackChoice) -> set[str]:
    """The ids of the stack's selected ports."""
    offers = set(offered(model, sid, choice))
    ports = {c.id for c in model.capabilities if c.stack == sid and c.interface in offers}
    return ports | {p.id for p in model.providers if p.stack == sid and p.interface in choice.uses}


def implied_services(model: TemplateModel, sel: Selection) -> list[str]:
    """The services the chosen backends bring."""
    backends = {b.id: b for b in model.backends}
    return list(
        dict.fromkeys(
            b.service
            for c in sel.stacks.values()
            for bid in c.uses.values()
            if (b := backends.get(bid)) and b.source is BackendSource.SERVICE and b.service
        )
    )


def problems(model: TemplateModel, sel: Selection) -> list[str]:
    """Why a selection isn't canonical.

    Returns:
        One line per problem; empty when the selection can be resolved and written.
    """
    found: list[str] = []
    stacks = {s.id: s for s in model.stacks}
    for sid, choice in sel.stacks.items():
        if sid not in stacks:
            found.append(f"unknown stack {sid}")
        elif stacks[sid].status is Status.REFUSED:
            found.append(f"stack {sid} is refused: {stacks[sid].summary}")
        elif (kind := kind_of(model, sid, choice)) is None:
            found.append(f"{sid}: {choice.kind} is not one of its kinds")
        else:
            found.extend(_stack(model, sid, choice, kind, sel))
    services = model.ids("services")
    implied = implied_services(model, sel)
    for s in sel.services:
        if s not in services:
            found.append(f"unknown service {s}")
        elif s in implied:
            found.append(f"service {s} is implied by a backend; don't list it")
    found.extend(_parameters(model, sel))
    return found


def _stack(
    model: TemplateModel, sid: str, choice: StackChoice, kind: PackageKind, sel: Selection
) -> list[str]:
    found = _offers(model, sid, choice, kind) + _uses(model, sid, choice, kind, sel)
    active = active_ports(model, sid, choice)
    for wid in choice.off:
        w = next((w for w in model.workloads if w.id == wid and w.stack == sid), None)
        if w is None or not w.switchable:
            found.append(f"{sid}: {wid} isn't a switchable workload of {sid}")
        elif not active & set(w.hosts):
            found.append(f"{sid}: {wid} is off, but nothing it hosts is selected")
    if not choice.example and not kind.has_modules:
        found.append(f"{sid}: {kind.name} has no example to turn off")
    return found


def _offers(model: TemplateModel, sid: str, choice: StackChoice, kind: PackageKind) -> list[str]:
    found: list[str] = []
    caps = {c.interface: c for c in model.capabilities if c.stack == sid}
    for iface in choice.offers:
        cap = caps.get(iface)
        if cap is None:
            found.append(f"{sid} can't offer {iface}")
        elif iface in kind.offers:
            found.append(f"{sid}: {kind.name} always offers {iface}; don't list it")
        elif cap.kinds and kind.id not in cap.kinds:
            found.append(f"{sid}: offering {iface} isn't allowed for {kind.id}")
        elif cap.status is Status.REFUSED:
            found.append(f"{sid}: offering {iface} is refused")
    if len(set(choice.offers)) != len(choice.offers):
        found.append(f"{sid}: an offer is listed twice")
    return found


def _uses(
    model: TemplateModel, sid: str, choice: StackChoice, kind: PackageKind, sel: Selection
) -> list[str]:
    found: list[str] = []
    provs = {p.interface: p for p in model.providers if p.stack == sid}
    backends = {b.id: b for b in model.backends}
    caps = {c.id: c for c in model.capabilities}
    for iface, bid in choice.uses.items():
        port = provs.get(iface)
        if port is None:
            found.append(f"{sid} can't use {iface}")
            continue
        if port.kinds and kind.id not in port.kinds:
            found.append(f"{sid}: using {iface} isn't allowed for {kind.id}")
        if bid not in port.backends:
            found.append(f"{sid}: {iface} can't use backend {bid}")
            continue
        b = backends[bid]
        found.extend(
            f"{sid}: {iface} on {bid} needs {r} too" for r in b.requires if r not in choice.uses
        )
        if b.source is BackendSource.STACK and b.capability:
            cap = caps[b.capability]
            other = sel.stacks.get(cap.stack)
            if other is None or cap.interface not in offered(model, cap.stack, other):
                found.append(f"{sid}: {iface} uses {cap.stack}'s {cap.interface}, not selected")
    return found


def _parameters(model: TemplateModel, sel: Selection) -> list[str]:
    found: list[str] = []
    layers = {"core", *sel.stacks, *sel.services, *implied_services(model, sel)}
    kinds = {c.kind for c in sel.stacks.values()}
    params = {p.key: p for p in model.parameters}
    for key, value in sel.parameters.items():
        p = params.get(key)
        if p is None:
            found.append(f"unknown parameter {key}")
            continue
        if p.layer not in layers or (p.kinds and not kinds & set(p.kinds)):
            found.append(f"{key} is given, but its layer or kind isn't selected")
        if p.pattern and not re.fullmatch(p.pattern, value):
            found.append(f"{key}: {value!r} doesn't match {p.pattern}")
        if p.choices and value not in [c.value for c in p.choices]:
            found.append(f"{key}: {value!r} is not one of {[c.value for c in p.choices]}")
    for p in model.parameters:
        asked = p.layer in layers and (not p.kinds or kinds & set(p.kinds))
        if asked and p.default is None and not p.choices and p.key not in sel.parameters:
            found.append(f"{p.key} is required")
    return found


def parameter(model: TemplateModel, sel: Selection, key: str) -> str | None:
    """A parameter's value: as given, else its default rendered as copier renders it.

    Returns:
        The value, or None when it has neither.
    """
    if key in sel.parameters:
        return sel.parameters[key]
    p = next((p for p in model.parameters if p.key == key), None)
    if p is None or p.default is None:
        return None
    env = SandboxedEnvironment(autoescape=False)  # a file path, not HTML
    return env.from_string(p.default).render(**sel.parameters)
