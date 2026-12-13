"""Package kinds: what a stack's package is. Decides artifacts, allowed ports and modules."""

from typing import ClassVar

from tools.model.abstract import Check, Id, Rule, RuntimeUnit, rule


class PackageKind(RuntimeUnit):
    """What a stack's package is: app, library or tool."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("lists the artifacts it produces and its release path"),
        rule("is covered by at least one supported example setup", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "artifacts": "artifacts",
        "offers": "interfaces",
    }

    name: str
    """Its value in `<s>_kind`."""
    artifacts: tuple[Id, ...]
    release: str
    """Where it ships, e.g. "GHCR images", "PyPI", "git tag"."""
    has_modules: bool = False
    """Its code is built from modules: it gets module kinds and the example."""
    offers: tuple[Id, ...] = ()
    """Interfaces every package of this kind offers; not asked, always selected."""
