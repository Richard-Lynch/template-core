"""Ports and backends.

A stack's capabilities are the interfaces it can offer; its providers are the interfaces it can
use. A port's binding is its adapter. A provider talks to a backend, which can be another stack's
capability: that is how stacks in one repo wire together (web's rest provider is backed by
python's rest capability). Who reaches a capability is derived, not declared (`resolve`).
"""

from enum import StrEnum
from typing import ClassVar

from tools.model.abstract import Entity, Id, Port, Rule, rule


class Capability(Port):
    """An interface a stack can offer: an inbound port the app code implements."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is hosted by a workload when its interface is served over a network (api)"),
        rule("commits its contract under `<s>/contracts/` when the interface has one"),
        rule("has a smoke probe"),
    )


class Provider(Port):
    """An interface a stack can use: an outbound port the app code calls.

    A supported provider with no binding has a generated one: the interface's contract must
    have a generator for the stack's language.
    """

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its binding is hand-declared, or generated for its stack's language"),
        rule("supported: its interface is supported, and it has a supported backend"),
        rule("lists the backends it can use; choosing among supported ones is an answer"),
        rule("has a fake for tests: its own, or its contract's"),
        rule("declares what it owns in its backend (e.g. table namespaces and the runner)"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "interface": "interfaces",
        "kinds": "package_kinds",
        "backends": "backends",
    }

    backends: tuple[Id, ...] = ()
    owns: tuple[str, ...] = ()
    """What its binding owns in its backend, e.g. "runner", "namespace: app tables"."""
    fake: str | None = None
    """A hand-declared binding's test double; a generated one uses its contract's."""
    module_flag: str | None = None
    """The `make module` option that gives a module an adapter over it, e.g. "DB=1"."""


class BackendSource(StrEnum):
    """Where a backend runs, relative to the repo."""

    SERVICE = "service"
    """A service layer's container in the checkout (and its prod equivalent)."""
    VENDOR = "vendor"
    """A vendor's product on a standard contract: a secret, a fake, a dev stand-in."""
    STACK = "stack"
    """Another stack's capability in the same repo."""
    EXTERNAL = "external"
    """Another party's API, through its contract document committed in this repo."""
    LOCAL = "local"
    """Files in the checkout (the data/ area)."""


class Backend(Entity):
    """What a provider talks to."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("service backends name their service layer, stack backends the capability"),
        rule("a stack backend's capability speaks its interface"),
        rule("supported vendor and external backends' interfaces have a contract"),
        rule("supported: what it names is supported"),
    )
    refs: ClassVar[dict[str, str]] = {
        "interface": "interfaces",
        "service": "services",
        "capability": "capabilities",
        "requires": "interfaces",
    }

    interface: Id
    source: BackendSource
    choice: str
    """Its value in `<s>_<interface>_backend`; unique among its interface's backends."""
    service: Id | None = None
    capability: Id | None = None
    requires: tuple[Id, ...] = ()
    """Interfaces the same stack must also use (schedules run on the queue)."""
