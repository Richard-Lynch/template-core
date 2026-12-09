"""Code inside a stack: module kinds, their layers, module flags and the example."""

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
        rule("names the capabilities its modules can serve and the flags they take"),
        rule("the same kind name means the same purpose on every stack", Check.REVIEWED),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "layers": "module_layers",
        "optional_layers": "module_layers",
        "serves": "interfaces",
        "flags": "module_flags",
    }

    layers: tuple[Id, ...]
    optional_layers: tuple[Id, ...] = ()
    serves: tuple[Id, ...] = ()
    """Interfaces (the stack's capabilities) a module of this kind can expose."""
    flags: tuple[Id, ...] = ()


class ModuleFlag(CodeUnit):
    """An option on `make module` that wires a module to one of the stack's providers."""

    rules: ClassVar[tuple[Rule, ...]] = (rule("is refused unless its provider is selected"),)
    refs: ClassVar[dict[str, str]] = {"stack": "stacks", "provider": "interfaces"}

    flag: str
    provider: Id
    """The interface whose provider port the module gets an adapter for."""


class Example(CodeUnit):
    """The working module a stack ships to show the shape, and the verb that removes it."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is generated from the module scaffold, never hand-edited"),
        rule("serves every capability the repo selects", Check.BEHAVIOUR),
        rule("has an off verb that removes it and cleans up"),
    )
    refs: ClassVar[dict[str, str]] = {"stack": "stacks", "kind": "module_kinds", "off": "verbs"}

    module: str
    kind: Id
    off: Id
