"""The procrastinate app: every module's tasks, one Postgres-backed queue."""

import asyncio

import procrastinate

from spike.modules.notes.adapters.tasks import blueprint as notes_tasks
from spike.settings import Settings

app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=Settings().libpq_url),
    import_paths=["spike.modules.notes.adapters.tasks"],
)
app.add_tasks_from(notes_tasks, namespace="notes")


@app.task(name="ping", queue="smoke")
async def ping() -> str:
    """Smoke job: proves a worker picks jobs up.

    Returns:
        A fixed reply.
    """
    return "pong"


async def run() -> None:
    """Run a worker until cancelled."""
    async with app.open_async():
        await app.run_worker_async(install_signal_handlers=True)


def main() -> None:
    """Console script: ``spike-worker``."""
    asyncio.run(run())
