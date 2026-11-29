"""Notes domain: framework-free models."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NewNote(BaseModel):
    """A note before it is stored."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(min_length=1, max_length=200)
    body: str = ""


class Note(NewNote):
    """A stored note."""

    id: int
    created_at: datetime
    indexed: bool = False
