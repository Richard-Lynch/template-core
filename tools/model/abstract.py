"""Abstract bases and the values every type shares. Nothing here is instantiated directly.

Every type extends `Entity`. Each class may declare `rules`: the base-class rules every member
of that type must satisfy. A type's full rule set is its own plus its ancestors' (`rules_of`),
and the scorecard checks one row per rule.
"""

from abc import ABC
from enum import StrEnum
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, StringConstraints

# An entity id: lower-kebab, optionally dotted for scoped ids (`python.cap.rest`, `python.app`).
Id = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)*$")]


class Status(StrEnum):
    """Where a member stands. The catalog shows all four."""

    SUPPORTED = "supported"
    PLANNED = "planned"
    DEFERRED = "deferred"
    REFUSED = "refused"


class Check(StrEnum):
    """How a rule is enforced.

    Declared is a test over declarations, behaviour a rendered or e2e test, reviewed a person.
    """

    DECLARED = "D"
    BEHAVIOUR = "B"
    REVIEWED = "R"


class Rule(BaseModel):
    """One base-class rule: a scorecard row."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    text: str
    check: Check = Check.DECLARED


def rule(text: str, check: Check = Check.DECLARED) -> Rule:
    return Rule(text=text, check=check)


class Ownership(StrEnum):
    """Who may edit a file (plan §3). A path no entity declares is the project's."""

    OWNED = "owned"
    """The template's: re-rendered by every update; never edited in the repo."""
    SEEDED = "seeded"
    """Written once by the template, then the project's."""
    EXAMPLE = "example"
    """The hello example's: removed by the example-off verb."""


class Part(BaseModel):
    """A file or directory an entity brings into a repo."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    """Relative to the repo root. Placeholders: `<package>`; and `<s>`, the directory of the
    stack that uses it, in the parts of a contract's generator or of a backend."""
    ownership: Ownership = Ownership.OWNED
    purpose: str = ""
    when: tuple[Id, ...] = ()
    """Rendered only when one of these other entities is selected too (empty: always)."""
    excludes: tuple[str, ...] = ()
    """For a directory: the paths under it that other entities bring (its subtree is its own
    but these)."""


def owned(path: str, purpose: str = "", when: tuple[str, ...] = ()) -> Part:
    return Part(path=path, purpose=purpose, when=when)


def seeded(
    path: str, purpose: str = "", when: tuple[str, ...] = (), excludes: tuple[str, ...] = ()
) -> Part:
    return Part(
        path=path, ownership=Ownership.SEEDED, purpose=purpose, when=when, excludes=excludes
    )


def example(path: str, purpose: str = "", when: tuple[str, ...] = ()) -> Part:
    return Part(path=path, ownership=Ownership.EXAMPLE, purpose=purpose, when=when)


class Entity(BaseModel, ABC):
    """The root of every type: an id, a name, what it is, where it stands, and its files."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)
    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has an id unique in the model, a title and a one-line summary"),
        rule("planned, deferred and refused members name an issue or a reason", Check.REVIEWED),
    )
    # field name -> collection it refers to (checked by TemplateModel)
    refs: ClassVar[dict[str, str]] = {}

    id: Id
    title: str
    summary: str
    status: Status = Status.SUPPORTED
    since: str | None = None
    """The unreleased template version that adds it (e.g. "v3"); cleared once it ships."""
    issue: int | None = None
    """A GitHub issue on template-core, where one tracks the member."""
    parts: tuple[Part, ...] = ()
    """The files this entity brings into a repo that selects it."""


class Layer(Entity, ABC):
    """A self-contained part of a repo: its own directory, make file and docs."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("owns one directory with a PURPOSE.md (core: the root and its areas)"),
        rule("has a make file (`<l>/layer.mk`; core: `make/layer.mk`) that appends its verbs"),
        rule("has a docs page `docs/template/<l>.md` and a README index line"),
        rule("has one CODEOWNERS line"),
        rule("writes nothing outside its directory but the parts it declares", Check.BEHAVIOUR),
    )

    directory: str


class Port(Entity, ABC):
    """A stack's declared meeting with an interface, in one direction.

    The app code relies on the port; its binding is the adapter that implements it.
    """

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("names one interface that allows its direction"),
        rule("is supported only with a binding (a provider's may be generated)"),
        rule("has a skill section and docs"),
        rule("is proved by at least one example setup that selects it", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "interface": "interfaces",
        "kinds": "package_kinds",
    }

    stack: Id
    interface: Id
    kinds: tuple[Id, ...] = ()
    """The package kinds that may select this port; empty means every kind of the stack."""
    binding: str | None = None
    """The port's adapter: the library or framework it is built on. Null while planned."""


class RuntimeUnit(Entity, ABC):
    """Something a stack produces or runs."""

    refs: ClassVar[dict[str, str]] = {"stack": "stacks"}

    stack: Id


class CodeUnit(Entity, ABC):
    """A shape for code inside a stack."""

    refs: ClassVar[dict[str, str]] = {"stack": "stacks"}

    stack: Id


class Operation(Entity, ABC):
    """How a repo is worked with and checked."""

    refs: ClassVar[dict[str, str]] = {"when": "*selectors"}

    when: tuple[Id, ...] = ()
    """Selected only when one of these is selected too (empty: whenever its owner is)."""


def rules_of(cls: type[Entity]) -> list[Rule]:
    """Every base-class rule of `cls`, from the root down.

    Returns:
        The rules of each class in the MRO that declares its own, root first.
    """
    seen: list[Rule] = []
    for klass in reversed(cls.__mro__):
        own = klass.__dict__.get("rules")
        if isinstance(own, tuple):
            seen.extend(r for r in own if isinstance(r, Rule))
    return seen
