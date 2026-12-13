"""The root: every collection, with the checks that make the model whole.

`TemplateModel` refuses ids that repeat anywhere in the model, references that don't resolve,
ports that meet an interface the wrong way or are supported without a binding, paths two owners
claim, and any supported stack that leaves an interface undeclared in a direction it allows.
"""

from collections import defaultdict
from collections.abc import Iterator
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from tools.model.abstract import Entity, Status
from tools.model.code import Example, ModuleKind, ModuleLayer
from tools.model.contracts import Direction, Interface
from tools.model.kinds import PackageKind
from tools.model.layers import Core, Service, Stack
from tools.model.operations import Gate, Lifecycle, OutOfBand, Skill, Verb
from tools.model.ports import Backend, Capability, Provider
from tools.model.runtime import Artifact, DevService, Workload
from tools.model.selection import Parameter, Profile

# Collections a reference may point into besides the plain ones.
VIRTUAL = {
    "*layers": ("core", "stacks", "services"),
    "*ports": ("capabilities", "providers"),
    "*owners": (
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
        "module_kinds",
        "examples",
        "gates",
        "lifecycles",
        "skills",
    ),
}
# Interfaces are the vocabulary answers are written in (`python_uses: [db]`) and never own
# anything, so one may share its id with the layer behind it (the `db` interface, the `db`
# service). Every other id is unique in the whole model.
OWN_NAMESPACE = ("interfaces",)


class TemplateModel(BaseModel):
    """Everything template-core knows about the repos it makes.

    In the order a person thinks: the contracts, the layers, what a package is, what it offers
    and uses, what runs, how its code is shaped, how it is operated, and the example setups.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    interfaces: tuple[Interface, ...]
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
    module_layers: tuple[ModuleLayer, ...]
    module_kinds: tuple[ModuleKind, ...]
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

    @model_validator(mode="after")
    def _whole(self) -> Self:
        problems = [
            *self._unique(),
            *self._references(),
            *self._ports(),
            *self._exhaustive(),
            *self._overlaps(),
        ]
        if problems:
            raise ValueError("the model is not whole:\n- " + "\n- ".join(problems))
        return self

    def _unique(self) -> Iterator[str]:
        where: dict[tuple[str, str], list[str]] = defaultdict(list)
        for name, e in self.entities():
            where[name if name in OWN_NAMESPACE else "model", e.id].append(name)
        yield from (
            f"id {eid} is used more than once: {', '.join(names)}"
            for (_, eid), names in where.items()
            if len(names) > 1
        )

    def _references(self) -> Iterator[str]:
        owners = self.ids("*owners")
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
            for part in e.parts:
                yield from (
                    f"{where} {e.id}: part {part.path} is rendered when {w}, not an owner"
                    for w in part.when
                    if w not in owners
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
        live = {Status.SUPPORTED}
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
            if port.status not in live or port.binding:
                continue
            language = stacks[port.stack].language
            if isinstance(port, Capability):
                yield f"{port.id}: supported with no binding"
            elif iface.generator(language) is None:
                yield f"{port.id}: no binding, and {iface.id} has no {language} generator"
        for p in self.providers:
            yield from (
                f"{p.id}: backend {b} speaks {backends[b].interface}, not {p.interface}"
                for b in p.backends
                if backends[b].interface != p.interface
            )
        caps = {(c.stack, c.interface) for c in self.capabilities}
        for k in self.package_kinds:
            yield from (
                f"{k.id}: offers {i}, which {k.stack} has no capability for"
                for i in k.offers
                if (k.stack, i) not in caps
            )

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
        """Two owners may share a path only when they are kinds of one stack: never both."""
        claims: dict[str, list[Entity]] = defaultdict(list)
        for _, e in self.entities():
            for part in e.parts:
                claims[part.path].append(e)
        for path, owners in claims.items():
            if len(owners) == 1:
                continue
            exclusive = all(isinstance(o, PackageKind) for o in owners) and (
                len({o.stack for o in owners if isinstance(o, PackageKind)}) == 1
            )
            if not exclusive:
                yield f"{path} is claimed by {', '.join(o.id for o in owners)}"
