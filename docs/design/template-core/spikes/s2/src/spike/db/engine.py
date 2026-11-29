"""Async engine and session factory."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from spike.settings import Settings


def make_engine(settings: Settings) -> AsyncEngine:
    """Build the process-wide async engine (psycopg 3)."""
    return create_async_engine(str(settings.database_url), pool_pre_ping=True)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build a session factory that keeps loaded attributes after commit."""
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def transaction(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    """Open a session in a transaction that commits on success and rolls back on error.

    Yields:
        The session bound to the open transaction.
    """
    async with factory() as session, session.begin():
        yield session
