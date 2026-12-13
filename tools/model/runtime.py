"""What a stack produces and runs: artifacts, workloads, and the checkout's dev services."""

from typing import ClassVar

from tools.model.abstract import Entity, Id, Rule, RuntimeUnit, rule


class Artifact(RuntimeUnit):
    """What a build produces."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a build verb and, unless local-only, a publish verb"),
        rule("is smoked after it is built"),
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
    """A process that runs in production. It runs whenever a port it hosts is selected."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a command, and a health check when it serves a network interface"),
        rule("hosts at least one port"),
        rule("has a smoke verb and a dev form (a dev service or a serve verb)"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "hosts": "*ports",
        "smoke": "verbs",
        "dev_service": "dev_services",
        "dev_verb": "verbs",
    }

    name: str
    """Its key in `<s>_<name>` when it is switchable."""
    command: str
    hosts: tuple[Id, ...]
    """The capabilities or providers this process runs."""
    switchable: bool = False
    """A selection may turn it off (an API that only enqueues for another repo's worker)."""
    health: str | None = None
    smoke: Id
    dev_service: Id | None = None
    dev_verb: Id | None = None


class DevService(Entity):
    """A container in the checkout's compose: a layer's, a workload's or a stand-in's."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("is defined only in its layer's compose file"),
        rule("is named `<l>` or `<l>-<role>` (the core's: its role)"),
        rule("has a healthcheck and declares its volumes"),
    )
    refs: ClassVar[dict[str, str]] = {"layer": "*layers"}

    layer: Id
    name: str
    """The compose service name."""
    image: str
    volumes: tuple[str, ...] = ()
    on_demand: bool = False
    """Runs only while something selected names it (a workload's dev form, a contract's
    stand-in); otherwise whenever its layer is selected."""
