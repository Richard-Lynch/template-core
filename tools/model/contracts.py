"""Interfaces: the contracts stacks provide and consume, including client apps."""

from enum import StrEnum
from typing import ClassVar

from pydantic import field_serializer

from tools.model.abstract import Entity, Rule, rule


class Direction(StrEnum):
    """Which way a stack meets an interface."""

    PROVIDE = "provide"
    """The stack offers it: a capability."""
    CONSUME = "consume"
    """The stack relies on it: a provider."""


class InterfaceKind(StrEnum):
    API = "api"
    """Called over a network by programs (rest, mcp)."""
    COMMAND = "command"
    """Run by a person or script (cli)."""
    CLIENT_APP = "client-app"
    """Used by a person through an app (web-app, ios-app, docs-site)."""
    DATA = "data"
    """Stored and queried (db, storage, datasets)."""
    MESSAGING = "messaging"
    """Work or messages handed on (queue, schedule, email)."""
    COMMERCE = "commerce"
    """Money moved (payments)."""


class Interface(Entity):
    """A contract between two parties, independent of how either side implements it."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("allows at least one direction"),
        rule("names its contract format where it has a schema (OpenAPI, JSON Schema)"),
        rule("every stack declares, per allowed direction, a port or n/a with a reason"),
        rule("at least one stack can bind it, or it is planned"),
    )

    kind: InterfaceKind
    directions: frozenset[Direction]
    contract: str | None = None
    """The committed contract format, when there is one (e.g. "OpenAPI 3.1")."""

    @field_serializer("directions")
    def _directions_in_order(self, directions: frozenset[Direction]) -> list[Direction]:
        """A set dumps in hash order, which varies per process: dump in declaration order."""
        return [d for d in Direction if d in directions]
