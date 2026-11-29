"""Pydantic schemas: the single source of truth for every boundary (HTTP and MCP)."""

from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

DEFAULT_NAME = "world"

Name = Annotated[str, Field(min_length=1, max_length=100, description="Who to greet.")]


class HelloRequest(BaseModel):
    """Who to greet. Every field is optional."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name = DEFAULT_NAME


class Greeting(BaseModel):
    """A greeting, stamped with when it was issued (UTC)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    message: str
    issued_at: AwareDatetime
