"""Example setups: each one a selection, with what it's for and how it differs."""

from tools.model.abstract import Status
from tools.model.catalog import Profile, Selection, StackChoice

S, N, PL = Status.SUPPORTED, Status.NEW, Status.PLANNED


def py(
    kind: str,
    caps: tuple[str, ...] = (),
    provs: dict[str, str] | None = None,
    workloads: tuple[str, ...] = (),
) -> tuple[str, StackChoice]:
    return "python", StackChoice(
        kind=f"python.{kind}", capabilities=caps, providers=provs or {}, workloads=workloads
    )


def web(api: str | None = None) -> tuple[str, StackChoice]:
    return "web", StackChoice(
        kind="web.app", capabilities=("web-app",), providers={"rest": api} if api else {}
    )


def sel(*stacks: tuple[str, StackChoice], services: tuple[str, ...] = ()) -> Selection:
    return Selection(stacks=dict(stacks), services=services)


DB = {"db": "postgres-service"}
JOBS = {"db": "postgres-service", "queue": "queue-postgres"}


def p(  # ruff: ignore[too-many-arguments] a catalog row reads best as one call
    pid: str,
    status: Status,
    purpose: str,
    differs: str,
    selection: Selection,
    *,
    real: str | None = None,
    target: str | None = None,
    e2e: bool = False,
) -> Profile:
    return Profile(
        id=pid,
        title=pid,
        summary=purpose,
        status=status,
        purpose=purpose,
        differs=differs,
        selection=selection,
        real_repo=real,
        target_repo=target,
        e2e=e2e,
    )


PROFILES = (
    p(
        "bare",
        S,
        "A repo of config or docs.",
        "No stack: only the core.",
        sel(),
        real="config-renovate",
    ),
    p(
        "library",
        S,
        "A client library others install from PyPI.",
        "Installed, not run.",
        sel(py("library")),
        real="devkit-core (until #68)",
        e2e=True,
    ),
    p(
        "library-docs",
        S,
        "A library with a versioned docs site.",
        "library + the docs-site capability.",
        sel(py("library", ("docs-site",))),
        real="agent-sessions",
    ),
    p(
        "library-db",
        S,
        "A library whose tests use a real Postgres.",
        "library beside an unbound db.",
        sel(py("library"), services=("db",)),
    ),
    p(
        "cli-tool",
        N,
        "A command installed with uv tool install.",
        "Installed, ships a command, released by tag (#68).",
        sel(py("tool", ("cli",))),
        target="devkit-core",
    ),
    p(
        "empty-app",
        N,
        "An app shell with nothing served yet.",
        "Allowed (2.3): no special rule.",
        sel(py("app")),
    ),
    p(
        "cli-app",
        N,
        "A local command over the app's modules.",
        "An app whose only capability is cli.",
        sel(py("app", ("cli",))),
    ),
    p(
        "rest-service",
        S,
        "An internal HTTP API.",
        "rest only; api is derived.",
        sel(py("app", ("rest",))),
    ),
    p("mcp-service", S, "An MCP server for agents.", "mcp only.", sel(py("app", ("mcp",)))),
    p(
        "app-default",
        S,
        "One service for people and agents.",
        "rest and mcp.",
        sel(py("app", ("rest", "mcp"))),
        e2e=True,
    ),
    p(
        "data-service",
        S,
        "Analytics over local files.",
        "app-default + datasets.",
        sel(py("app", ("rest", "mcp"), {"datasets": "data-dir"})),
    ),
    p(
        "crud-service",
        S,
        "A service with data in Postgres.",
        "python relies on db: the runner.",
        sel(py("app", ("rest",), DB)),
    ),
    p(
        "storage-app",
        N,
        "An app that stores files in S3.",
        "The first hosted backend (F4).",
        sel(py("app", ("rest",), {"storage": "s3-hosted"})),
    ),
    p(
        "jobs-service",
        S,
        "A service with background jobs.",
        "API plus worker on the queue.",
        sel(py("app", ("rest",), JOBS, ("worker",))),
    ),
    p(
        "enqueue-only",
        N,
        "An API that enqueues for another repo's worker.",
        "queue without a worker.",
        sel(py("app", ("rest",), JOBS)),
    ),
    p(
        "worker-app",
        N,
        "A background processor with no API.",
        "worker without api.",
        sel(py("app", (), JOBS, ("worker",))),
    ),
    p(
        "scheduled-worker",
        N,
        "A scheduled sync with no API.",
        "schedules on the queue (F2).",
        sel(py("app", (), {**JOBS, "schedule": "schedule-queue"}, ("worker",))),
    ),
    p(
        "db-only",
        S,
        "A Postgres for any tool.",
        "db unbound: verbs, docs, DATABASE_URL.",
        sel(services=("db",)),
        e2e=True,
    ),
    p(
        "spa",
        S,
        "A frontend on a vendor's API.",
        "web relies on rest from a vendor.",
        sel(web("vendor-rest")),
    ),
    p("static-site", N, "A site with no API.", "web with no provider.", sel(web())),
    p(
        "web-db",
        S,
        "A frontend beside a Postgres other tools use.",
        "spa + an unbound db.",
        sel(web(), services=("db",)),
    ),
    p(
        "full-stack",
        S,
        "A UI over its own API.",
        "web's rest backed by python's rest.",
        sel(py("app", ("rest",)), web("python-rest")),
        e2e=True,
    ),
    p(
        "full-stack-db",
        S,
        "A card-game engine with an API, MCP, a CLI and a UI.",
        "Everything at once.",
        sel(py("app", ("rest", "mcp", "cli"), {**DB, "datasets": "data-dir"}), web("python-rest")),
        real="app-any-deck",
    ),
    p(
        "ui-on-vendor-plus-mcp",
        N,
        "A UI on a vendor's API, agents on your MCP tools.",
        "Both stacks, wired to different APIs.",
        sel(py("app", ("mcp",)), web("vendor-rest")),
    ),
    p(
        "ios-app",
        PL,
        "A native iOS app.",
        "A second client stack.",
        sel(("ios", StackChoice(kind="ios.app", capabilities=("ios-app",)))),
    ),
    p(
        "android-app",
        PL,
        "An Android app.",
        "A client stack like iOS.",
        sel(("android", StackChoice(kind="android.app", capabilities=("android-app",)))),
    ),
    p(
        "next-app",
        PL,
        "A server-rendered Next.js site.",
        "Server rendering (#39).",
        sel(("web-next", StackChoice(kind="web-next.app", capabilities=("web-app",)))),
    ),
    p(
        "ansible-role",
        PL,
        "Ansible roles for machine config.",
        "Roles, not an app (#45).",
        sel(("ansible", StackChoice(kind="ansible.roles"))),
        target="ansible-mac",
    ),
)
