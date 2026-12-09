"""Resolve an example setup into the repo it describes: every entity it has, all derived."""

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict

from tools.model.abstract import Status
from tools.model.catalog import Profile, Selection, StackChoice
from tools.model.layers import Stack
from tools.model.model import TemplateModel
from tools.model.ports import BackendKind


class PathEntry(BaseModel):
    """One file or directory in the repo, with who may edit it and which entity brings it."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    ownership: str
    owner: str
    purpose: str = ""


class Manifest(BaseModel):
    """What a repo with this selection has. The shape of `.template/model.json`."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    profile: str
    answers: dict[str, object]
    layers: tuple[str, ...]
    capability_bindings: tuple[str, ...]
    provider_bindings: tuple[str, ...]
    backends: tuple[str, ...]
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
    """Members it uses that aren't supported yet (planned, deferred, new)."""


@dataclass
class _Draft:
    """What resolving has found so far."""

    layers: list[str] = field(default_factory=lambda: ["core"])
    caps: list[str] = field(default_factory=list)
    provs: list[str] = field(default_factory=list)
    backends: list[str] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    answers: dict[str, object] = field(default_factory=dict)


def _capabilities(stack: Stack, choice: StackChoice, d: _Draft) -> None:
    ports = {c.interface: c for c in stack.capabilities}
    for iface in choice.capabilities:
        port = ports.get(iface)
        if port is None:
            d.problems.append(f"{stack.id} can't provide {iface}")
            continue
        if port.kinds and choice.kind not in port.kinds:
            d.problems.append(f"{stack.id}: {iface} isn't allowed for {choice.kind}")
        if port.status is not Status.SUPPORTED:
            d.notes.append(f"{stack.id} provides {iface}: {port.status}")
        if port.binding:
            d.caps.append(port.binding)


def _providers(model: TemplateModel, stack: Stack, sel: Selection, d: _Draft) -> None:
    choice = sel.stacks[stack.id]
    ports = {p.interface: p for p in stack.providers}
    pbind = {b.id: b for b in model.provider_bindings}
    cbind = {b.id: b for b in model.capability_bindings}
    backends = {b.id: b for b in model.backends}
    for iface, backend in choice.providers.items():
        port = ports.get(iface)
        if port is None:
            d.problems.append(f"{stack.id} can't rely on {iface}")
            continue
        if port.kinds and choice.kind not in port.kinds:
            d.problems.append(f"{stack.id}: relying on {iface} isn't allowed for {choice.kind}")
        if port.status is not Status.SUPPORTED:
            d.notes.append(f"{stack.id} relies on {iface}: {port.status}")
        if not port.binding:
            continue
        d.provs.append(port.binding)
        if backend not in pbind[port.binding].backends:
            d.problems.append(f"{stack.id}: {iface} can't use backend {backend}")
            continue
        d.backends.append(backend)
        b = backends[backend]
        if b.kind is BackendKind.SERVICE and b.service and b.service not in d.services:
            d.services.append(b.service)
        if b.kind is BackendKind.STACK and b.capability_binding:
            owner = cbind[b.capability_binding]
            other = sel.stacks.get(owner.stack)
            if other is None or owner.interface not in other.capabilities:
                d.problems.append(
                    f"{stack.id}: {iface} uses {owner.stack}'s {owner.interface}, not selected"
                )


def _stacks(model: TemplateModel, sel: Selection, d: _Draft) -> None:
    stacks = {s.id: s for s in model.stacks}
    for sid, choice in sel.stacks.items():
        stack = stacks.get(sid)
        if stack is None:
            d.problems.append(f"unknown stack {sid}")
            continue
        d.layers.append(sid)
        if stack.status is not Status.SUPPORTED:
            d.notes.append(f"stack {sid} is {stack.status}")
        if choice.kind not in stack.kinds:
            d.problems.append(f"{sid}: kind {choice.kind} is not one of {list(stack.kinds)}")
        d.answers |= {
            f"{sid}_kind": choice.kind.split(".")[-1],
            f"{sid}_capabilities": list(choice.capabilities),
            f"{sid}_providers": dict(choice.providers),
            f"{sid}_workloads": list(choice.workloads),
        }
        _capabilities(stack, choice, d)
        _providers(model, stack, sel, d)


def _workloads(model: TemplateModel, sel: Selection, bindings: set[str], d: _Draft) -> list[str]:
    found: list[str] = []
    for w in model.workloads:
        choice = sel.stacks.get(w.stack)
        if choice is None:
            continue
        hosted = bindings & set(w.hosts)
        if w.derived and hosted:
            found.append(w.id)
        elif w.id.split(".")[-1] in choice.workloads:
            found.append(w.id)
            if not hosted:
                d.problems.append(f"workload {w.id} chosen but none of {list(w.hosts)} selected")
    return found


def _dev_services(model: TemplateModel, workloads: list[str], d: _Draft) -> list[str]:
    stand_ins = {b.id: b.stand_in for b in model.backends}
    found = ["dev"]
    found.extend(w.dev_service for w in model.workloads if w.id in workloads and w.dev_service)
    for s in model.services:
        if s.id in d.services:
            found.extend(s.dev_services)
    found.extend(s for b in d.backends if (s := stand_ins[b]))
    return list(dict.fromkeys(found))


def _parts(model: TemplateModel, owners: set[str]) -> list[PathEntry]:
    found: dict[str, PathEntry] = {}
    for e in model.collection("*owners"):
        if e.id not in owners:
            continue
        for part in e.parts:
            found.setdefault(
                part.path,
                PathEntry(
                    path=part.path, ownership=part.ownership, owner=e.id, purpose=part.purpose
                ),
            )
    return sorted(found.values(), key=lambda p: p.path)


def _paths(model: TemplateModel, m: dict[str, list[str]]) -> list[str]:
    found: list[str] = []
    for layer in (*model.core, *model.stacks, *model.services):
        if layer.id in m["layers"]:
            found.extend((layer.directory, layer.declaration, layer.make_file, layer.docs_page))
    bindings = set(m["capability_bindings"]) | set(m["provider_bindings"])
    for b in (*model.capability_bindings, *model.provider_bindings):
        if b.id in bindings:
            found.extend(b.paths)
            found.extend(p for p in (b.make_file,) if p)
    found.extend(
        b.contract_file for b in model.capability_bindings if b.id in bindings and b.contract_file
    )
    found.extend(d.compose_file for d in model.dev_services if d.id in m["dev_services"])
    found.extend(g.caller for g in model.gates if g.id in m["gates"])
    found.extend(lw.file for lw in model.lifecycle_workflows if lw.lifecycle in m["lifecycles"])
    return sorted(set(found))


def _merge(parts: list[PathEntry], declared: list[str]) -> list[PathEntry]:
    have = {p.path for p in parts}
    extra = [
        PathEntry(path=d, ownership="owned", owner="declared")
        for d in declared
        if d not in have and d not in {".", "python/", "web/", "db/"}
    ]
    return sorted([*parts, *extra], key=lambda p: p.path)


def resolve(model: TemplateModel, profile: Profile) -> Manifest:
    """Derive the repo a profile describes.

    Returns:
        The manifest: layers, bindings, runtime, operations and paths, with any problems.
    """
    sel = profile.selection
    d = _Draft(services=list(sel.services))
    d.answers = {"stacks": sorted(sel.stacks), "services": list(sel.services)}
    _stacks(model, sel, d)
    d.layers.extend(sorted(set(d.services)))
    bindings = set(d.caps) | set(d.provs)
    workloads = _workloads(model, sel, bindings, d)
    kinds = {k.id: k for k in model.package_kinds}
    artifacts = [a for c in sel.stacks.values() if c.kind in kinds for a in kinds[c.kind].artifacts]
    apps = {s for s, c in sel.stacks.items() if c.kind.endswith(".app")}
    owners = set(d.layers) | bindings | set(workloads) | set(artifacts)
    owners |= {c.kind for c in sel.stacks.values()}
    owners |= {e.id for e in model.examples if e.stack in apps}
    owners |= {k.id for k in model.module_kinds if k.stack in apps}
    m: dict[str, list[str]] = {
        "layers": d.layers,
        "capability_bindings": d.caps,
        "provider_bindings": d.provs,
        "dev_services": _dev_services(model, workloads, d),
        "gates": [g.id for g in model.gates if g.layer in d.layers],
        "lifecycles": [lc.id for lc in model.lifecycles if lc.owner in owners],
    }
    return Manifest(
        profile=profile.id,
        answers=d.answers,
        layers=tuple(d.layers),
        capability_bindings=tuple(d.caps),
        provider_bindings=tuple(d.provs),
        backends=tuple(d.backends),
        workloads=tuple(workloads),
        artifacts=tuple(artifacts),
        dev_services=tuple(m["dev_services"]),
        gates=tuple(m["gates"]),
        lifecycles=tuple(m["lifecycles"]),
        skills=tuple(s.id for s in model.skills if s.owner in owners),
        verbs=tuple(
            v.id for v in model.verbs if v.owner in owners and v.status is not Status.PLANNED
        ),
        paths=tuple(_merge(_parts(model, owners), _paths(model, m))),
        problems=tuple(d.problems),
        notes=tuple(dict.fromkeys(d.notes)),
    )
