"""Service layers: infrastructure the checkout runs."""

from tools.model.abstract import Status
from tools.model.layers import Service
from tools.model.operations import Lifecycle, Verb, VerbClass
from tools.model.runtime import DevService


def _v(name: str, summary: str) -> Verb:
    return Verb(
        id=name, title=name, summary=summary, owner="db", cls=VerbClass.LAYER, status=Status.NEW
    )


VERBS = (
    _v("db-shell", "A psql shell on this checkout's database."),
    _v("db-dump", "Dump the database to a file: FILE=..."),
    _v("db-restore", "Restore the database from a file: FILE=..."),
)

SERVICES = (
    Service(
        id="db",
        title="db",
        summary="Postgres for the checkout; usable unbound by any tool, or bound by a stack.",
        directory="db/",
        declaration="db/layer.toml",
        make_file="db/layer.mk",
        docs_page="docs/template/db.md",
        dev_services=("db",),
        exports={"DATABASE_URL": "postgresql://.../<checkout>"},
        verbs=tuple(v.id for v in VERBS),
    ),
)

DEV_SERVICES = (
    DevService(
        id="db",
        title="db",
        summary="Postgres with a healthcheck.",
        stack="db",
        compose_file="db/services.yaml",
        image="postgres (pinned by digest)",
        volumes=("pgdata (checkout)",),
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="db-backup",
        number="new",
        title="Back up and restore the database",
        summary="Dump and restore this checkout's database.",
        owner="db",
        verbs=("db-dump", "db-restore"),
        verifies="a restored dump matches",
        status=Status.NEW,
    ),
)

CAPABILITY_BINDINGS = ()
PROVIDER_BINDINGS = ()
BACKENDS = ()
FRONTENDS = ()
PACKAGE_KINDS = ()
ARTIFACTS = ()
WORKLOADS = ()
MODULE_LAYERS = ()
MODULE_KINDS = ()
MODULE_FLAGS = ()
EXAMPLES = ()
GATES = ()
LIFECYCLE_WORKFLOWS = ()
OUT_OF_BAND = ()
SKILLS = ()
