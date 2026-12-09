"""Example setups (catalog profiles) and the selection each one makes."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from tools.model.abstract import Check, Entity, Id, Rule, rule


class StackChoice(BaseModel):
    """What a repo selects in one stack."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Id
    capabilities: tuple[Id, ...] = ()
    """Interfaces this stack provides in this repo."""
    providers: dict[Id, Id] = Field(default_factory=dict)
    """Interface relied on -> the backend chosen for it."""
    workloads: tuple[Id, ...] = ()
    """Chosen workloads (derived ones, like api, are added by the resolver)."""


class Selection(BaseModel):
    """The answers, as a structure. Everything else in a repo is derived from it."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    stacks: dict[Id, StackChoice] = Field(default_factory=dict)
    services: tuple[Id, ...] = ()
    """Services selected on their own (unbound); bound ones are implied by backends."""


class Profile(Entity):
    """An example setup: a named, purposeful selection with a real repo where one exists."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("says what it's for and how it differs from its neighbours", Check.REVIEWED),
        rule("supported setups resolve with no problems and render"),
        rule("e2e setups pass the gate in `make e2e`", Check.BEHAVIOUR),
    )

    purpose: str
    differs: str
    real_repo: str | None = None
    target_repo: str | None = None
    """A repo this setup is the intended shape for, though it doesn't match yet."""
    selection: Selection
    e2e: bool = False
