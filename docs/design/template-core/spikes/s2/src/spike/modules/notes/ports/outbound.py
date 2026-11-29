"""Ports the notes module needs from the outside world."""

from typing import Protocol

from spike.modules.notes.domain.models import NewNote, Note


class NoteRepository(Protocol):
    """Persistence for notes."""

    async def add(self, note: NewNote) -> Note:
        """Store a new note and return it with its id."""
        ...

    async def get(self, note_id: int) -> Note | None:
        """Return the note, or None when it does not exist."""
        ...

    async def list_recent(self, limit: int) -> list[Note]:
        """Return the newest notes first."""
        ...

    async def mark_indexed(self, note_id: int) -> bool:
        """Flag a note as indexed; False when it does not exist."""
        ...


class NoteIndexQueue(Protocol):
    """Background indexing of notes."""

    async def enqueue(self, note_id: int) -> None:
        """Schedule a note for indexing."""
        ...
