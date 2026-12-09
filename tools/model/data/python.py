"""The python stack: its ports and bindings, kinds, runtime, code shapes and operations."""

from tools.model.abstract import Status
from tools.model.code import Example, ModuleFlag, ModuleKind, ModuleLayer
from tools.model.layers import Stack
from tools.model.operations import (
    Gate,
    Lifecycle,
    LifecycleWorkflow,
    OutOfBand,
    Skill,
    Verb,
    VerbClass,
)
from tools.model.ports import (
    Backend,
    BackendKind,
    Capability,
    CapabilityBinding,
    Frontend,
    FrontendKind,
    Provider,
    ProviderBinding,
)
from tools.model.runtime import Artifact, DevService, PackageKind, Workload

PKG = "python/src/<package>"


def _v(
    name: str,
    summary: str,
    owner: str = "python",
    *,
    v2: str | None = None,
    status: Status = Status.SUPPORTED,
) -> Verb:
    cls = VerbClass.SHARED if name.startswith("db-") else VerbClass.LAYER
    return Verb(
        id=name, title=name, summary=summary, owner=owner, cls=cls, v2_name=v2, status=status
    )


NEW = Status.NEW
VERBS = (
    _v("python-setup", "Install dependencies; creates or refreshes python/uv.lock."),
    _v("python-check", "The stack's gate (CI's python job)."),
    _v("python-lint", "prek hooks over python/, ast-grep rule tests, deptry."),
    _v("python-types", "pyrefly."),
    _v("python-test", "pytest with coverage."),
    _v("python-fix", "Format and autofix."),
    _v("python-audit", "Known vulnerabilities in the locked dependencies."),
    _v("python-upgrade", "Upgrade every dependency inside the cooldown."),
    _v("python-add", "Add dependencies inside the cooldown: ARGS=httpx2."),
    _v("python-test-live", "Only the live tests, against real services.", v2="test-live"),
    _v("module-deps", "Each module's declared and actual imports.", v2="deps"),
    _v("module-deps-sync", "Rewrite depends_on from the imports.", v2="deps-sync"),
    _v("python-serve", "Dev server with reload.", "python.api", v2="serve"),
    _v("python-smoke", "Build the prod image, start it, probe it.", "python.image", v2="smoke"),
    _v("python-build-image", "Build the prod image.", "python.image", status=NEW),
    _v("python-publish", "Push the image to GHCR (#17).", "python.image", status=NEW),
    _v(
        "python-example-off", "Remove the hello example for good.", "python.hello", v2="example-off"
    ),
    _v(
        "python-worker-ping",
        "Defer a ping job; wait for the worker.",
        "python.worker",
        v2="worker-ping",
    ),
    _v("python-build", "sdist and wheel into python/dist/.", "python.wheel", v2="build"),
    _v("python-test-on", "Tests on another Python: PYTHON=3.13.", "python.library", v2="test-on"),
    _v(
        "python-api-check",
        "Fail on a breaking API change since the last tag.",
        "python.library",
        v2="api-check",
    ),
    _v(
        "python-pypi-setup",
        "Print the PyPI publisher form, filled in; check the name.",
        "python.wheel",
        status=NEW,
    ),
    _v(
        "python-contract",
        "Write the committed contracts (OpenAPI, MCP tools).",
        "python.rest",
        status=NEW,
    ),
    _v("python-docs", "Docs with live reload.", "python.docs-site"),
    _v("python-docs-build", "Build the site, strict.", "python.docs-site"),
    _v(
        "python-docs-deploy",
        "Commit a version to gh-pages; CI pushes it.",
        "python.docs-site",
        v2="docs-deploy",
    ),
    _v(
        "db-migrate",
        "Migrate this checkout's database to every head.",
        "python.db",
    ),
    _v(
        "db-revision",
        "Write a revision for the models' changes.",
        "python.db",
    ),
    _v("db-downgrade", "Migrate down to REV.", "python.db"),
    _v(
        "db-reset",
        "Empty the database, then migrate to every head.",
        "python.db",
    ),
)

CAPABILITY_BINDINGS = (
    CapabilityBinding(
        id="python.rest",
        title="python provides rest",
        summary="FastAPI routes from each module's REST adapter, on the api workload.",
        stack="python",
        interface="rest",
        adapter="FastAPI",
        paths=(f"{PKG}/main.py", f"{PKG}/modules/<m>/adapters/rest.py"),
        hosted_by="python.api",
        contract_file="python/contracts/openapi.json",
        frontends=("web-rest-client", "http-client"),
        verbs=("python-contract",),
    ),
    CapabilityBinding(
        id="python.mcp",
        title="python provides mcp",
        summary="FastMCP tools from each module's MCP adapter, mounted on the api workload.",
        stack="python",
        interface="mcp",
        adapter="FastMCP",
        paths=(f"{PKG}/modules/<m>/adapters/mcp.py",),
        hosted_by="python.api",
        contract_file="python/contracts/mcp-tools.json",
        frontends=("mcp-agent",),
    ),
    CapabilityBinding(
        id="python.cli",
        title="python provides cli",
        summary="A Typer command from the cli modules; the entrypoint when nothing is served.",
        stack="python",
        interface="cli",
        adapter="Typer",
        paths=(f"{PKG}/cli.py", f"{PKG}/modules/<m>/adapters/cli.py"),
        frontends=("person-terminal",),
    ),
    CapabilityBinding(
        id="python.docs-site",
        title="python provides docs-site",
        summary="A versioned docs site built with Zensical and published to GitHub Pages.",
        stack="python",
        interface="docs-site",
        adapter="Zensical + mike",
        paths=("python/docs/", "python/zensical.toml"),
        frontends=("person-reader",),
        verbs=("python-docs", "python-docs-build", "python-docs-deploy"),
    ),
)

PROVIDER_BINDINGS = (
    ProviderBinding(
        id="python.db",
        title="python relies on db",
        summary="SQLAlchemy models and Alembic migrations; the database's migration runner.",
        stack="python",
        interface="db",
        adapter="SQLAlchemy + Alembic (psycopg)",
        paths=(f"{PKG}/migrations/", f"{PKG}/modules/<m>/adapters/db.py"),
        make_file="python/db.mk",
        backends=("postgres-service", "postgres-hosted"),
        owns=("runner: applies every history", "namespace: the app's tables"),
        fake="a per-test transaction on the checkout's database",
        verbs=("db-migrate", "db-revision", "db-downgrade", "db-reset"),
    ),
    ProviderBinding(
        id="python.queue",
        title="python relies on queue",
        summary="procrastinate: modules enqueue jobs; the worker runs them.",
        stack="python",
        interface="queue",
        adapter="procrastinate",
        paths=(f"{PKG}/modules/<m>/adapters/jobs.py",),
        make_file="python/queue.mk",
        backends=("queue-postgres",),
        owns=("namespace: procrastinate_* (a history in Alembic's format)",),
        fake="procrastinate's in-memory connector",
    ),
    ProviderBinding(
        id="python.schedule",
        title="python relies on schedule",
        summary="procrastinate periodic tasks on the worker (F2: queue-backed in v3).",
        stack="python",
        interface="schedule",
        adapter="procrastinate periodic tasks",
        paths=(f"{PKG}/modules/<m>/adapters/schedules.py",),
        backends=("schedule-queue",),
        fake="call the task directly",
        status=Status.NEW,
    ),
    ProviderBinding(
        id="python.storage",
        title="python relies on storage",
        summary="An S3 client adapter, a fake for tests, MinIO in dev (F4).",
        stack="python",
        interface="storage",
        adapter="S3 client (boto3)",
        paths=(f"{PKG}/modules/<m>/adapters/storage.py",),
        make_file="python/storage.mk",
        backends=("s3-hosted",),
        fake="an in-memory object store",
        status=Status.NEW,
    ),
    ProviderBinding(
        id="python.datasets",
        title="python relies on datasets",
        summary="Polars and DuckDB over files in data/ (the data option).",
        stack="python",
        interface="datasets",
        adapter="Polars + DuckDB",
        paths=("data/",),
        backends=("data-dir",),
        fake="small fixture files",
    ),
)

BACKENDS = (
    Backend(
        id="postgres-service",
        title="Postgres in the checkout",
        summary="The db service's container in dev; a managed Postgres in prod.",
        interface="db",
        kind=BackendKind.SERVICE,
        service="db",
    ),
    Backend(
        id="postgres-hosted",
        title="Hosted Postgres",
        summary="A managed Postgres (Neon, RDS) with no checkout container (v4).",
        interface="db",
        kind=BackendKind.HOSTED,
        env_vars="DATABASE_URL",
        status=Status.PLANNED,
    ),
    Backend(
        id="queue-postgres",
        title="Queue on Postgres",
        summary="procrastinate's tables in the db service's Postgres.",
        interface="queue",
        kind=BackendKind.SERVICE,
        service="db",
    ),
    Backend(
        id="schedule-queue",
        title="Schedules on the queue",
        summary="Periodic tasks in procrastinate, so on Postgres; standalone later (F2).",
        interface="schedule",
        kind=BackendKind.SERVICE,
        service="db",
        status=Status.NEW,
    ),
    Backend(
        id="s3-hosted",
        title="S3-compatible storage",
        summary="A hosted bucket in prod; MinIO in dev; a fake in tests.",
        interface="storage",
        kind=BackendKind.HOSTED,
        stand_in="minio",
        env_vars="S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY",
        status=Status.NEW,
    ),
    Backend(
        id="data-dir",
        title="The data/ area",
        summary="Local files in the checkout, ignored by git.",
        interface="datasets",
        kind=BackendKind.LOCAL,
    ),
)

FRONTENDS = (
    Frontend(
        id="http-client",
        title="Another service",
        summary="Any program calling the REST API through its OpenAPI contract.",
        interface="rest",
        kind=FrontendKind.EXTERNAL,
    ),
    Frontend(
        id="mcp-agent",
        title="An AI agent",
        summary="An MCP client such as Claude.",
        interface="mcp",
        kind=FrontendKind.AGENT,
    ),
    Frontend(
        id="person-reader",
        title="A person reading docs",
        summary="Reads the published docs in a browser.",
        interface="docs-site",
        kind=FrontendKind.PERSON,
    ),
    Frontend(
        id="person-terminal",
        title="A person at a terminal",
        summary="Runs the command.",
        interface="cli",
        kind=FrontendKind.PERSON,
    ),
)

STACK = Stack(
    id="python",
    title="python",
    summary="Python with uv: apps, libraries and tools built from modules.",
    language="Python 3.14",
    toolchain="uv, ruff, pyrefly, pytest, prek, import-linter, deptry",
    lockfile="python/uv.lock",
    directory="python/",
    declaration="python/layer.toml",
    make_file="python/layer.mk",
    docs_page="docs/template/python.md",
    kinds=("python.app", "python.library", "python.tool"),
    module_kinds=("python.mod-feature", "python.mod-cli", "python.mod-integration"),
    capabilities=(
        Capability(
            id="python.cap.rest",
            title="rest",
            summary="Serve a REST API.",
            interface="rest",
            kinds=("python.app",),
            binding="python.rest",
        ),
        Capability(
            id="python.cap.mcp",
            title="mcp",
            summary="Serve MCP tools.",
            interface="mcp",
            kinds=("python.app",),
            binding="python.mcp",
        ),
        Capability(
            id="python.cap.cli",
            title="cli",
            summary="Ship a command.",
            interface="cli",
            kinds=("python.app", "python.tool"),
            binding="python.cli",
        ),
        Capability(
            id="python.cap.docs-site",
            title="docs-site",
            summary="Publish a docs site.",
            interface="docs-site",
            binding="python.docs-site",
        ),
    ),
    providers=(
        Provider(
            id="python.prov.db",
            title="db",
            summary="Data in Postgres, with migrations.",
            interface="db",
            kinds=("python.app",),
            binding="python.db",
            flag="python.flag-db",
        ),
        Provider(
            id="python.prov.queue",
            title="queue",
            summary="Enqueue and run jobs.",
            interface="queue",
            kinds=("python.app",),
            binding="python.queue",
            flag="python.flag-queue",
        ),
        Provider(
            id="python.prov.schedule",
            title="schedule",
            summary="Run work on timers.",
            interface="schedule",
            kinds=("python.app",),
            binding="python.schedule",
            status=Status.NEW,
        ),
        Provider(
            id="python.prov.storage",
            title="storage",
            summary="Store files in S3.",
            interface="storage",
            kinds=("python.app",),
            binding="python.storage",
            flag="python.flag-storage",
            status=Status.NEW,
        ),
        Provider(
            id="python.prov.datasets",
            title="datasets",
            summary="Analyse local files.",
            interface="datasets",
            binding="python.datasets",
        ),
        Provider(
            id="python.prov.rest",
            title="rest (client)",
            summary="Call another API through a client generated from its OpenAPI (open question).",
            interface="rest",
            status=Status.PLANNED,
        ),
        Provider(
            id="python.prov.email",
            title="email",
            summary="Send email (v4).",
            interface="email",
            status=Status.PLANNED,
        ),
        Provider(
            id="python.prov.payments",
            title="payments",
            summary="Take payments (v4).",
            interface="payments",
            status=Status.PLANNED,
        ),
    ),
    not_provided={
        "web-app": "python serves no browser app; the web stack does.",
        "ios-app": "a client stack's job.",
        "android-app": "a client stack's job.",
    },
    not_consumed={"mcp": "apps aren't MCP clients; agents are."},
    gate="python",
    skill="template-python",
    example="python.hello",
    verbs=tuple(v.id for v in VERBS if v.owner == "python"),
)

PACKAGE_KINDS = (
    PackageKind(
        id="python.app",
        title="app",
        summary="Runs: one pinned Python, an image, workloads.",
        stack="python",
        artifacts=("python.image",),
        release="images to GHCR (#17)",
    ),
    PackageKind(
        id="python.library",
        title="library",
        summary="Installed by others: a Python version window and api-check.",
        stack="python",
        artifacts=("python.wheel",),
        release="PyPI (release.yml)",
    ),
    PackageKind(
        id="python.tool",
        title="tool",
        summary="A command installed with uv tool install (#68).",
        stack="python",
        artifacts=("python.tool-release",),
        release="git tag",
        status=Status.NEW,
        issue=68,
    ),
)

ARTIFACTS = (
    Artifact(
        id="python.image",
        title="python image",
        summary="python/Dockerfile: one image, one command per workload.",
        stack="python",
        build="python-build-image",
        publish="python-publish",
        destination="GHCR",
        workloads=("python.api", "python.worker"),
    ),
    Artifact(
        id="python.wheel",
        title="wheel and sdist",
        summary="The library's distributions.",
        stack="python",
        build="python-build",
        destination="PyPI, through release.yml",
    ),
    Artifact(
        id="python.tool-release",
        title="tool release",
        summary="A tagged release installed with uv tool install.",
        stack="python",
        build="python-build",
        destination="git tag",
        status=Status.NEW,
    ),
)

WORKLOADS = (
    Workload(
        id="python.api",
        title="api",
        summary="uvicorn serving REST and MCP.",
        stack="python",
        command="uvicorn <package>.main:app",
        hosts=("python.rest", "python.mcp"),
        derived=True,
        health="/healthz",
        smoke="python-smoke",
        dev_verb="python-serve",
    ),
    Workload(
        id="python.worker",
        title="worker",
        summary="The procrastinate worker: queued jobs and schedules.",
        stack="python",
        command="procrastinate worker",
        hosts=("python.queue", "python.schedule"),
        derived=False,
        smoke="python-worker-ping",
        dev_service="python-worker",
    ),
)

DEV_SERVICES = (
    DevService(
        id="python-worker",
        title="python-worker",
        summary="The worker with reload, once setup has synced.",
        stack="python",
        compose_file="python/services.yaml",
        image="the dev image",
    ),
    DevService(
        id="minio",
        title="minio",
        summary="An S3 stand-in for the storage binding.",
        stack="python",
        compose_file="python/services.yaml",
        image="minio/minio",
        volumes=("minio-data (checkout)",),
        status=Status.NEW,
    ),
)

MODULE_LAYERS = (
    ModuleLayer(
        id="python.domain",
        title="domain",
        summary="Entities and rules; imports nothing of the module's.",
        stack="python",
        order=1,
        holds="domain models and pure logic",
    ),
    ModuleLayer(
        id="python.ports",
        title="ports",
        summary="Interfaces the module's code calls.",
        stack="python",
        order=2,
        holds="protocols for each provider it uses",
    ),
    ModuleLayer(
        id="python.application",
        title="application",
        summary="Use cases built on the ports.",
        stack="python",
        order=3,
        holds="services and use cases",
    ),
    ModuleLayer(
        id="python.adapters",
        title="adapters",
        summary="Implementations: REST, MCP, CLI, db, jobs.",
        stack="python",
        order=4,
        holds="one adapter per capability served and provider used",
    ),
)

MODULE_FLAGS = (
    ModuleFlag(
        id="python.flag-db",
        title="DB=1",
        summary="Give the module a db adapter and its models.",
        stack="python",
        flag="DB=1",
        provider="db",
    ),
    ModuleFlag(
        id="python.flag-queue",
        title="QUEUE=1",
        summary="Give the module a jobs adapter to enqueue with.",
        stack="python",
        flag="QUEUE=1",
        provider="queue",
        status=Status.NEW,
    ),
    ModuleFlag(
        id="python.flag-storage",
        title="STORAGE=1",
        summary="Give the module a storage adapter (name proposed).",
        stack="python",
        flag="STORAGE=1",
        provider="storage",
        status=Status.NEW,
    ),
)

MODULE_KINDS = (
    ModuleKind(
        id="python.mod-feature",
        title="feature",
        summary="A vertical slice of the domain.",
        stack="python",
        layers=("python.domain", "python.ports", "python.application", "python.adapters"),
        optional_layers=("python.ports", "python.adapters"),
        serves=("rest", "mcp", "cli"),
        flags=("python.flag-db", "python.flag-queue", "python.flag-storage"),
    ),
    ModuleKind(
        id="python.mod-cli",
        title="cli",
        summary="A command group (admin, ops, backfills).",
        stack="python",
        layers=("python.application", "python.adapters"),
        serves=("cli",),
    ),
    ModuleKind(
        id="python.mod-integration",
        title="integration",
        summary="An adapter to an external system.",
        stack="python",
        layers=("python.ports", "python.adapters"),
    ),
)

EXAMPLES = (
    Example(
        id="python.hello",
        title="hello",
        summary="Echo over every interface the app serves, and the db when it has one.",
        stack="python",
        module="hello",
        kind="python.mod-feature",
        off="python-example-off",
    ),
)

GATES = (
    Gate(
        id="python",
        title="python gate",
        summary="The python stack's checks.",
        layer="python",
        caller=".github/workflows/python.yml",
        workflow="workflows/.github/workflows/python.yml",
        ruleset=".github/rulesets/ci-python.json",
        runs=("python-check", "python-audit"),
    ),
)

OUT_OF_BAND = (
    OutOfBand(
        id="pypi-publishers",
        title="Register PyPI trusted publishers",
        summary="Add pending publishers on PyPI and TestPyPI before the first release.",
        where="https://pypi.org/manage/account/publishing/ and test.pypi.org",
        values=(
            "owner Richard-Lynch",
            "the repo",
            "workflow release.yml",
            "environments pypi / testpypi",
        ),
        check="python-pypi-setup",
        status=Status.NEW,
    ),
    OutOfBand(
        id="pages-source",
        title="Set the Pages source",
        summary="Point GitHub Pages at the gh-pages branch.",
        where="GitHub: Settings > Pages",
        values=("branch gh-pages",),
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="example-off",
        number="L9c",
        title="Turn a layer's example off",
        summary="Remove the hello example for good.",
        owner="python.hello",
        verbs=("python-example-off",),
        skill="template-module",
        verifies="no hello; the gate passes",
    ),
    Lifecycle(
        id="module-deps",
        number="L11",
        title="Maintain module dependencies",
        summary="Keep each module's depends_on true to its imports.",
        owner="python",
        verbs=("module-deps", "module-deps-sync"),
        skill="template-module",
        verifies="lint's import contracts pass",
    ),
    Lifecycle(
        id="db-migrations",
        number="L13",
        title="Database migrations",
        summary="Write, apply, undo or reset migrations.",
        owner="python.db",
        verbs=("db-revision", "db-migrate", "db-downgrade", "db-reset"),
        skill="template-python-db",
        verifies="migrations apply from empty, reset and downgrade",
    ),
    Lifecycle(
        id="run-worker",
        number="new",
        title="Run the worker",
        summary="Run and check the worker locally.",
        owner="python.worker",
        verbs=("python-worker-ping",),
        skill="template-python-queue",
        verifies="the ping job runs",
        status=Status.NEW,
    ),
    Lifecycle(
        id="release-library",
        number="new",
        title="Release a library",
        summary="Bump the version and CHANGELOG; CI publishes to TestPyPI and PyPI.",
        owner="python.wheel",
        verbs=("python-pypi-setup", "python-build"),
        skill="template-python",
        out_of_band=("pypi-publishers",),
        verifies="the version is on PyPI and tagged",
        status=Status.NEW,
    ),
    Lifecycle(
        id="publish-docs",
        number="new",
        title="Publish docs",
        summary="Deploy a versioned docs site.",
        owner="python.docs-site",
        verbs=("python-docs-build", "python-docs-deploy"),
        skill="template-python",
        out_of_band=("pages-source",),
        verifies="the version is live on Pages",
        status=Status.NEW,
    ),
)

LIFECYCLE_WORKFLOWS = (
    LifecycleWorkflow(
        id="release",
        title="release.yml",
        summary="Publishes a library on a merged version bump.",
        file=".github/workflows/release.yml",
        lifecycle="release-library",
    ),
    LifecycleWorkflow(
        id="docs",
        title="docs.yml",
        summary="Pushes the docs site.",
        file=".github/workflows/docs.yml",
        lifecycle="publish-docs",
    ),
)

SKILLS = (
    Skill(
        id="template-python",
        title="template-python",
        summary="Work on the python stack: verbs, releases, docs.",
        owner="python",
        status=Status.NEW,
    ),
    Skill(
        id="template-python-db",
        title="template-python-db",
        summary="Migrations (renamed from template-db-migrations).",
        owner="python.db",
        status=Status.NEW,
    ),
    Skill(
        id="template-python-queue",
        title="template-python-queue",
        summary="Jobs, the worker and schedules.",
        owner="python.queue",
        status=Status.NEW,
    ),
    Skill(
        id="template-python-storage",
        title="template-python-storage",
        summary="Storage: the adapter, fake and MinIO.",
        owner="python.storage",
        status=Status.NEW,
    ),
)
