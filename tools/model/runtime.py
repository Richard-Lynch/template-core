"""What a stack produces: package kinds, artifacts, workloads and dev services."""

from typing import ClassVar

from tools.model.abstract import Check, Id, Rule, RuntimeUnit, rule


class PackageKind(RuntimeUnit):
    """What a stack's package is: app, library or tool. Decides artifacts and allowed ports."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("lists the artifacts it produces and its release path"),
        rule("is covered by at least one supported example setup"),
    )
    refs: ClassVar[dict[str, str]] = {"stack": "stacks", "artifacts": "artifacts"}

    artifacts: tuple[Id, ...]
    release: str
    """Where it ships, e.g. "GHCR images", "PyPI", "git tag"."""


class Artifact(RuntimeUnit):
    """What a build produces."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a build verb and, unless local-only, a publish verb"),
        rule("is smoked after it is built", Check.BEHAVIOUR),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "build": "verbs",
        "publish": "verbs",
        "workloads": "workloads",
    }

    build: Id
    publish: Id | None = None
    destination: str
    workloads: tuple[Id, ...] = ()
    """The workloads this artifact can run (an image runs one per command)."""


class Workload(RuntimeUnit):
    """A process that runs in production. It hosts capability bindings or consumes providers."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a command, and a health check when it serves a network interface"),
        rule("hosts at least one binding"),
        rule("has a smoke verb and a dev form (a dev service or a serve verb)"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "hosts": "*bindings",
        "smoke": "verbs",
        "dev_service": "dev_services",
        "dev_verb": "verbs",
    }

    command: str
    hosts: tuple[Id, ...]
    """Capability or provider bindings this process runs."""
    derived: bool
    """True when it exists because a hosted binding is selected (api), false when chosen."""
    health: str | None = None
    smoke: Id
    dev_service: Id | None = None
    dev_verb: Id | None = None


class DevService(RuntimeUnit):
    """A container in the checkout's compose: a workload's or a backend's dev form."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is defined only in its layer's services.yaml"),
        rule("is named `<l>` or `<l>-<role>`"),
        rule("has a healthcheck and declares its volumes"),
    )
    refs: ClassVar[dict[str, str]] = {"stack": "*layers"}

    compose_file: str
    image: str
    volumes: tuple[str, ...] = ()
