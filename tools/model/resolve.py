"""Resolve a selection into the repo it describes: every entity it has, all derived."""

from pydantic import BaseModel, ConfigDict

from tools.model.abstract import Entity, Ownership, Part, Status
from tools.model.answers import to_answers
from tools.model.canonical import active_ports, implied_services, kind_of, offered
from tools.model.contracts import Audience
from tools.model.model import TemplateModel
from tools.model.ports import BackendSource, Provider
from tools.model.selection import Selection


class PathEntry(BaseModel):
    """One file or directory in the repo, with who may edit it and which entity brings it."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    ownership: Ownership
    owner: str
    purpose: str = ""
    excludes: tuple[str, ...] = ()
    """For a directory: the paths under it that are not its owner's (whether present or not)."""


class Reach(BaseModel):
    """Who reaches a capability: from outside the repo, and from its other stacks."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    audience: tuple[Audience, ...]
    """Its interface's audience."""
    providers: tuple[str, ...]
    """Providers of other stacks in this repo whose backend it is."""


class Manifest(BaseModel):
    """What a repo with this selection has. The shape of `.template/model.json`."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    answers: dict[str, object]
    layers: tuple[str, ...]
    capabilities: tuple[str, ...]
    providers: tuple[str, ...]
    backends: tuple[str, ...]
    frontends: dict[str, Reach]
    """Capability -> who reaches it (derived, Q7)."""
    workloads: tuple[str, ...]
    artifacts: tuple[str, ...]
    dev_services: tuple[str, ...]
    gates: tuple[str, ...]
    lifecycles: tuple[str, ...]
    skills: tuple[str, ...]
    verbs: tuple[str, ...]
    paths: tuple[PathEntry, ...]
    problems: tuple[str, ...]
    """Why this selection can't be built as asked; when there are any, nothing else is set."""
    notes: tuple[str, ...]
    """Members it uses that aren't supported yet."""


def _refused(problems: list[str]) -> Manifest:
    return Manifest(
        answers={},
        layers=(),
        capabilities=(),
        providers=(),
        backends=(),
        frontends={},
        workloads=(),
        artifacts=(),
        dev_services=(),
        gates=(),
        lifecycles=(),
        skills=(),
        verbs=(),
        paths=(),
        problems=tuple(problems),
        notes=(),
    )


def _ports(model: TemplateModel, sel: Selection) -> tuple[list[str], dict[Provider, str]]:
    """The selected capabilities' ids, and each selected provider with its backend."""
    caps: list[str] = []
    provs: dict[Provider, str] = {}
    for sid, choice in sel.stacks.items():
        offers = offered(model, sid, choice)
        caps += [
            c.id for i in offers for c in model.capabilities if c.stack == sid and c.interface == i
        ]
        provs |= {
            p: choice.uses[p.interface]
            for p in model.providers
            if p.stack == sid and p.interface in choice.uses
        }
    return caps, provs


def _parts(
    model: TemplateModel, owners: set[str], provs: dict[Provider, str], package: str
) -> list[PathEntry]:
    """Every selected owner's parts, its generated bindings' and its backends', each once.

    `when` filters them all alike; `<package>` becomes the package name.
    """
    found: list[tuple[Part, str]] = [
        (part, e.id)
        for name, e in model.entities()
        if e.id in owners and name != "backends"
        for part in e.parts
    ]
    for port, backend in provs.items():
        found += model.brought(port, backend)
    paths: dict[str, PathEntry] = {}
    for part, owner in found:
        if part.when and not owners & set(part.when):
            continue
        path = part.path.replace("<package>", package)
        paths.setdefault(
            path,
            PathEntry(
                path=path,
                ownership=part.ownership,
                owner=owner,
                purpose=part.purpose,
                excludes=tuple(x.replace("<package>", package) for x in part.excludes),
            ),
        )
    return sorted(paths.values(), key=lambda p: p.path)


def _frontends(
    model: TemplateModel, caps: list[str], provs: dict[Provider, str]
) -> dict[str, Reach]:
    """Who reaches each selected capability: derived, never declared (Q7)."""
    interfaces = {i.id: i for i in model.interfaces}
    backends = {b.id: b for b in model.backends}
    found: dict[str, Reach] = {}
    for c in (c for c in model.capabilities if c.id in caps):
        others = tuple(
            p.id
            for p, b in provs.items()
            if backends[b].source is BackendSource.STACK and backends[b].capability == c.id
        )
        found[c.id] = Reach(audience=interfaces[c.interface].audience, providers=others)
    return found


def _notes(model: TemplateModel, owners: set[str], sel: Selection) -> list[str]:
    notes = [
        f"{e.id} is {e.status}"
        for _, e in model.entities()
        if e.id in owners and e.status is not Status.SUPPORTED
    ]
    params = {p.key: p for p in model.parameters}
    for key, value in sel.parameters.items():
        c = next((c for c in params[key].choices if c.value == value), None)
        if c and c.status is not Status.SUPPORTED:
            notes.append(f"{key}: {value} is {c.status}")
    return notes


def _when(e: Entity, owners: set[str]) -> bool:
    when = getattr(e, "when", ())
    return not when or bool(owners & set(when))


def _runtime(
    model: TemplateModel, sel: Selection, layers: list[str], provs: dict[Provider, str]
) -> tuple[list[str], list[str]]:
    """The workloads that run, and the dev services the checkout starts."""
    workloads = [
        w.id
        for w in model.workloads
        if w.stack in sel.stacks
        and active_ports(model, w.stack, sel.stacks[w.stack]) & set(w.hosts)
        and w.id not in sel.stacks[w.stack].off
    ]
    interfaces = {i.id: i for i in model.interfaces}
    backends = {b.id: b for b in model.backends}
    named = {w.dev_service for w in model.workloads if w.id in workloads and w.dev_service}
    for p, b in provs.items():
        contract = interfaces[p.interface].contract
        if backends[b].source is BackendSource.VENDOR and contract and contract.stand_in:
            named.add(contract.stand_in)
    dev_services = [
        d.id for d in model.dev_services if d.id in named or (not d.on_demand and d.layer in layers)
    ]
    return workloads, dev_services


def resolve(model: TemplateModel, sel: Selection) -> Manifest:
    """Derive the repo a selection describes. It never raises on a bad selection.

    Returns:
        The manifest: layers, ports, runtime, operations and paths; or, for a selection that
        isn't canonical, only its problems.
    """
    answers, problems = to_answers(model, sel)
    if problems:
        return _refused(problems)
    layers = ["core", *sel.stacks, *dict.fromkeys((*implied_services(model, sel), *sel.services))]
    caps, provs = _ports(model, sel)
    workloads, dev_services = _runtime(model, sel, layers, provs)
    kinds = [k for sid, c in sel.stacks.items() if (k := kind_of(model, sid, c))]
    artifacts = list(dict.fromkeys(a for k in kinds for a in k.artifacts))
    modular = {k.stack for k in kinds if k.has_modules}
    owners = {*layers, *caps, *(p.id for p in provs), *provs.values(), *workloads, *artifacts}
    owners |= {k.id for k in kinds} | set(dev_services)
    owners |= {e.id for e in model.examples if e.stack in modular and sel.stacks[e.stack].example}
    owners |= {s.id for s in model.scaffolds if s.stack in modular}
    gates = [g.id for g in model.gates if g.layer in layers and _when(g, owners)]
    lifecycles = [x.id for x in model.lifecycles if x.owner in owners and _when(x, owners)]
    skills = [x.id for x in model.skills if x.owner in owners and _when(x, owners)]
    verbs = [
        v.id
        for v in model.verbs
        if v.owner in owners and _when(v, owners) and v.status is Status.SUPPORTED
    ]
    package = sel.parameters.get(
        "package_name", sel.parameters.get("project_name", "").replace("-", "_")
    )
    paths = _parts(model, owners | {*gates, *lifecycles, *skills}, provs, package)
    return Manifest(
        answers=answers,
        layers=tuple(layers),
        capabilities=tuple(caps),
        providers=tuple(p.id for p in provs),
        backends=tuple(dict.fromkeys(provs.values())),
        frontends=_frontends(model, caps, provs),
        workloads=tuple(workloads),
        artifacts=tuple(artifacts),
        dev_services=tuple(dev_services),
        gates=tuple(gates),
        lifecycles=tuple(lifecycles),
        skills=tuple(skills),
        verbs=tuple(verbs),
        paths=tuple(paths),
        problems=(),
        notes=tuple(dict.fromkeys(_notes(model, owners, sel))),
    )
