"""What a repo chooses: its parameters and its selection, and the catalog of example setups."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from tools.model.abstract import Check, Entity, Id, Rule, Status, rule


class Choice(BaseModel):
    """One value a parameter can take."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    value: str
    status: Status = Status.SUPPORTED
    note: str = ""
    """Why it isn't supported yet, or what it means."""


class Parameter(Entity):
    """A value a repo gives that isn't a selection: its name, its package, a version."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is asked only when its layer (and kind) is selected"),
        rule("has a pattern, a default or choices"),
        rule("is asked only when there is a real choice"),
    )
    refs: ClassVar[dict[str, str]] = {"layer": "*layers", "kinds": "package_kinds"}

    layer: Id
    key: str
    """Its answer key."""
    kinds: tuple[Id, ...] = ()
    """Only for these package kinds of its stack; empty: every kind."""
    pattern: str | None = None
    default: str | None = None
    """A value, or a Jinja expression over other answers."""
    choices: tuple[Choice, ...] = ()

    def supported(self) -> tuple[str, ...]:
        """The values a repo can choose today.

        Returns:
            Every supported choice's value.
        """
        return tuple(c.value for c in self.choices if c.status is Status.SUPPORTED)


class Constant(Entity):
    """A fleet-wide value: the same in every repo, never asked or stored (D22)."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is rendered as a `when: false` question of its layer"),
        rule("a pinned version names its Renovate datasource"),
    )
    refs: ClassVar[dict[str, str]] = {"layer": "*layers"}

    layer: Id
    key: str
    value: str | int | tuple[str, ...]
    renovate: str | None = None
    """The Renovate annotation that keeps it current, e.g. "datasource=github-tags depName=..."."""


class StackChoice(BaseModel):
    """What a repo selects in one stack."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Id
    offers: tuple[Id, ...] = ()
    """Interfaces this stack offers, besides those its kind always offers."""
    uses: dict[Id, Id] = Field(default_factory=dict)
    """Interface used -> the backend chosen for it."""
    off: tuple[Id, ...] = ()
    """Switchable workloads turned off."""
    example: bool = True
    """Keep the example module (kinds with modules only)."""


class Selection(BaseModel):
    """The answers, as a structure. Everything else in a repo is derived from it."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    parameters: dict[str, str] = Field(default_factory=dict)
    """Answer key -> value, for the parameters given (the rest take their default)."""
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
