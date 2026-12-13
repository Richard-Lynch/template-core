"""Operations: verbs (make targets), gates, lifecycles, skills, and out-of-band steps."""

from enum import StrEnum
from typing import Annotated, ClassVar

from pydantic import StringConstraints

from tools.model.abstract import Check, Id, Operation, Rule, rule


class VerbClass(StrEnum):
    LAYER = "layer"
    """`<l>-<verb>`: a layer's own target, or one of its ports'."""
    SHARED = "shared"
    """A composite or dispatching target in the core (setup, check, db-migrate)."""
    PROJECT = "project"
    """The project's own targets in project.mk: never checked."""


class VerbRole(StrEnum):
    """What a verb is to its owner, where the owner's rules need one."""

    BUILD = "build"
    """An artifact's build."""
    PUBLISH = "publish"
    """An artifact's publish."""
    SMOKE = "smoke"
    """An image's smoke test: start it, probe it."""
    SERVE = "serve"
    """A workload's dev server."""
    OFF = "off"
    """An example's removal."""


class Verb(Operation):
    """A make target: the only entrypoint."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its name follows the grammar for its class"),
        rule("has a `## ` description"),
        rule("runs in the devcontainer unless declared host"),
    )
    refs: ClassVar[dict[str, str]] = {"owner": "*selectors", "when": "*selectors"}

    owner: Id
    """The entity whose selection brings it: a layer, a port, a kind, an artifact, ..."""
    cls: VerbClass
    role: VerbRole | None = None
    host: bool = False
    v2_name: str | None = None
    """The v2 name, when v3 renames it."""


class Gate(Operation):
    """A layer's CI: jobs in the repo's one CI workflow, calling a shared workflow (Q17)."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its jobs call the shared workflows by the exact tag its `ref` constant pins"),
        rule("every job runs one make target", Check.BEHAVIOUR),
        rule("the core gate holds the repo's one required check; no other gate has one"),
    )
    refs: ClassVar[dict[str, str]] = {
        "layer": "*layers",
        "ref": "constants",
        "runs": "verbs",
        "when": "*selectors",
    }

    layer: Id
    ref: Id
    """The constant that pins the shared workflows' repo and tag (its Renovate dependency)."""
    workflow: str
    """The shared workflow its jobs call: a path in that repo."""
    runs: tuple[Id, ...]
    check: str | None = None
    """The core gate's only: the repo's one required check, an aggregator job that needs every
    selected gate's jobs, so renaming a job never touches the ruleset."""


class OutOfBand(Operation):
    """A step outside the repo a lifecycle needs.

    The setup commands print it with the exact values, and check it where they can.
    """

    refs: ClassVar[dict[str, str]] = {"check": "verbs", "when": "*selectors"}

    where: str
    values: tuple[str, ...] = ()
    check: Id | None = None


class LifecycleType(StrEnum):
    SCRIPTED = "scripted"
    CHECKLIST = "checklist"


class Lifecycle(Operation):
    """A critical action with exact steps. Its parts are the CI workflows that run it."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("scripted: has verbs, a skill and tests; checklist: has steps and a verification"),
        rule("declares its out-of-band steps"),
        rule("its docs stay current with the model (scorecard)", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {
        "verbs": "verbs",
        "skill": "skills",
        "out_of_band": "out_of_band",
        "owner": "*selectors",
        "when": "*selectors",
    }

    number: Annotated[str, StringConstraints(pattern=r"^L[0-9]+[a-z]?$")] | None = None
    """The stable number in the docs (L1, L9c, ...); none until it is numbered."""
    owner: Id
    type: LifecycleType = LifecycleType.SCRIPTED
    verbs: tuple[Id, ...] = ()
    skill: Id | None = None
    out_of_band: tuple[Id, ...] = ()
    verifies: str


class Skill(Operation):
    """Agent instructions that drive lifecycles. Its part is `.claude/skills/<id>/SKILL.md`."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its name matches its directory; its description says when to use it"),
        rule("every target it mentions exists"),
        rule("follows the shared section order: when, steps, verify, out-of-band", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {"owner": "*selectors", "when": "*selectors"}

    owner: Id
    """The entity whose selection brings it: a layer or a port."""
