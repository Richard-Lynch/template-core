"""Ports, bindings and their counterparts.

A stack's capabilities are the interfaces it can provide; its providers are the interfaces it
can rely on. Each port is implemented by a binding (the adapter). A provider binding talks to a
backend; a capability binding is talked to by frontends. A backend can be another stack's
capability, which is how stacks in one repo wire together (web's rest provider is backed by
python's rest capability).
"""

from enum import StrEnum
from typing import ClassVar

from tools.model.abstract import Binding, Counterpart, Id, Port, Rule, rule


class Capability(Port):
    """An interface a stack can provide: an inbound port the app code implements."""

    rules: ClassVar[tuple[Rule, ...]] = (rule("its binding is a capability binding"),)
    refs: ClassVar[dict[str, str]] = {
        "interface": "interfaces",
        "kinds": "package_kinds",
        "binding": "capability_bindings",
    }

    binding: Id | None = None


class Provider(Port):
    """An interface a stack can rely on: an outbound port the app code calls."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("its binding is a provider binding"),
        rule("names its module flag when modules opt in to it"),
    )
    refs: ClassVar[dict[str, str]] = {
        "interface": "interfaces",
        "kinds": "package_kinds",
        "binding": "provider_bindings",
        "flag": "module_flags",
    }

    binding: Id | None = None
    flag: Id | None = None


class CapabilityBinding(Binding):
    """The adapter that offers an interface, e.g. FastAPI for rest."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("names the workload that hosts it, or is the image's entrypoint"),
        rule("commits its contract file when the interface has a contract format"),
        rule("lists the frontends that may use it"),
        rule("has a smoke probe"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "interface": "interfaces",
        "verbs": "verbs",
        "hosted_by": "workloads",
        "frontends": "frontends",
    }

    hosted_by: Id | None = None
    contract_file: str | None = None
    frontends: tuple[Id, ...] = ()


class ProviderBinding(Binding):
    """The adapter that relies on an interface, e.g. SQLAlchemy and Alembic for db."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("lists the backends it can use; selecting one is an answer"),
        rule("has a fake or fixture for tests"),
        rule("declares what it owns in its backend (e.g. table namespaces and the runner)"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "interface": "interfaces",
        "verbs": "verbs",
        "backends": "backends",
    }

    backends: tuple[Id, ...]
    owns: tuple[str, ...] = ()
    """What this binding owns in its backend, e.g. "runner", "namespace: app tables"."""
    fake: str | None = None


class BackendKind(StrEnum):
    SERVICE = "service"
    """A service layer's container in the checkout (and its prod equivalent)."""
    HOSTED = "hosted"
    """Someone else's service: needs a secret, a fake and a dev stand-in."""
    STACK = "stack"
    """Another stack's capability in the same repo."""
    EXTERNAL = "external"
    """Another team's or vendor's interface, through its committed contract."""
    LOCAL = "local"
    """Files in the checkout (e.g. the data/ area)."""


class Backend(Counterpart):
    """What a provider binding talks to."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("service backends name the service layer they require"),
        rule("hosted backends declare a secret, a fake and a dev stand-in"),
        rule("stack backends name the capability binding they use"),
    )
    refs: ClassVar[dict[str, str]] = {
        "interface": "interfaces",
        "service": "services",
        "capability_binding": "capability_bindings",
        "stand_in": "dev_services",
    }

    kind: BackendKind
    service: Id | None = None
    capability_binding: Id | None = None
    stand_in: Id | None = None
    env_vars: str | None = None
    """The environment variables that carry its connection settings and credentials."""


class FrontendKind(StrEnum):
    STACK = "stack"
    """Another stack's provider in the same repo."""
    AGENT = "agent"
    """An AI agent (an MCP client)."""
    PERSON = "person"
    """A person at a terminal or browser."""
    EXTERNAL = "external"
    """Another repo or service."""


class Frontend(Counterpart):
    """What talks to a capability binding."""

    refs: ClassVar[dict[str, str]] = {
        "interface": "interfaces",
        "provider_binding": "provider_bindings",
    }

    kind: FrontendKind
    provider_binding: Id | None = None
