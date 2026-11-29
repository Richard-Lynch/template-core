"""Background tasks for the notes module (procrastinate)."""

import procrastinate

from spike.db.engine import make_engine, make_session_factory
from spike.modules.notes.adapters.db import SqlNoteRepository
from spike.modules.notes.ports.outbound import NoteRepository
from spike.settings import Settings

blueprint = procrastinate.Blueprint()


async def index(repository: NoteRepository, note_id: int) -> bool:
    """Index one note.

    Returns:
        False when the note no longer exists.
    """
    return await repository.mark_indexed(note_id)


@blueprint.task(name="notes.index_note", retry=3, queue="notes")
async def index_note(note_id: int) -> None:
    """Worker entry point: index a note against the real database."""
    engine = make_engine(Settings())
    try:
        await index(SqlNoteRepository(make_session_factory(engine)), note_id)
    finally:
        await engine.dispose()


class ProcrastinateNoteIndexQueue:
    """NoteIndexQueue that defers the procrastinate task."""

    async def enqueue(self, note_id: int) -> None:
        """Schedule a note for indexing."""
        await index_note.defer_async(note_id=note_id)
