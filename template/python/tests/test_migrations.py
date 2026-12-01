"""The migrations, round trip: up to every head, nothing left to autogenerate, down to base, up.

managed by template-core (the db stack). `alembic check` fails here when a row changed with no
revision for it: `make db-revision MSG="what changed"` writes one.
"""

import pytest
from alembic import command

from conftest import alembic_config, scratch_database


@pytest.mark.integration
def test_migrations_round_trip(worker_id: str) -> None:
    with scratch_database(f"migrations_{worker_id}") as url:
        config = alembic_config(url)
        command.upgrade(config, "heads")
        command.check(config)
        command.downgrade(config, "base")
        command.upgrade(config, "heads")
