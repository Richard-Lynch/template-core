"""The root: every collection, with the checks that make the model whole.

`TemplateModel` refuses ids, ports, kind names, backend choices and answer keys that repeat;
references that don't resolve or point at the wrong sort of member; ports that meet an
interface the wrong way or are supported without a binding or a supported interface; backends
of the wrong shape; paths or subtrees two owners claim; gates with more than the one required
check; artifacts and examples without their verbs; and any supported stack that leaves an
interface undeclared in a direction it allows.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from tools.model.abstract import Entity, Part, Status
from tools.model.code import Example, Ring, Scaffold
from tools.model.contracts import Direction, Interface
from tools.model.kinds import PackageKind
from tools.model.layers import Core, Service, Stack
from tools.model.operations import Gate, Lifecycle, OutOfBand, Skill, Verb, VerbRole
from tools.model.ports import Backend, BackendSource, Capability, Provider
from tools.model.runtime import Artifact, DevService, Workload
from tools.model.selection import Constant, Parameter, Profile

# What a selection brings, in the order `resolve` finds it: verbs, lifecycles, skills and parts
# may only hang on these, so resolving needs no second pass.
SELECTORS = (
    "core",
    "stacks",
    "services",
    "package_kinds",
    "capabilities",
    "providers",
    "backends",
    "artifacts",
    "workloads",
    "dev_services",
    "scaffolds",
    "examples",
)
# Collections a reference may point into besides the plain ones.
VIRTUAL = {
    "*layers": ("core", "stacks", "services"),
    "*ports": ("capabilities", "providers"),
    "*selectors": SELECTORS,
    "*owners": (*SELECTORS, "gates", "lifecycles", "skills"),
}


def answer_key(*parts: str) -> str:
    """An answers-file key from its parts: `answer_key("web", "rest", "backend")`.

    Returns:
        The parts joined by `_`, with `-` as `_`.
    """
    return "_".join(p.replace("-", "_") for p in parts)


def expand(part: Part, directory: str) -> Part:
    """A generator's or backend's part, placed in the stack at `directory`.

    Returns:
        The part with `<s>/` replaced.
    """
    return part.model_copy(update={"path": part.path.replace("<s>/", directory)})


class TemplateModel(BaseModel):
    """Everything template-core knows about the repos it makes.

    In the order a person thinks: the contracts, the values every repo shares or gives, the
    layers, what a package is, what it offers and uses, what runs, how its code is shaped, how
    it is operated, and the example setups.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    interfaces: tuple[Interface, ...]
    constants: tuple[Constant, ...]
    parameters: tuple[Parameter, ...]
    core: tuple[Core, ...]
    stacks: tuple[Stack, ...]
    services: tuple[Service, ...]
    package_kinds: tuple[PackageKind, ...]
    capabilities: tuple[Capability, ...]
    providers: tuple[Provider, ...]
    backends: tuple[Backend, ...]
    artifacts: tuple[Artifact, ...]
    workloads: tuple[Workload, ...]
    dev_services: tuple[DevService, ...]
    rings: tuple[Ring, ...]
    scaffolds: tuple[Scaffold, ...]
    examples: tuple[Example, ...]
    verbs: tuple[Verb, ...]
    gates: tuple[Gate, ...]
    lifecycles: tuple[Lifecycle, ...]
    out_of_band: tuple[OutOfBand, ...]
    skills: tuple[Skill, ...]
    profiles: tuple[Profile, ...]

    def collection(self, name: str) -> tuple[Entity, ...]:
        names = VIRTUAL.get(name, (name,))
        found: list[Entity] = []
        for n in names:
            found.extend(getattr(self, n))
        return tuple(found)

    def ids(self, name: str) -> set[str]:
        return {e.id for e in self.collection(name)}

    def entities(self) -> Iterator[tuple[str, Entity]]:
        for name in type(self).model_fields:
            for e in getattr(self, name):
                yield name, e

    def brought(self, provider: Provider, backend: str | None = None) -> list[tuple[Part, str]]:
        """The parts a provider brings beyond its own, placed in its stack.

        Those of its generated binding, and of its backend (`backend`, or every one it lists).

        Returns:
            Each part with the id of the entity that owns it (the provider, or the backend).
        """
        stack = next((s for s in self.stacks if s.id == provider.stack), None)
        iface = next((i for i in self.interfaces if i.id == provider.interface), None)
        found: list[tuple[Part, str]] = []
        if stack is None or iface is None:
            return found  # a dangling reference, which `_references` reports
        gen = iface.generator(stack.language)
        if provider.binding is None and gen:
            found.extend((expand(p, stack.directory), provider.id) for p in gen.parts)
        backends = {b.id: b for b in self.backends}
        for b in (backend,) if backend else provider.backends:
            if b in backends:
                found.extend((expand(p, stack.directory), b) for p in backends[b].parts)
        return found

    def all_parts(self) -> Iterator[tuple[Part, str]]:
        """Every part any selection can bring, with its owner's id, placed in its stack."""
        for name, e in self.entities():
            if name != "backends":
                yield from ((p, e.id) for p in e.parts)
        seen: set[tuple[str, str]] = set()
        for prov in self.providers:
            for part, owner in self.brought(prov):
                if (part.path, owner) not in seen:
                    seen.add((part.path, owner))
                    yield part, owner

    def answer_keys(self) -> list[str]:
        """Every key the generated questions use, constants' hidden ones too.

        Repeats mean two members collide.
        """
        keys = [c.key for c in self.constants] + [p.key for p in self.parameters]
        keys += ["stacks", "services"]
        for s in self.stacks:
            keys += [answer_key(s.id, k) for k in ("kind", "offers", "uses", "example")]
            keys += [
                answer_key(s.id, p.interface, "backend") for p in self.providers if p.stack == s.id
            ]
            keys += [
                answer_key(s.id, w.name) for w in self.workloads if w.stack == s.id and w.switchable
            ]
        return keys

    @model_validator(mode="after")
    def _whole(self) -> Self:
        # The other checks look members up by reference: run them only on a model whose
        # references resolve.
        problems = [*self._unique(), *self._references()] or [
            *self._ports(),
            *self._backends(),
            *self._exhaustive(),
            *self._overlaps(),
            *self._operations(),
        ]
        if problems:
            raise ValueError("the model is not whole:\n- " + "\n- ".join(problems))
        return self

    def _unique(self) -> Iterator[str]:
        where: dict[str, list[str]] = defaultdict(list)
        for name, e in self.entities():
            where[e.id].append(name)
        yield from (
            f"id {eid} is used more than once: {', '.join(names)}"
            for eid, names in where.items()
            if len(names) > 1
        )
        scoped = {
            "port": [
                (p.stack, type(p).__name__, p.interface)
                for p in (*self.capabilities, *self.providers)
            ],
            "kind name": [(k.stack, k.name) for k in self.package_kinds],
            "backend choice": [(b.interface, b.choice) for b in self.backends],
            "workload name": [(w.stack, w.name) for w in self.workloads],
            "answer key": [(k,) for k in self.answer_keys()],
        }
        for what, items in scoped.items():
            yield from (
                f"{what} {'/'.join(i)} is declared more than once"
                for i, n in Counter(items).items()
                if n > 1
            )

    def _references(self) -> Iterator[str]:
        for where, e in self.entities():
            for field, target in type(e).refs.items():
                value = getattr(e, field)
                if value is None:
                    continue
                values = [value] if isinstance(value, str) else [str(v) for v in value]
                known = self.ids(target)
                yield from (
                    f"{where} {e.id}.{field}: {v} is not in {target}"
                    for v in values
                    if v not in known
                )
        selectors = self.ids("*selectors")
        for part, owner in self.all_parts():
            yield from (
                f"{owner}: part {part.path} is rendered when {w}, which nothing selects"
                for w in part.when
                if w not in selectors
            )
        stand_ins = self.ids("dev_services")
        for i in self.interfaces:
            if i.contract and i.contract.stand_in and i.contract.stand_in not in stand_ins:
                yield f"interface {i.id}: stand-in {i.contract.stand_in} is not a dev service"

    def _ports(self) -> Iterator[str]:
        interfaces = {i.id: i for i in self.interfaces}
        stacks = {s.id: s for s in self.stacks}
        kinds = {k.id: k for k in self.package_kinds}
        backends = {b.id: b for b in self.backends}
        for port, direction in (
            *((c, Direction.OFFER) for c in self.capabilities),
            *((p, Direction.USE) for p in self.providers),
        ):
            iface = interfaces[port.interface]
            if direction not in iface.directions:
                yield f"{port.id}: {iface.id} can't be {direction}d"
            yield from (
                f"{port.id}: kind {k} is another stack's"
                for k in port.kinds
                if kinds[k].stack != port.stack
            )
            if port.status is Status.SUPPORTED:
                yield from self._supported(port, iface, stacks[port.stack], backends)
        for p in self.providers:
            yield from (
                f"{p.id}: backend {b} speaks {backends[b].interface}, not {p.interface}"
                for b in p.backends
                if backends[b].interface != p.interface
            )
        caps = {(c.stack, c.interface): c for c in self.capabilities}
        for k in self.package_kinds:
            for i in k.offers:
                cap = caps.get((k.stack, i))
                if cap is None:
                    yield f"{k.id}: offers {i}, which {k.stack} has no capability for"
                elif cap.kinds and k.id not in cap.kinds:
                    yield f"{k.id}: offers {i}, which {cap.id} doesn't allow for it"

    @staticmethod
    def _supported(
        port: Capability | Provider, iface: Interface, stack: Stack, backends: dict[str, Backend]
    ) -> Iterator[str]:
        if iface.status is not Status.SUPPORTED:
            yield f"{port.id}: supported, but {iface.id} is {iface.status}"
        if port.binding:
            pass
        elif isinstance(port, Capability):
            yield f"{port.id}: supported with no binding"
        elif iface.generator(stack.language) is None:
            yield f"{port.id}: no binding, and {iface.id} has no {stack.language} generator"
        if isinstance(port, Provider) and not any(
            backends[b].status is Status.SUPPORTED for b in port.backends
        ):
            yield f"{port.id}: supported with no supported backend"

    def _backends(self) -> Iterator[str]:
        interfaces = {i.id: i for i in self.interfaces}
        caps = {c.id: c for c in self.capabilities}
        services = {s.id: s for s in self.services}
        for b in self.backends:
            named = {"service": b.service, "capability": b.capability}
            wants = {
                BackendSource.SERVICE: "service",
                BackendSource.STACK: "capability",
            }.get(b.source)
            yield from (
                f"backend {b.id}: a {b.source} backend {'names' if f == wants else 'has no'} {f}"
                for f, v in named.items()
                if (f == wants) != (v is not None)
            )
            if b.capability in caps and caps[b.capability].interface != b.interface:
                yield f"backend {b.id}: {b.capability} doesn't speak {b.interface}"
            if b.status is not Status.SUPPORTED:
                continue
            target = services.get(b.service or "") or caps.get(b.capability or "")
            if target and target.status is not Status.SUPPORTED:
                yield f"backend {b.id}: supported, but {target.id} is {target.status}"
            sourced = b.source in {BackendSource.VENDOR, BackendSource.EXTERNAL}
            if sourced and interfaces[b.interface].contract is None:
                yield f"backend {b.id}: {b.source}, but {b.interface} has no contract"

    def _exhaustive(self) -> Iterator[str]:
        offered = {(c.stack, c.interface) for c in self.capabilities}
        used = {(p.stack, p.interface) for p in self.providers}
        for s in self.stacks:
            both = {i for i in s.not_offered if (s.id, i) in offered}
            both |= {i for i in s.not_used if (s.id, i) in used}
            yield from (f"{s.id}: {x} is both declared and n/a" for x in sorted(both))
            if s.status is not Status.SUPPORTED:
                continue
            for i in self.interfaces:
                if Direction.OFFER in i.directions and not (
                    (s.id, i.id) in offered or i.id in s.not_offered
                ):
                    yield f"{s.id}: offer {i.id} is undeclared (a capability, or n/a + reason)"
                if Direction.USE in i.directions and not (
                    (s.id, i.id) in used or i.id in s.not_used
                ):
                    yield f"{s.id}: use {i.id} is undeclared (a provider, or n/a + reason)"

    def _overlaps(self) -> Iterator[str]:
        """A path, or a path under another's directory, has one owner.

        Two kinds of one stack may share a path (a repo has only one of them); a directory
        names, in `excludes`, the paths under it other owners bring.
        """
        kinds = {k.id: k for k in self.package_kinds}

        def exclusive(a: str, b: str) -> bool:
            return a in kinds and b in kinds and kinds[a].stack == kinds[b].stack

        parts = list(self.all_parts())
        claims: dict[str, set[str]] = defaultdict(set)
        for part, owner in parts:
            claims[part.path].add(owner)
        for path, owners in claims.items():
            if len(owners) > 1 and not all(
                exclusive(a, b) for a in owners for b in owners if a != b
            ):
                yield f"{path} is claimed by {', '.join(sorted(owners))}"
        for outer, o_owner in parts:
            if not outer.path.endswith("/"):
                continue
            yield from (
                f"{inner.path} is under {o_owner}'s {outer.path}, which doesn't exclude it"
                for inner, i_owner in parts
                if inner.path != outer.path
                and inner.path.startswith(outer.path)
                and i_owner != o_owner
                and not exclusive(i_owner, o_owner)
                and inner.path not in outer.excludes
            )

    def _operations(self) -> Iterator[str]:
        checks = [g for g in self.gates if g.check]
        if [g.layer for g in checks] != ["core"]:
            yield "the core gate, and only it, holds the repo's one required check"
        yield from (f"{g.id}: the required check can't be conditional" for g in checks if g.when)
        pins = {c.id: c for c in self.constants}
        yield from (
            f"{g.id}: its ref {g.ref} has no Renovate dependency"
            for g in self.gates
            if pins[g.ref].renovate is None
        )
        # A role verb is what its owner's rule requires: it comes whenever its owner does.
        roles = Counter(
            (v.owner, v.role)
            for v in self.verbs
            if v.role and not v.when and v.status is not Status.REFUSED
        )
        yield from (
            f"verb {v.id}: a {v.role} verb can't be conditional or refused"
            for v in self.verbs
            if v.role and (v.when or v.status is Status.REFUSED)
        )
        statuses = {e.id: e.status for _, e in self.entities()}
        yield from (
            f"verb {v.id}: a {v.role} verb of a supported {v.owner} must be supported"
            for v in self.verbs
            if v.role
            and statuses.get(v.owner) is Status.SUPPORTED
            and v.status is not Status.SUPPORTED
        )
        for a in self.artifacts:
            if roles[a.id, VerbRole.BUILD] != 1:
                yield f"artifact {a.id}: owns {roles[a.id, VerbRole.BUILD]} build verbs, not 1"
            if roles[a.id, VerbRole.PUBLISH] > 1:
                yield f"artifact {a.id}: owns more than one publish verb"
        yield from (
            f"example {e.id}: owns {roles[e.id, VerbRole.OFF]} off verbs, not 1"
            for e in self.examples
            if roles[e.id, VerbRole.OFF] != 1
        )
        ports = {p.id: p for p in self.collection("*ports")}
        arts = {a.id: a for a in self.artifacts}
        for w in self.workloads:
            if not w.hosts:
                yield f"workload {w.id}: hosts nothing"
            yield from (
                f"workload {w.id}: hosts {h}, another stack's"
                for h in w.hosts
                if h in ports and getattr(ports[h], "stack", None) != w.stack
            )
            if w.artifact in arts and arts[w.artifact].stack != w.stack:
                yield f"workload {w.id}: runs from {w.artifact}, another stack's"
