import procrastinate
import pytest
from procrastinate.testing import InMemoryConnector
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from spike.modules.notes.adapters.db import InMemoryNoteRepository, SqlNoteRepository
from spike.modules.notes.adapters.tasks import ProcrastinateNoteIndexQueue, index
from spike.modules.notes.domain.models import NewNote
from spike.modules.notes.ports.inbound import Notes, NotesService
from spike.modules.notes.ports.outbound import NoteRepository


@pytest.mark.anyio
async def test_create_defers_an_index_job(in_memory_app: InMemoryConnector) -> None:
    service: NotesService = Notes(InMemoryNoteRepository(), ProcrastinateNoteIndexQueue())

    note = await service.create(NewNote(title="hello"))

    [job] = in_memory_app.jobs.values()
    assert job["task_name"] == "notes:notes.index_note"
    assert job["args"] == {"note_id": note.id}
    assert job["queue_name"] == "notes"


@pytest.mark.anyio
async def test_worker_runs_the_ping_job(worker_app: procrastinate.App) -> None:
    ping = worker_app.tasks["ping"]
    await ping.defer_async()

    await worker_app.run_worker_async(wait=False, install_signal_handlers=False)

    connector = worker_app.connector
    assert isinstance(connector, InMemoryConnector)
    assert [j["status"] for j in connector.jobs.values()] == ["succeeded"]


@pytest.mark.anyio
async def test_index_marks_note() -> None:
    repository: NoteRepository = InMemoryNoteRepository()
    note = await repository.add(NewNote(title="t"))

    assert await index(repository, note.id)
    assert not await index(repository, 999)
    stored = await repository.get(note.id)
    assert stored is not None
    assert stored.indexed


@pytest.mark.anyio
async def test_sql_repository_round_trip(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository: NoteRepository = SqlNoteRepository(session_factory)

    first = await repository.add(NewNote(title="first", body="b"))
    second = await repository.add(NewNote(title="second"))

    assert first.created_at.tzinfo is not None
    assert await repository.get(first.id) == first
    assert await repository.get(12345) is None
    assert [n.id for n in await repository.list_recent(10)] == [second.id, first.id]
    assert await repository.mark_indexed(first.id)
    assert not await repository.mark_indexed(12345)
    reloaded = await repository.get(first.id)
    assert reloaded is not None
    assert reloaded.indexed
