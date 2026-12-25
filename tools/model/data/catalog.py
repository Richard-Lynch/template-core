"""Example setups: each one a selection, with what it's for and how it differs."""

from tools.model.abstract import Status
from tools.model.selection import Profile, Selection, StackChoice

S, PL, DF = Status.SUPPORTED, Status.PLANNED, Status.DEFERRED


def py(
    kind: str,
    offers: tuple[str, ...] = (),
    uses: dict[str, str] | None = None,
    off: tuple[str, ...] = (),
) -> tuple[str, StackChoice]:
    return "python", StackChoice(kind=f"python.{kind}", offers=offers, uses=uses or {}, off=off)


def web(rest: str | None = None) -> tuple[str, StackChoice]:
    """The web app, using rest on `rest` (a backend id) when given."""
    return "web", StackChoice(kind="web.app", uses={"rest": rest} if rest else {})


def sel(
    *stacks: tuple[str, StackChoice],
    services: tuple[str, ...] = (),
    parameters: dict[str, str] | None = None,
) -> Selection:
    return Selection(parameters=parameters or {}, stacks=dict(stacks), services=services)


DB = {"sql": "postgres-service"}
JOBS = {"sql": "postgres-service", "queue": "queue-postgres"}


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
    since: str | None = None,
) -> Profile:
    """A profile; its selection names the project after it.

    Returns:
        The profile.
    """
    params = {"project_name": pid, **selection.parameters}
    return Profile(
        id=pid,
        title=pid,
        summary=purpose,
        status=status,
        since=since,
        purpose=purpose,
        differs=differs,
        selection=selection.model_copy(update={"parameters": params}),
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
        "Installed, not run; offers its package.",
        sel(py("library")),
        real="devkit-core (until #68)",
        e2e=True,
    ),
    p(
        "library-docs",
        S,
        "A library with a versioned docs site.",
        "library + docs-site: a second offer.",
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
        "api-client",
        S,
        "A client library for another party's REST API.",
        "library + rest used through a client generated from their OpenAPI (Q2).",
        sel(py("library", uses={"rest": "rest-external"})),
        since="v3",
    ),
    p(
        "cli-tool",
        S,
        "A command installed with uv tool install.",
        "Installed, offers a command and its package, released by tag (#68).",
        sel(py("tool")),
        target="devkit-core",
        since="v3",
    ),
    p(
        "empty-app",
        S,
        "An app shell with nothing offered yet.",
        "Allowed (2.3): no special rule.",
        sel(py("app")),
        since="v3",
    ),
    p(
        "cli-app",
        S,
        "A local command over the app's modules.",
        "An app whose only offer is cli.",
        sel(py("app", ("cli",))),
        since="v3",
    ),
    p(
        "rest-app",
        S,
        "An internal HTTP API.",
        "rest only; api runs because rest is offered.",
        sel(py("app", ("rest",))),
    ),
    p("mcp-app", S, "An MCP server for agents.", "mcp only.", sel(py("app", ("mcp",)))),
    p(
        "app-default",
        S,
        "One app for people and agents.",
        "rest and mcp.",
        sel(py("app", ("rest", "mcp"))),
        e2e=True,
    ),
    p(
        "data-app",
        S,
        "Analytics over local files.",
        "app-default + datasets.",
        sel(py("app", ("rest", "mcp"), {"datasets": "data-dir"})),
    ),
    p(
        "crud-app",
        S,
        "An app with its data in Postgres.",
        "python uses db: the runner.",
        sel(py("app", ("rest",), DB)),
    ),
    p(
        "storage-app",
        S,
        "An app that stores files in S3.",
        "The first vendor backend (F4); its binding is generated from the S3 contract.",
        sel(py("app", ("rest",), {"storage": "s3-vendor"})),
        since="v3",
    ),
    p(
        "jobs-app",
        S,
        "An app with background jobs.",
        "API plus worker on the queue.",
        sel(py("app", ("rest",), JOBS)),
    ),
    p(
        "enqueue-only",
        S,
        "An API that enqueues for another repo's worker.",
        "queue with the worker turned off.",
        sel(py("app", ("rest",), JOBS, off=("python.worker",))),
        since="v3",
    ),
    p(
        "worker-app",
        S,
        "A background processor with no API.",
        "worker without api.",
        sel(py("app", (), JOBS)),
        since="v3",
    ),
    p(
        "scheduled-worker",
        S,
        "A scheduled sync with no API.",
        "schedules on the queue (F2).",
        sel(py("app", (), {**JOBS, "schedule": "schedule-queue"})),
        since="v3",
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
        "A UI on another party's API.",
        "web uses rest on an external backend.",
        sel(web("rest-external")),
    ),
    p(
        "static-site",
        S,
        "A site with no API.",
        "web with nothing used.",
        sel(web()),
        since="v3",
    ),
    p(
        "web-db",
        S,
        "A UI beside a Postgres other tools use.",
        "static-site + an unbound db.",
        sel(web(), services=("db",)),
    ),
    p(
        "full-stack",
        S,
        "A UI over its own API.",
        "web's rest backed by python's rest.",
        sel(py("app", ("rest",)), web("rest-own")),
        e2e=True,
    ),
    p(
        "full-stack-db",
        S,
        "A card-game engine with an API, MCP, a CLI and a UI.",
        "Everything at once.",
        sel(
            py("app", ("rest", "mcp", "cli"), {**DB, "datasets": "data-dir"}),
            web("rest-own"),
        ),
        real="app-any-deck",
    ),
    p(
        "ui-on-vendor-plus-mcp",
        S,
        "A UI on another party's API, agents on your MCP tools.",
        "Both stacks, wired to different APIs.",
        sel(py("app", ("mcp",)), web("rest-external")),
        since="v3",
    ),
    p(
        "ssr-app",
        DF,
        "A server-rendered site.",
        "web with web_serving: ssr (Q3), not a separate stack.",
        sel(web(), parameters={"web_serving": "ssr"}),
    ),
    p(
        "ios-client",
        PL,
        "A native iOS app.",
        "A second client stack.",
        sel(("ios", StackChoice(kind="ios.app"))),
    ),
    p(
        "android-client",
        PL,
        "An Android app.",
        "A client stack like iOS.",
        sel(("android", StackChoice(kind="android.app"))),
    ),
    p(
        "ansible-role",
        PL,
        "Ansible roles for machine config.",
        "Roles, not an app (#45).",
        sel(("ansible", StackChoice(kind="ansible.roles"))),
        target="ansible-mac",
    ),
    p(
        "deploy-repo",
        PL,
        "An Ansible repo that deploys on every merge.",
        "Units, not an app (#374).",
        sel(("deploy", StackChoice(kind="deploy.units"))),
    ),
)
