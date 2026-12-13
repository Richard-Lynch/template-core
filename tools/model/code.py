"""Code inside a stack: the rings of a module, its scaffolds, and the example."""

from typing import ClassVar

from tools.model.abstract import Check, CodeUnit, Id, Rule, rule


class Ring(CodeUnit):
    """A ring inside a module (hexagonal): inner rings never import outer ones."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a position; the lint contract is rendered from the order", Check.BEHAVIOUR),
    )

    order: int
    holds: str
    """What code goes here, e.g. "ports: the interfaces the module's code calls"."""


class Scaffold(CodeUnit):
    """A shape `make module` can give a module: feature, cli, integration."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("lists its rings in order, optional ones marked"),
        rule("names the interfaces its modules can offer and use"),
        rule("the same scaffold name means the same purpose on every stack", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "rings": "rings",
        "optional_rings": "rings",
        "offers": "interfaces",
        "uses": "interfaces",
    }

    rings: tuple[Id, ...]
    optional_rings: tuple[Id, ...] = ()
    offers: tuple[Id, ...] = ()
    """Interfaces (the stack's capabilities) a module of this shape can expose."""
    uses: tuple[Id, ...] = ()
    """Interfaces a module of this shape can use, through the stack's provider (and its module
    flag, where it has one)."""


class Example(CodeUnit):
    """The working module a stack ships to show the shape. Its off verb has `role: off`."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is generated from the module scaffold, never hand-edited"),
        rule("offers every capability the repo selects", Check.BEHAVIOUR),
        rule("owns one off verb that removes it and cleans up"),
    )
    refs: ClassVar[dict[str, str]] = {"stack": "stacks", "scaffold": "scaffolds"}

    module: str
    scaffold: Id
