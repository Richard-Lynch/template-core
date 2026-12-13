"""Interfaces: the contracts stacks offer and use, including client apps, with their formats."""

from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_serializer

from tools.model.abstract import Entity, Id, Part, Rule, rule


class Direction(StrEnum):
    """Which way a stack meets an interface."""

    OFFER = "offer"
    """The stack offers it, through a capability."""
    USE = "use"
    """The stack uses it, through a provider."""


class InterfaceFamily(StrEnum):
    API = "api"
    """Called over a network by programs (rest, mcp)."""
    LIBRARY = "library"
    """Imported by other code (package)."""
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


class Audience(StrEnum):
    """Who reaches an offered interface from outside the repo."""

    PERSON = "person"
    """A person at a terminal, a browser or a phone."""
    AGENT = "agent"
    """An AI agent (an MCP client)."""
    PROGRAM = "program"
    """Another program: one calling an API, or code importing a package."""


class Generator(BaseModel):
    """How a provider's binding is generated from a contract in one language."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    language: str
    """A stack's `language`, exactly."""
    tool: str
    """What generates or wires the binding, e.g. "openapi-typescript + openapi-fetch + zod"."""
    parts: tuple[Part, ...] = ()
    """The files it brings into the using stack; `<s>` is that stack's directory."""


class Contract(BaseModel):
    """A wire contract: enough to generate the using side's binding where a generator exists."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    format: str
    """E.g. "OpenAPI 3.1", "S3 API", "SQL (Postgres)"."""
    generators: tuple[Generator, ...] = ()
    """One per language that can use the interface without a hand-declared binding."""
    fake: str | None = None
    """The test double a generated binding comes with."""
    stand_in: Id | None = None
    """The dev service that stands in for a vendor backend in the checkout (MinIO for S3)."""
    env_vars: tuple[str, ...] = ()
    """The environment variables that carry a backend's connection settings and credentials."""


class Interface(Entity):
    """A contract between two parties, independent of how either side implements it."""

    rules: ClassVar[tuple[Rule, ...]] = (
        rule("allows at least one direction"),
        rule("an offered interface names its audience"),
        rule("structures its contract where it has a wire format (OpenAPI, S3, SQL)"),
        rule("at least one stack has a port for it, or it is planned"),
    )

    family: InterfaceFamily
    directions: frozenset[Direction]
    audience: tuple[Audience, ...] = ()
    """Who outside the repo reaches a stack that offers it."""
    contract: Contract | None = None

    def generator(self, language: str) -> Generator | None:
        """This interface's generator for `language`.

        Returns:
            The generator, or None when the contract has none for that language.
        """
        gens = self.contract.generators if self.contract else ()
        return next((g for g in gens if g.language == language), None)

    @field_serializer("directions")
    def _directions_in_order(self, directions: frozenset[Direction]) -> list[Direction]:
        """A set dumps in hash order, which varies per process: dump in declaration order."""
        return [d for d in Direction if d in directions]
