"""The root: every collection, with the checks that make the model whole.

`TemplateModel` refuses ids that repeat, references that don't resolve, ports whose binding
implements another interface, and any stack that leaves an interface undeclared in a direction
the interface allows (the exhaustive binding table).
"""

from collections.abc import Iterator
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from tools.model.abstract import Entity, Status
from tools.model.catalog import Profile
from tools.model.code import Example, ModuleFlag, ModuleKind, ModuleLayer
from tools.model.contracts import Direction, Interface
from tools.model.layers import Core, Service, Stack
from tools.model.operations import Gate, Lifecycle, LifecycleWorkflow, OutOfBand, Skill, Verb
from tools.model.ports import Backend, CapabilityBinding, Frontend, ProviderBinding
from tools.model.runtime import Artifact, DevService, PackageKind, Workload

# Collections a reference may point into besides the plain ones.
VIRTUAL = {
    "*layers": ("core", "stacks", "services"),
    "*bindings": ("capability_bindings", "provider_bindings"),
    "*owners": (
        "core",
        "stacks",
        "services",
        "capability_bindings",
        "provider_bindings",
        "package_kinds",
        "artifacts",
        "workloads",
        "examples",
        "module_kinds",
    ),
}


class TemplateModel(BaseModel):
    """Everything template-core knows about the repos it makes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    interfaces: tuple[Interface, ...]
    core: tuple[Core, ...]
    stacks: tuple[Stack, ...]
    services: tuple[Service, ...]
    capability_bindings: tuple[CapabilityBinding, ...]
    provider_bindings: tuple[ProviderBinding, ...]
    backends: tuple[Backend, ...]
    frontends: tuple[Frontend, ...]
    package_kinds: tuple[PackageKind, ...]
    artifacts: tuple[Artifact, ...]
    workloads: tuple[Workload, ...]
    dev_services: tuple[DevService, ...]
    module_layers: tuple[ModuleLayer, ...]
    module_kinds: tuple[ModuleKind, ...]
    module_flags: tuple[ModuleFlag, ...]
    examples: tuple[Example, ...]
    verbs: tuple[Verb, ...]
    gates: tuple[Gate, ...]
    lifecycles: tuple[Lifecycle, ...]
    lifecycle_workflows: tuple[LifecycleWorkflow, ...]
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
                if isinstance(e, Stack):
                    for port in (*e.capabilities, *e.providers):
                        yield "ports", port

    @model_validator(mode="after")
    def _whole(self) -> Self:
        problems = [
            *self._unique(),
            *self._references(),
            *self._ports(),
            *self._counterparts(),
            *self._exhaustive(),
        ]
        if problems:
            raise ValueError("the model is not whole:\n- " + "\n- ".join(problems))
        return self

    def _unique(self) -> Iterator[str]:
        for group, names in VIRTUAL.items():
            owner: dict[str, str] = {}
            for name in names:
                for e in getattr(self, name):
                    if owner.setdefault(e.id, name) != name:
                        yield f"{group}: id {e.id} is used by both {owner[e.id]} and {name}"
        for name in type(self).model_fields:
            seen: set[str] = set()
            for e in getattr(self, name):
                if e.id in seen:
                    yield f"{name}: id {e.id} repeats"
                seen.add(e.id)

    def _references(self) -> Iterator[str]:
        for where, e in self.entities():
            for field, target in type(e).refs.items():
                value = getattr(e, field)
                values: list[str]
                if value is None:
                    continue
                if isinstance(value, str):
                    values = [value]
                elif isinstance(value, dict):
                    values = [str(k) for k in value]
                else:
                    values = [str(v) for v in value]
                known = self.ids(target)
                yield from (
                    f"{where} {e.id}.{field}: {v} is not in {target}"
                    for v in values
                    if v not in known
                )

    def _ports(self) -> Iterator[str]:
        caps = {b.id: b for b in self.capability_bindings}
        provs = {b.id: b for b in self.provider_bindings}
        interfaces = {i.id: i for i in self.interfaces}
        for s in self.stacks:
            for c in s.capabilities:
                if Direction.PROVIDE not in interfaces[c.interface].directions:
                    yield f"{s.id}: {c.interface} can't be provided"
                if c.binding is None and c.status not in {Status.PLANNED, Status.DEFERRED}:
                    yield f"{s.id}: capability {c.interface} has no binding and isn't planned"
                if c.binding and (caps[c.binding].interface, caps[c.binding].stack) != (
                    c.interface,
                    s.id,
                ):
                    yield f"{s.id}: capability {c.interface} names binding {c.binding} of another"
            for p in s.providers:
                if Direction.CONSUME not in interfaces[p.interface].directions:
                    yield f"{s.id}: {p.interface} can't be consumed"
                if p.binding is None and p.status not in {Status.PLANNED, Status.DEFERRED}:
                    yield f"{s.id}: provider {p.interface} has no binding and isn't planned"
                if p.binding and (provs[p.binding].interface, provs[p.binding].stack) != (
                    p.interface,
                    s.id,
                ):
                    yield f"{s.id}: provider {p.interface} names binding {p.binding} of another"

    def _counterparts(self) -> Iterator[str]:
        fronts = {f.id: f for f in self.frontends}
        backs = {b.id: b for b in self.backends}
        for c in self.capability_bindings:
            yield from (
                f"{c.id}: frontend {f} speaks {fronts[f].interface}, not {c.interface}"
                for f in c.frontends
                if f in fronts and fronts[f].interface != c.interface
            )
        for p in self.provider_bindings:
            yield from (
                f"{p.id}: backend {b} speaks {backs[b].interface}, not {p.interface}"
                for b in p.backends
                if b in backs and backs[b].interface != p.interface
            )

    def _exhaustive(self) -> Iterator[str]:
        for s in self.stacks:
            provided = {c.interface for c in s.capabilities} | set(s.not_provided)
            consumed = {p.interface for p in s.providers} | set(s.not_consumed)
            for i in self.interfaces:
                if Direction.PROVIDE in i.directions and i.id not in provided:
                    yield f"{s.id}: provide {i.id} is undeclared (a capability, or n/a + reason)"
                if Direction.CONSUME in i.directions and i.id not in consumed:
                    yield f"{s.id}: consume {i.id} is undeclared (a provider, or n/a + reason)"
                both = {c.interface for c in s.capabilities} & set(s.not_provided)
                both |= {p.interface for p in s.providers} & set(s.not_consumed)
                yield from (f"{s.id}: {x} is both declared and n/a" for x in sorted(both))
