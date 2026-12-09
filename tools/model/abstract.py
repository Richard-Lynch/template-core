"""Abstract bases. Nothing here is instantiated directly.

Every type extends `Entity`. Each class may declare `rules`: the base-class rules every member
of that type must satisfy. A type's full rule set is its own plus its ancestors' (`rules_of`),
and the scorecard checks one row per rule.
"""

from abc import ABC
from enum import StrEnum
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, StringConstraints

# An entity id: lower-kebab, optionally dotted for scoped ids (`python.rest`, `python.app`).
Id = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)*$")]


class Status(StrEnum):
    """Where a member stands. The catalog uses the first four; `new` marks v3 additions."""

    SUPPORTED = "supported"
    NEW = "new"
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
    """Who may edit a file (plan §3)."""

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
    """Relative to the repo root; `<package>` and `<m>` are placeholders."""
    ownership: Ownership = Ownership.OWNED
    purpose: str = ""


def owned(path: str, purpose: str = "") -> Part:
    return Part(path=path, purpose=purpose)


def seeded(path: str, purpose: str = "") -> Part:
    return Part(path=path, ownership=Ownership.SEEDED, purpose=purpose)


def example(path: str, purpose: str = "") -> Part:
    return Part(path=path, ownership=Ownership.EXAMPLE, purpose=purpose)


class Entity(BaseModel, ABC):
    """The root of every type: an id, a name, what it is, and where it stands."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)
    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a unique id, a title and a one-line summary"),
        rule("planned and deferred members name an issue or a reason", Check.REVIEWED),
    )
    # field name -> collection it refers to (checked by TemplateModel)
    refs: ClassVar[dict[str, str]] = {}

    id: Id
    title: str
    summary: str
    status: Status = Status.SUPPORTED
    issue: int | None = None
    """A GitHub issue on template-core, where one tracks the member."""
    parts: tuple[Part, ...] = ()
    """The files this entity brings into a repo that selects it."""


class Layer(Entity, ABC):
    """A self-contained part of a repo: its own directory, declaration, make file and docs."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a declaration (`<l>/layer.toml`; core: `layer.core.toml` at the root)"),
        rule("owns one directory with a PURPOSE.md (core: the root and its areas)"),
        rule("has a make file that appends its verbs to the LAYER_* lists"),
        rule("has a docs page `docs/template/<l>.md` and a README index line"),
        rule("has one CODEOWNERS line"),
        rule("writes nothing outside its own paths and its declared shared paths", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {"verbs": "verbs"}

    directory: str
    declaration: str
    make_file: str
    docs_page: str
    shared_paths: tuple[str, ...] = ()
    verbs: tuple[Id, ...] = ()
    """The verbs this layer defines (its own, not its bindings')."""


class Port(Entity, ABC):
    """A stack's declared use of an interface, in one direction.

    The generated app code relies on the port; a binding is the adapter that implements it.
    """

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("names one interface that allows this port's direction"),
        rule("names its binding, or is planned"),
    )
    refs: ClassVar[dict[str, str]] = {"interface": "interfaces", "kinds": "package_kinds"}

    interface: Id
    kinds: tuple[Id, ...] = ()
    """The package kinds that may use this port; empty means every kind of the stack."""


class Binding(Entity, ABC):
    """The adapter that implements a port in a stack: code, targets, docs, tests."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("implements exactly one port of its stack"),
        rule("declares its code paths, its make file and the verbs it adds"),
        rule("has a skill section and docs"),
        rule("is proved by at least one example setup that runs it", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "interface": "interfaces",
        "verbs": "verbs",
    }

    stack: Id
    interface: Id
    adapter: str
    """The library or framework the adapter is built on."""
    paths: tuple[str, ...] = ()
    make_file: str | None = None
    verbs: tuple[Id, ...] = ()


class Counterpart(Entity, ABC):
    """The other end of a binding at run time.

    A backend is what a provider binding talks to; a frontend is what talks to a capability binding.
    """

    refs: ClassVar[dict[str, str]] = {"interface": "interfaces"}

    interface: Id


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
