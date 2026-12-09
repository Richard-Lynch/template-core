"""Layers: the core, stacks and services. Each owns a directory of a repo."""

from typing import ClassVar

from pydantic import Field

from tools.model.abstract import Check, Id, Layer, Rule, rule
from tools.model.ports import Capability, Provider


class Core(Layer):
    """The layer every repo has: make, compose, CI, the devcontainer, docs and skills."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("defines the composite verbs that dispatch to every layer's list"),
        rule("has the core gate"),
        rule("declares its areas and config dirs; nothing undeclared at the top level"),
    )
    refs: ClassVar[dict[str, str]] = {"verbs": "verbs", "gate": "gates"}

    areas: tuple[str, ...]
    config_dirs: tuple[str, ...]
    gate: Id


class Stack(Layer):
    """An independent directory with one language and toolchain inside.

    It provides key verbs, a gate and lifecycles. Its ports say which interfaces it can offer
    (capabilities) and rely on (providers); every interface the stack doesn't port is declared
    n/a with a reason, so the binding table is exhaustive.
    """

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has the standard verbs <s>-setup|check|lint|types|test|fix|audit|upgrade|add"),
        rule("has a gate, a skill `template-<s>` and a Renovate manager for its lockfile"),
        rule("has at least one package kind and one module kind"),
        rule("declares every interface: a capability, a provider, or n/a with a reason"),
        rule("ships an example module that exercises its capabilities", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {
        "verbs": "verbs",
        "kinds": "package_kinds",
        "module_kinds": "module_kinds",
        "gate": "gates",
        "skill": "skills",
        "example": "examples",
    }

    language: str
    toolchain: str
    """Package manager and tools, e.g. "uv, ruff, pyrefly, pytest"."""
    lockfile: str
    kinds: tuple[Id, ...]
    module_kinds: tuple[Id, ...] = ()
    capabilities: tuple[Capability, ...] = ()
    providers: tuple[Provider, ...] = ()
    not_provided: dict[Id, str] = Field(default_factory=dict)
    """Interfaces this stack will never offer, with the reason."""
    not_consumed: dict[Id, str] = Field(default_factory=dict)
    """Interfaces this stack will never rely on, with the reason."""
    gate: Id | None = None
    skill: Id | None = None
    example: Id | None = None


class Service(Layer):
    """Infrastructure the checkout runs: containers and volumes, no toolchain, no gate."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("defines its dev services in `<v>/services.yaml`, each with a healthcheck"),
        rule("declares every volume as checkout or shared"),
        rule("exports its connection settings to every stack"),
        rule("has service verbs and docs that start with using it unbound"),
    )
    refs: ClassVar[dict[str, str]] = {"verbs": "verbs", "dev_services": "dev_services"}

    dev_services: tuple[Id, ...]
    exports: dict[str, str]
    """Environment variables given to every stack, e.g. DATABASE_URL."""
