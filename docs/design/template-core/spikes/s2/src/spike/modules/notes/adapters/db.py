"""SQL adapter for the notes repository."""

from datetime import datetime

from sqlalchemy import String, Text, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from spike.db.base import Base
from spike.db.engine import transaction
from spike.modules.notes.domain.models import NewNote, Note


class NoteRow(Base):
    """ORM row for a note."""

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    indexed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class SqlNoteRepository:
    """NoteRepository backed by Postgres through SQLAlchemy async."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def add(self, note: NewNote) -> Note:
        """Store a new note.

        Returns:
            The stored note with its id and timestamp.
        """
        async with transaction(self._factory) as session:
            row = NoteRow(title=note.title, body=note.body)
            session.add(row)
            await session.flush()
            await session.refresh(row)
            return Note.model_validate(row, from_attributes=True)

    async def get(self, note_id: int) -> Note | None:
        """Return the note, or None.

        Returns:
            The note, or None when absent.
        """
        async with self._factory() as session:
            row = await session.get(NoteRow, note_id)
            return None if row is None else Note.model_validate(row, from_attributes=True)

    async def list_recent(self, limit: int) -> list[Note]:
        """Return the newest notes first.

        Returns:
            Up to ``limit`` notes.
        """
        stmt = select(NoteRow).order_by(NoteRow.created_at.desc(), NoteRow.id.desc()).limit(limit)
        async with self._factory() as session:
            rows = await session.scalars(stmt)
            return [Note.model_validate(row, from_attributes=True) for row in rows]

    async def mark_indexed(self, note_id: int) -> bool:
        """Flag a note as indexed.

        Returns:
            False when the note does not exist.
        """
        stmt = (
            update(NoteRow).where(NoteRow.id == note_id).values(indexed=True).returning(NoteRow.id)
        )
        async with transaction(self._factory) as session:
            updated = await session.scalar(stmt)
            return updated is not None


class InMemoryNoteRepository:
    """NoteRepository fake for tests and the db-less example."""

    def __init__(self) -> None:
        self._notes: dict[int, Note] = {}

    async def add(self, note: NewNote) -> Note:
        """Store a new note.

        Returns:
            The stored note.
        """
        stored = Note(
            id=len(self._notes) + 1, created_at=datetime.now().astimezone(), **note.model_dump()
        )
        self._notes[stored.id] = stored
        return stored

    async def get(self, note_id: int) -> Note | None:
        """Return the note, or None.

        Returns:
            The note, or None when absent.
        """
        return self._notes.get(note_id)

    async def list_recent(self, limit: int) -> list[Note]:
        """Return the newest notes first.

        Returns:
            Up to ``limit`` notes.
        """
        return sorted(self._notes.values(), key=lambda n: (n.created_at, n.id), reverse=True)[
            :limit
        ]

    async def mark_indexed(self, note_id: int) -> bool:
        """Flag a note as indexed.

        Returns:
            False when the note does not exist.
        """
        note = self._notes.get(note_id)
        if note is None:
            return False
        self._notes[note_id] = note.model_copy(update={"indexed": True})
        return True
