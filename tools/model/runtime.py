"""What a stack produces and runs: artifacts, workloads, and the checkout's dev services."""

from typing import ClassVar

from tools.model.abstract import Entity, Id, Rule, RuntimeUnit, rule


class Artifact(RuntimeUnit):
    """What a build produces."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("owns one build verb and, unless local-only, one publish verb (`Verb.role`)"),
        rule("an image owns a smoke verb, run after it is built"),
    )

    destination: str


class Workload(RuntimeUnit):
    """A process that runs in production. It runs whenever a port it hosts is selected."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("has a command, and a health check when it serves a network interface"),
        rule("hosts at least one port of its stack"),
        rule("runs from an artifact, and has a dev form (a dev service or a serve verb)"),
    )
    refs: ClassVar[dict[str, str]] = {
        "stack": "stacks",
        "artifact": "artifacts",
        "hosts": "*ports",
        "dev_service": "dev_services",
    }

    artifact: Id
    """The artifact it runs from (an image runs one command per workload)."""
    name: str
    """Its key in `<s>_<name>` when it is switchable."""
    command: str
    hosts: tuple[Id, ...]
    """The capabilities or providers this process runs."""
    switchable: bool = False
    """A selection may turn it off (an API that only enqueues for another repo's worker)."""
    health: str | None = None
    dev_service: Id | None = None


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
