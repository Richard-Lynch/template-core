"""Layers: the core, stacks and services. Each owns a directory of a repo."""

from typing import ClassVar

from pydantic import Field

from tools.model.abstract import Check, Id, Layer, Rule, rule


class Core(Layer):
    """The layer every repo has: make, compose, CI, the devcontainer, docs and skills."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("defines the composite verbs that dispatch to every layer's list"),
        rule("has the core gate"),
        rule("declares its areas and config dirs; nothing undeclared at the top level"),
    )

    areas: tuple[str, ...]
    config_dirs: tuple[str, ...]


class Stack(Layer):
    """An independent directory with one language and toolchain inside.

    Its ports say which interfaces it can offer (capabilities) and use (providers). A supported
    stack declares every other interface n/a with a reason, per direction, so its port table is
    exhaustive; a planned stack declares only the ports it intends.
    """

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has the standard verbs <s>-setup|check|lint|types|test|fix|audit|upgrade|add"),
        rule("has a gate, a skill `template-<s>` and a Renovate manager for its lockfile"),
        rule("has at least one package kind"),
        rule("supported: declares every interface: a port, or n/a with a reason"),
        rule("ships an example module that exercises its capabilities", Check.BEHAVIOUR),
    )

    language: str
    """The language generators are keyed by: "Python", "TypeScript", "Swift"."""
    toolchain: str
    """Package manager and tools, e.g. "uv, ruff, pyrefly, pytest"."""
    not_offered: dict[Id, str] = Field(default_factory=dict)
    """Interfaces this stack will never offer, with the reason."""
    not_used: dict[Id, str] = Field(default_factory=dict)
    """Interfaces this stack will never use, with the reason."""


class Service(Layer):
    """Infrastructure the checkout runs: containers and volumes, no toolchain, no gate."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("defines its dev services in `<v>/services.yaml`, each with a healthcheck"),
        rule("declares every volume as checkout or shared"),
        rule("exports its connection settings to every stack"),
        rule("has service verbs and docs that start with using it unbound"),
    )

    exports: dict[str, str]
    """Environment variables given to every stack, e.g. DATABASE_URL."""
