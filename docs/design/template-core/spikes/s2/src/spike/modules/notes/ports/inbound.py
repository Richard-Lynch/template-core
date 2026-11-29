"""Use cases the notes module offers."""

from typing import Protocol

from spike.modules.notes.domain.models import NewNote, Note
from spike.modules.notes.ports.outbound import NoteIndexQueue, NoteRepository


class NotesService(Protocol):
    """Notes use cases (async, OD-4)."""

    async def create(self, note: NewNote) -> Note:
        """Store a note and schedule it for indexing."""
        ...

    async def recent(self, limit: int = 10) -> list[Note]:
        """Return the newest notes."""
        ...


class Notes:
    """The NotesService implementation, wired with its outbound ports."""

    def __init__(self, repository: NoteRepository, queue: NoteIndexQueue) -> None:
        self._repository = repository
        self._queue = queue

    async def create(self, note: NewNote) -> Note:
        """Store a note and schedule it for indexing.

        Returns:
            The stored note.
        """
        stored = await self._repository.add(note)
        await self._queue.enqueue(stored.id)
        return stored

    async def recent(self, limit: int = 10) -> list[Note]:
        """Return the newest notes.

        Returns:
            Up to ``limit`` notes, newest first.
        """
        return await self._repository.list_recent(limit)
