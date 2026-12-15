"""Service layers: infrastructure the checkout runs."""

from tools.model.abstract import owned
from tools.model.layers import Service
from tools.model.operations import Lifecycle, Verb, VerbClass
from tools.model.runtime import DevService


def _v(name: str, summary: str) -> Verb:
    return Verb(id=name, title=name, summary=summary, owner="db", cls=VerbClass.LAYER, since="v3")


VERBS = (
    _v("db-shell", "A psql shell on this checkout's database."),
    _v("db-dump", "Dump the database to a file: FILE=..."),
    _v("db-restore", "Restore the database from a file: FILE=..."),
)

SERVICES = (
    Service(
        id="db",
        title="db",
        summary="Postgres for the checkout; usable unbound by any tool, or a stack's backend.",
        directory="db/",
        exports={"DATABASE_URL": "postgresql://.../<checkout>"},
        parts=(
            owned("db/PURPOSE.md"),
            owned("db/services.yaml", "Postgres, healthcheck, the pgdata volume"),
            owned("db/exports", "DATABASE_URL for every compose service (D151)"),
            owned("db/.env.example", "DATABASE_URL for tools outside the devcontainer"),
            owned("db/layer.mk", "db-shell, db-dump, db-restore (v3)"),
            owned("docs/template/db.md"),
        ),
    ),
)

DEV_SERVICES = (
    DevService(
        id="db.postgres",
        title="db",
        summary="Postgres with a healthcheck.",
        layer="db",
        name="db",
        image="postgres (pinned by digest)",
        volumes=("pgdata (checkout)",),
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="db.backup",
        title="Back up and restore the database",
        summary="Dump and restore this checkout's database.",
        owner="db",
        verbs=("db-dump", "db-restore"),
        verifies="a restored dump matches",
        since="v3",
    ),
)
