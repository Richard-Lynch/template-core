"""Code inside a stack: module kinds, their layers, and the example."""

from typing import ClassVar

from tools.model.abstract import Check, CodeUnit, Id, Rule, rule


class ModuleLayer(CodeUnit):
    """A layer inside a module (hexagonal): inner layers never import outer ones."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a position; the lint contract is rendered from the order", Check.BEHAVIOUR),
    )

    order: int
    holds: str
    """What code goes here, e.g. "ports: the interfaces the module's code calls"."""


class ModuleKind(CodeUnit):
    """A scaffold shape for a module: feature, cli, integration."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("lists its layers in order, optional ones marked"),
        rule("names the interfaces its modules can offer, and use through module flags"),
        rule("the same kind name means the same purpose on every stack", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "layers": "module_layers",
        "optional_layers": "module_layers",
        "offers": "interfaces",
        "uses": "interfaces",
    }

    layers: tuple[Id, ...]
    optional_layers: tuple[Id, ...] = ()
    offers: tuple[Id, ...] = ()
    """Interfaces (the stack's capabilities) a module of this kind can expose."""
    uses: tuple[Id, ...] = ()
    """Interfaces whose provider's module flag a module of this kind can take."""


class Example(CodeUnit):
    """The working module a stack ships to show the shape, and the verb that removes it."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is generated from the module scaffold, never hand-edited"),
        rule("offers every capability the repo selects", Check.BEHAVIOUR),
        rule("has an off verb that removes it and cleans up"),
    )
    refs: ClassVar[dict[str, str]] = {"stack": "stacks", "kind": "module_kinds", "off": "verbs"}

    module: str
    kind: Id
    off: Id
