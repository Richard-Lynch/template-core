"""Alembic environment: sync psycopg 3, the app's metadata, procrastinate's revisions."""

import importlib
import importlib.util
import pkgutil

from alembic import context
from sqlalchemy import create_engine, pool

import spike.modules
from spike.db.base import Base
from spike.settings import Settings


def import_rows() -> None:
    """Import every module's ``adapters.db`` so its rows register on ``Base.metadata``."""
    for module in pkgutil.iter_modules(spike.modules.__path__):
        name = f"spike.modules.{module.name}.adapters.db"
        if importlib.util.find_spec(name) is not None:
            importlib.import_module(name)


import_rows()
target_metadata = Base.metadata


def include_name(name: str | None, type_: str, _parent: object) -> bool:
    """Leave procrastinate's schema to procrastinate's own revisions.

    Returns:
        False for procrastinate tables, so autogenerate never drops them.
    """
    return not (type_ == "table" and name is not None and name.startswith("procrastinate_"))


def run_offline() -> None:
    """Emit SQL without a connection."""
    context.configure(
        url=str(Settings().database_url),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    """Run against the database (sync engine on the same psycopg 3 driver)."""
    engine = create_engine(str(Settings().database_url), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_server_default=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
