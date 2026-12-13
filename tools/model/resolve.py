"""Resolve a selection into the repo it describes: every entity it has, all derived."""

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict

from tools.model.abstract import Entity, Ownership, Part, Status
from tools.model.answers import to_answers
from tools.model.kinds import PackageKind
from tools.model.layers import Stack
from tools.model.model import TemplateModel
from tools.model.ports import BackendKind, Capability, Provider
from tools.model.selection import Selection, StackChoice


class PathEntry(BaseModel):
    """One file or directory in the repo, with who may edit it and which entity brings it."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    ownership: Ownership
    owner: str
    purpose: str = ""


class Manifest(BaseModel):
    """What a repo with this selection has. The shape of `.template/model.json`."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    answers: dict[str, object]
    layers: tuple[str, ...]
    capabilities: tuple[str, ...]
    providers: tuple[str, ...]
    backends: tuple[str, ...]
    frontends: dict[str, tuple[str, ...]]
    """Capability -> who reaches it: its interface's audience, and the providers of other
    stacks in this repo whose backend it is."""
    workloads: tuple[str, ...]
    artifacts: tuple[str, ...]
    dev_services: tuple[str, ...]
    gates: tuple[str, ...]
    lifecycles: tuple[str, ...]
    skills: tuple[str, ...]
    verbs: tuple[str, ...]
    paths: tuple[PathEntry, ...]
    problems: tuple[str, ...]
    """Why this selection can't be built as asked (empty for a supported setup)."""
    notes: tuple[str, ...]
    """Members it uses that aren't supported yet."""


@dataclass
class _Draft:
    """What resolving has found so far."""

    layers: list[str] = field(default_factory=lambda: ["core"])
    caps: list[Capability] = field(default_factory=list)
    provs: dict[Provider, str] = field(default_factory=dict)
    """Each selected provider -> its chosen backend."""
    services: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def note(self, what: str, e: Entity) -> None:
        if e.status is not Status.SUPPORTED:
            self.notes.append(f"{what}: {e.status}")


def _offers(model: TemplateModel, stack: Stack, choice: StackChoice, d: _Draft) -> None:
    ports = {c.interface: c for c in model.capabilities if c.stack == stack.id}
    kind = next((k for k in model.package_kinds if k.id == choice.kind), None)
    for iface in dict.fromkeys((*(kind.offers if kind else ()), *choice.offers)):
        port = ports.get(iface)
        if port is None:
            d.problems.append(f"{stack.id} can't offer {iface}")
            continue
        if port.kinds and choice.kind not in port.kinds:
            d.problems.append(f"{stack.id}: offering {iface} isn't allowed for {choice.kind}")
        d.note(f"{stack.id} offers {iface}", port)
        d.caps.append(port)


def _uses(model: TemplateModel, stack: Stack, sel: Selection, d: _Draft) -> None:
    choice = sel.stacks[stack.id]
    ports = {p.interface: p for p in model.providers if p.stack == stack.id}
    backends = {b.id: b for b in model.backends}
    caps = {c.id: c for c in model.capabilities}
    for iface, backend in choice.uses.items():
        port = ports.get(iface)
        if port is None:
            d.problems.append(f"{stack.id} can't use {iface}")
            continue
        if port.kinds and choice.kind not in port.kinds:
            d.problems.append(f"{stack.id}: using {iface} isn't allowed for {choice.kind}")
        d.note(f"{stack.id} uses {iface}", port)
        d.provs[port] = backend
        if backend not in port.backends:
            d.problems.append(f"{stack.id}: {iface} can't use backend {backend}")
            continue
        b = backends[backend]
        d.note(f"{stack.id} uses {iface} on {backend}", b)
        if b.kind is BackendKind.SERVICE and b.service and b.service not in d.services:
            d.services.append(b.service)
        if b.kind is BackendKind.STACK and b.capability:
            cap = caps[b.capability]
            other = sel.stacks.get(cap.stack)
            if other is None or cap.interface not in _offered(model, other):
                d.problems.append(
                    f"{stack.id}: {iface} uses {cap.stack}'s {cap.interface}, not selected"
                )
        d.problems.extend(
            f"{stack.id}: {iface} on {backend} needs {r} too"
            for r in b.requires
            if r not in choice.uses
        )


def _offered(model: TemplateModel, choice: StackChoice) -> set[str]:
    kind = next((k for k in model.package_kinds if k.id == choice.kind), None)
    return set(choice.offers) | set(kind.offers if kind else ())


def _stacks(model: TemplateModel, sel: Selection, d: _Draft) -> None:
    stacks = {s.id: s for s in model.stacks}
    kinds = {k.id: k for k in model.package_kinds}
    for sid, choice in sel.stacks.items():
        stack = stacks.get(sid)
        if stack is None:
            d.problems.append(f"unknown stack {sid}")
            continue
        d.layers.append(sid)
        d.note(f"stack {sid}", stack)
        kind = kinds.get(choice.kind)
        if kind is None or kind.stack != sid:
            d.problems.append(f"{sid}: {choice.kind} is not one of its kinds")
            continue
        d.note(f"{sid} kind {kind.name}", kind)
        _offers(model, stack, choice, d)
        _uses(model, stack, sel, d)


def _parameters(model: TemplateModel, sel: Selection, d: _Draft) -> None:
    kinds = {c.kind for c in sel.stacks.values()}
    params = {p.key: p for p in model.parameters}
    for key, value in sel.parameters.items():
        p = params.get(key)
        if p is None:
            d.problems.append(f"unknown parameter {key}")
            continue
        if p.layer not in d.layers or (p.kinds and not kinds & set(p.kinds)):
            d.problems.append(f"{key} is given, but its layer or kind isn't selected")
        if p.pattern and not re.fullmatch(p.pattern, value):
            d.problems.append(f"{key}: {value!r} doesn't match {p.pattern}")
        if p.choices:
            c = next((c for c in p.choices if c.value == value), None)
            if c is None:
                d.problems.append(f"{key}: {value!r} is not one of {[c.value for c in p.choices]}")
            elif c.status is not Status.SUPPORTED:
                d.notes.append(f"{key}: {value} is {c.status}")
    for p in model.parameters:
        asked = p.layer in d.layers and (not p.kinds or kinds & set(p.kinds))
        if asked and p.default is None and not p.choices and p.key not in sel.parameters:
            d.problems.append(f"{p.key} is required")


def _workloads(model: TemplateModel, sel: Selection, ports: set[str], d: _Draft) -> list[str]:
    found: list[str] = []
    for w in model.workloads:
        choice = sel.stacks.get(w.stack)
        if choice and ports & set(w.hosts) and w.id not in choice.off:
            found.append(w.id)
    switchable = {w.id for w in model.workloads if w.switchable}
    for sid, choice in sel.stacks.items():
        d.problems.extend(
            f"{sid}: {w} can't be turned off" for w in choice.off if w not in switchable
        )
    return found


def _dev_services(model: TemplateModel, workloads: list[str], d: _Draft) -> list[str]:
    named = {w.dev_service for w in model.workloads if w.id in workloads and w.dev_service}
    interfaces = {i.id: i for i in model.interfaces}
    backends = {b.id: b for b in model.backends}
    for port, backend in d.provs.items():
        contract = interfaces[port.interface].contract
        b = backends.get(backend)
        if contract and contract.stand_in and b and b.kind is BackendKind.VENDOR:
            named.add(contract.stand_in)
    return [
        s.id
        for s in model.dev_services
        if s.id in named or (not s.on_demand and s.layer in d.layers)
    ]


def _parts(model: TemplateModel, owners: set[str], d: _Draft) -> list[PathEntry]:
    """Every selected owner's parts, plus those its generated bindings and backends bring."""
    stacks = {s.id: s for s in model.stacks}
    interfaces = {i.id: i for i in model.interfaces}
    backends = {b.id: b for b in model.backends}
    found: list[tuple[Part, str]] = [
        (part, e.id)
        for _, e in model.entities()
        if e.id in owners
        for part in e.parts
        if not part.when or owners & set(part.when)
    ]
    for port, backend in d.provs.items():
        directory = stacks[port.stack].directory
        brought: list[tuple[Part, str]] = []
        gen = interfaces[port.interface].generator(stacks[port.stack].language)
        if port.binding is None and gen:
            brought.extend((part, port.id) for part in gen.parts)
        if backend in backends:
            brought.extend((part, backend) for part in backends[backend].parts)
        found.extend(
            (part.model_copy(update={"path": part.path.replace("<s>/", directory)}), owner)
            for part, owner in brought
        )
    paths: dict[str, PathEntry] = {}
    for part, owner in found:
        if part.path in paths and paths[part.path].owner != owner:
            d.problems.append(f"{part.path} is claimed by {paths[part.path].owner} and {owner}")
            continue
        paths[part.path] = PathEntry(
            path=part.path, ownership=part.ownership, owner=owner, purpose=part.purpose
        )
    return sorted(paths.values(), key=lambda p: p.path)


def _frontends(model: TemplateModel, d: _Draft) -> dict[str, tuple[str, ...]]:
    """Who reaches each selected capability: derived, never declared (Q7)."""
    interfaces = {i.id: i for i in model.interfaces}
    backends = {b.id: b for b in model.backends}
    found: dict[str, tuple[str, ...]] = {}
    for cap in d.caps:
        stacks = [
            p.id
            for p, b in d.provs.items()
            if b in backends
            and backends[b].kind is BackendKind.STACK
            and backends[b].capability == cap.id
        ]
        found[cap.id] = (*interfaces[cap.interface].audience, *stacks)
    return found


def resolve(model: TemplateModel, sel: Selection) -> Manifest:
    """Derive the repo a selection describes.

    Returns:
        The manifest: layers, ports, runtime, operations and paths, with any problems.
    """
    d = _Draft(services=list(sel.services))
    _stacks(model, sel, d)
    unknown = [s for s in d.services if s not in model.ids("services")]
    d.problems.extend(f"unknown service {s}" for s in unknown)
    d.layers.extend(s for s in d.services if s not in unknown)
    _parameters(model, sel, d)
    ports = {c.id for c in d.caps} | {p.id for p in d.provs}
    workloads = _workloads(model, sel, ports, d)
    kinds: list[PackageKind] = [k for k in model.package_kinds if k.id in _kinds(sel)]
    modular = {k.stack for k in kinds if k.has_modules}
    artifacts = [a for k in kinds for a in k.artifacts]
    backends = [b for b in d.provs.values() if b in model.ids("backends")]
    dev_services = _dev_services(model, workloads, d)
    owners = set(d.layers) | ports | set(backends) | set(workloads) | set(artifacts)
    owners |= {k.id for k in kinds} | set(dev_services)
    owners |= {e.id for e in model.examples if e.stack in modular and sel.stacks[e.stack].example}
    owners |= {k.id for k in model.module_kinds if k.stack in modular}
    gates = [g.id for g in model.gates if g.layer in d.layers]
    lifecycles = [lc.id for lc in model.lifecycles if lc.owner in owners]
    skills = [s.id for s in model.skills if s.owner in owners]
    owners |= set(gates) | set(lifecycles) | set(skills)
    return Manifest(
        answers=to_answers(model, sel),
        layers=tuple(d.layers),
        capabilities=tuple(c.id for c in d.caps),
        providers=tuple(p.id for p in d.provs),
        backends=tuple(backends),
        frontends=_frontends(model, d),
        workloads=tuple(workloads),
        artifacts=tuple(artifacts),
        dev_services=tuple(dev_services),
        gates=tuple(gates),
        lifecycles=tuple(lifecycles),
        skills=tuple(skills),
        verbs=tuple(
            v.id for v in model.verbs if v.owner in owners and v.status is Status.SUPPORTED
        ),
        paths=tuple(_parts(model, owners, d)),
        problems=tuple(d.problems),
        notes=tuple(dict.fromkeys(d.notes)),
    )


def _kinds(sel: Selection) -> set[str]:
    return {c.kind for c in sel.stacks.values()}
