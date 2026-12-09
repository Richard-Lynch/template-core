"""Operations: verbs (make targets), gates, lifecycles, skills, and out-of-band steps."""

from enum import StrEnum
from typing import ClassVar

from tools.model.abstract import Check, Id, Operation, Rule, rule


class VerbClass(StrEnum):
    LAYER = "layer"
    """`<l>-<verb>`: a layer's own target."""
    BINDING = "binding"
    """`<s>-<i>-<verb>`: a binding's target."""
    SHARED = "shared"
    """A composite or dispatching target in the core (setup, check, db-migrate)."""
    PROJECT = "project"
    """The project's own targets in project.mk: never checked."""


class Verb(Operation):
    """A make target: the only entrypoint."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its name follows the grammar for its class (derived by `dk names`)"),
        rule("has a `## ` description"),
        rule("runs in the devcontainer unless declared host"),
    )
    refs: ClassVar[dict[str, str]] = {"owner": "*owners"}

    owner: Id
    """The layer or binding that defines it."""
    cls: VerbClass
    host: bool = False
    v2_name: str | None = None
    """The v2 name, when v3 renames it."""


class Gate(Operation):
    """The CI checks that must pass for a layer: caller, shared workflow, ruleset."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("the caller pins the workflows repo by exact tag"),
        rule("its required checks equal its jobs"),
        rule("every job runs one make target", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {"layer": "*layers", "runs": "verbs"}

    layer: Id
    caller: str
    workflow: str
    ruleset: str
    runs: tuple[Id, ...]


class OutOfBand(Operation):
    """A step outside the repo a lifecycle needs.

    The setup commands print it with the exact values, and check it where they can.
    """

    refs: ClassVar[dict[str, str]] = {"check": "verbs"}

    where: str
    values: tuple[str, ...] = ()
    check: Id | None = None


class LifecycleType(StrEnum):
    SCRIPTED = "scripted"
    CHECKLIST = "checklist"


class Lifecycle(Operation):
    """A critical action with exact steps."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("scripted: has verbs, a skill and tests; checklist: has steps and a verification"),
        rule("declares its out-of-band steps"),
        rule("its docs stay current with the model (scorecard)", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {
        "verbs": "verbs",
        "skill": "skills",
        "out_of_band": "out_of_band",
        "owner": "*owners",
    }

    number: str
    """The stable id in lifecycles.toml (L1, L13, ...), or "new" until it is numbered."""
    owner: Id
    type: LifecycleType = LifecycleType.SCRIPTED
    verbs: tuple[Id, ...] = ()
    skill: Id | None = None
    out_of_band: tuple[Id, ...] = ()
    verifies: str


class LifecycleWorkflow(Operation):
    """A CI workflow that belongs to a lifecycle rather than a gate."""

    refs: ClassVar[dict[str, str]] = {"lifecycle": "lifecycles"}

    file: str
    lifecycle: Id


class Skill(Operation):
    """Agent instructions that drive lifecycles."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its name matches its directory; its description says when to use it"),
        rule("names its lifecycles and they name it"),
        rule("every target it mentions exists"),
        rule("follows the shared section order: when, steps, verify, out-of-band", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {"owner": "*owners"}

    owner: Id
    """The layer or binding it belongs to."""
