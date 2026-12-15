"""The python stack, in the order a person builds one.

Parameters, the stack, its package kinds, what it offers and uses, what it builds and runs, how
its code is shaped, and how it is operated.
"""

from tools.model.abstract import Status, example, owned, seeded
from tools.model.code import Example, Ring, Scaffold
from tools.model.data.core import constant, skill
from tools.model.kinds import PackageKind
from tools.model.layers import Stack
from tools.model.operations import Gate, Lifecycle, OutOfBand, Verb, VerbClass
from tools.model.ports import Capability, Provider
from tools.model.runtime import Artifact, DevService, Workload
from tools.model.selection import Parameter

PKG = "python/src/<package>"
APP = ("python.app",)

CONSTANTS = (
    constant(
        "python",
        "library_pythons",
        ("3.13", "3.14", "3.15"),
        "The Pythons a library is tested on: the SPEC 0 window, bumped each October (D16).",
    ),
    constant("python", "library_dev_python", "3.14", "A library's .python-version."),
    constant("python", "coverage_floor", 95, "The tests' coverage floor."),
)

PARAMETERS = (
    Parameter(
        id="python.package-name",
        title="package_name",
        summary="The importable package's name.",
        layer="python",
        key="package_name",
        pattern=r"[a-z][a-z0-9_]+",
        default="{{ project_name | replace('-', '_') }}",
    ),
    Parameter(
        id="python.version",
        title="python_version",
        summary="The one Python an app pins (a library tests a window of them).",
        layer="python",
        key="python_version",
        kinds=APP,
        default="3.14",
    ),
)

STACK = Stack(
    id="python",
    title="python",
    summary="Python with uv: apps, libraries and tools built from modules.",
    language="Python",
    toolchain="uv, ruff, pyrefly, pytest, prek, import-linter, deptry",
    directory="python/",
    not_offered={
        "web-app": "python serves no browser app; the web stack does.",
        "ios-app": "a client stack's job.",
        "android-app": "a client stack's job.",
    },
    parts=(
        owned("python/PURPOSE.md"),
        seeded("python/README.md"),
        owned("python/layer.mk", "the stack's verbs"),
        owned("python/pyproject.toml", "dependencies and tool settings"),
        owned("python/uv.lock", "the lockfile"),
        owned("python/.python-version"),
        owned("python/.gitignore"),
        owned("python/.pre-commit-config.yaml"),
        owned("python/.coveragerc.toml"),
        owned("python/ruff.base.toml"),
        seeded("python/ruff.toml"),
        owned("python/pyrefly.base.toml"),
        seeded("python/pyrefly.toml"),
        owned("python/pytest.toml"),
        owned("python/sgconfig.yml"),
        owned("python/astgrep/", "ast-grep rules and their tests"),
        seeded(f"{PKG}/__init__.py"),
        owned(f"{PKG}/py.typed"),
        seeded("python/tests/__init__.py"),
        seeded("python/tests/conftest.py"),
        owned("python/tests/live.py", "the live-test marker"),
        owned("python/tests/test_live.py"),
        owned("docs/template/python.md"),
    ),
)

PACKAGE_KINDS = (
    PackageKind(
        id="python.app",
        title="app",
        summary="Runs: one pinned Python, an image, workloads, built from modules.",
        stack="python",
        name="app",
        artifacts=("python.image",),
        release="images to GHCR (#17)",
        has_modules=True,
        parts=(
            owned("python/Dockerfile", "the prod image"),
            owned("python/.dockerignore"),
            owned("python/exports", "API_URL, the app's dev server, for every service (D151)"),
            seeded(f"{PKG}/main.py", "the app: settings, logging, modules"),
            seeded(f"{PKG}/settings.py"),
            seeded(f"{PKG}/registry.py", "the module registry"),
            owned(f"{PKG}/module.py", "the Module base class"),
            owned(f"{PKG}/observability.py"),
            owned(f"{PKG}/outbound/", "shared HTTP client and errors"),
            seeded(f"{PKG}/modules/__init__.py"),
            seeded(
                f"{PKG}/modules/common/",
                "shared ports and adapters",
                excludes=(f"{PKG}/modules/common/adapters/db.py",),
            ),
            owned("python/.importlinter", "the module ring contracts"),
            owned("python/importlinter.base.ini"),
            seeded("python/tests/test_app.py"),
            seeded("python/tests/modules/__init__.py"),
            seeded(
                "python/tests/modules/common/",
                excludes=("python/tests/modules/common/test_db.py",),
            ),
            owned("python/tests/outbound.py"),
            owned("python/tests/test_outbound.py"),
        ),
    ),
    PackageKind(
        id="python.library",
        title="library",
        summary="Installed by others: a Python version window, an API, api-check.",
        stack="python",
        name="library",
        artifacts=("python.wheel",),
        release="PyPI (release.yml)",
        offers=("package",),
        parts=(
            seeded("python/CHANGELOG.md", "its sections are the releases"),
            seeded("python/tests/test_version.py"),
        ),
    ),
    PackageKind(
        id="python.tool",
        title="tool",
        summary="A command installed with uv tool install (#68).",
        stack="python",
        name="tool",
        artifacts=("python.wheel",),
        release="git tag",
        offers=("cli", "package"),
        parts=(seeded("python/CHANGELOG.md"),),
        since="v3",
        issue=68,
    ),
)

CAPABILITIES = (
    Capability(
        id="python.cap.rest",
        title="python offers rest",
        summary="FastAPI routes from each module's REST adapter, on the api workload.",
        stack="python",
        interface="rest",
        kinds=APP,
        binding="FastAPI",
        parts=(owned("python/contracts/openapi.json", "the committed contract (v3)"),),
    ),
    Capability(
        id="python.cap.mcp",
        title="python offers mcp",
        summary="FastMCP tools from each module's MCP adapter, mounted on the api workload.",
        stack="python",
        interface="mcp",
        kinds=APP,
        binding="FastMCP",
        parts=(
            owned(".mcp.json", "the dev MCP server for agents in this checkout"),
            owned("python/contracts/mcp-tools.json", "the committed contract (v3)"),
        ),
    ),
    Capability(
        id="python.cap.cli",
        title="python offers cli",
        summary="A Typer command from the cli modules; the entrypoint when nothing is served.",
        stack="python",
        interface="cli",
        kinds=("python.app", "python.tool"),
        binding="Typer",
        parts=(seeded(f"{PKG}/cli.py", "the command"), seeded("python/tests/test_cli.py")),
    ),
    Capability(
        id="python.cap.docs-site",
        title="python offers docs-site",
        summary="A versioned docs site built with Zensical and published to GitHub Pages.",
        stack="python",
        interface="docs-site",
        binding="Zensical + mike",
        parts=(owned("python/zensical.toml"), seeded("python/docs/index.md")),
    ),
    Capability(
        id="python.cap.package",
        title="python offers package",
        summary="The importable API: its public surface (`__all__`), checked by api-check.",
        stack="python",
        interface="package",
        kinds=("python.library", "python.tool"),
        binding="uv build (sdist and wheel); api-check over `__all__`",
        since="v3",
    ),
)

PROVIDERS = (
    Provider(
        id="python.prov.sql",
        title="python uses sql",
        summary="SQLAlchemy models and Alembic migrations; the database's migration runner.",
        stack="python",
        interface="sql",
        kinds=APP,
        binding="SQLAlchemy + Alembic (psycopg)",
        backends=("postgres-service", "postgres-vendor"),
        owns=("runner: applies every history", "namespace: the app's tables"),
        fake="a per-test transaction on the checkout's database",
        module_flag="DB=1",
        parts=(
            owned(f"{PKG}/migrations/env.py"),
            owned(f"{PKG}/migrations/reset.py"),
            owned(f"{PKG}/migrations/script.py.mako"),
            owned(f"{PKG}/migrations/versions/__init__.py"),
            owned("python/tests/test_migrations.py"),
            owned("python/conftest.py", "the database fixtures"),
            seeded(f"{PKG}/modules/common/adapters/db.py", "the shared engine and session"),
            seeded("python/tests/modules/common/test_db.py"),
            owned("python/db.mk", "the binding's targets (v3)"),
        ),
    ),
    Provider(
        id="python.prov.queue",
        title="python uses queue",
        summary="procrastinate: modules enqueue jobs; the worker runs them.",
        stack="python",
        interface="queue",
        kinds=APP,
        binding="procrastinate",
        backends=("queue-postgres",),
        owns=("namespace: procrastinate_* (a history in Alembic's format)",),
        fake="procrastinate's in-memory connector",
        module_flag="QUEUE=1",
        parts=(
            owned(f"{PKG}/worker.py", "the procrastinate app and worker entry"),
            owned("python/tests/test_worker.py"),
            owned("python/queue.mk", "the binding's targets (v3)"),
        ),
    ),
    Provider(
        id="python.prov.schedule",
        title="python uses schedule",
        summary="procrastinate periodic tasks on the worker (F2: queue-backed in v3).",
        stack="python",
        interface="schedule",
        kinds=APP,
        binding="procrastinate periodic tasks",
        backends=("schedule-queue",),
        fake="call the task directly",
        since="v3",
    ),
    Provider(
        id="python.prov.storage",
        title="python uses storage",
        summary="Generated from the S3 contract: a client, a fake for tests, MinIO in dev (F4).",
        stack="python",
        interface="storage",
        kinds=APP,
        backends=("s3-vendor",),
        module_flag="STORAGE=1",
        since="v3",
    ),
    Provider(
        id="python.prov.datasets",
        title="python uses datasets",
        summary="Polars and DuckDB over files in the core's data/ area.",
        stack="python",
        interface="datasets",
        binding="Polars + DuckDB",
        backends=("data-dir",),
        fake="small fixture files",
        parts=(seeded(f"{PKG}/data.py"), seeded("python/tests/test_data.py")),
    ),
    Provider(
        id="python.prov.rest",
        title="python uses rest",
        summary="Call another party's API through a client generated from its OpenAPI (Q2).",
        stack="python",
        interface="rest",
        backends=("rest-external",),
        since="v3",
    ),
    Provider(
        id="python.prov.email",
        title="python uses email",
        summary="Send email (v4).",
        stack="python",
        interface="email",
        status=Status.PLANNED,
    ),
    Provider(
        id="python.prov.payments",
        title="python uses payments",
        summary="Take payments (v4).",
        stack="python",
        interface="payments",
        status=Status.PLANNED,
    ),
)

ARTIFACTS = (
    Artifact(
        id="python.image",
        title="python image",
        summary="python/Dockerfile: one image, one command per workload.",
        stack="python",
        destination="GHCR",
    ),
    Artifact(
        id="python.wheel",
        title="wheel and sdist",
        summary="The package's distributions: a library's go to PyPI, a tool's to a git tag.",
        stack="python",
        destination="python/dist/; a library's to PyPI (release.yml), a tool's to a git tag",
    ),
)

WORKLOADS = (
    Workload(
        id="python.api",
        title="api",
        summary="uvicorn serving REST and MCP.",
        stack="python",
        name="api",
        command="uvicorn <package>.main:app",
        hosts=("python.cap.rest", "python.cap.mcp"),
        health="/healthz",
        artifact="python.image",
    ),
    Workload(
        id="python.worker",
        title="worker",
        summary="The procrastinate worker: queued jobs and schedules.",
        stack="python",
        name="worker",
        command="procrastinate worker",
        hosts=("python.prov.queue", "python.prov.schedule"),
        switchable=True,
        artifact="python.image",
        dev_service="python.worker-dev",
    ),
)

DEV_SERVICES = (
    DevService(
        id="python.worker-dev",
        title="python-worker",
        summary="The worker with reload, once setup has synced.",
        layer="python",
        name="python-worker",
        image="the dev image",
        on_demand=True,
        parts=(owned("python/services.yaml", "the python-worker dev service"),),
    ),
)

RINGS = (
    Ring(
        id="python.domain",
        title="domain",
        summary="Entities and rules; imports nothing of the module's.",
        stack="python",
        order=1,
        holds="domain models and pure logic",
    ),
    Ring(
        id="python.ports",
        title="ports",
        summary="Interfaces the module's code calls.",
        stack="python",
        order=2,
        holds="protocols for each interface it uses",
    ),
    Ring(
        id="python.application",
        title="application",
        summary="Use cases built on the ports.",
        stack="python",
        order=3,
        holds="services and use cases",
    ),
    Ring(
        id="python.adapters",
        title="adapters",
        summary="Implementations: REST, MCP, CLI, SQL, jobs.",
        stack="python",
        order=4,
        holds="one adapter per interface offered or used",
    ),
)

SCAFFOLDS = (
    Scaffold(
        id="python.mod-feature",
        title="feature",
        summary="A vertical slice of the domain.",
        stack="python",
        rings=("python.domain", "python.ports", "python.application", "python.adapters"),
        optional_rings=("python.ports", "python.adapters"),
        offers=("rest", "mcp", "cli"),
        uses=("sql", "queue", "storage"),
        parts=(owned("python/scaffold/feature/", "the module template"),),
    ),
    Scaffold(
        id="python.mod-cli",
        title="cli",
        summary="A command group (admin, ops, backfills).",
        stack="python",
        rings=("python.application", "python.adapters"),
        offers=("cli",),
        parts=(owned("python/scaffold/cli/"),),
    ),
    Scaffold(
        id="python.mod-integration",
        title="integration",
        summary="An adapter to an external system.",
        stack="python",
        rings=("python.ports", "python.adapters"),
        uses=("rest",),
        parts=(owned("python/scaffold/integration/"),),
    ),
)

EXAMPLES = (
    Example(
        id="python.hello",
        title="hello",
        summary="Echo over every interface the app offers, and its database when it uses sql.",
        stack="python",
        module="hello",
        scaffold="python.mod-feature",
        parts=(
            example(f"{PKG}/modules/hello/", "domain, ports, application, adapters, MODULE.md"),
            example("python/tests/modules/hello/"),
            example(
                f"{PKG}/migrations/versions/hello_0001_echoes.py",
                "hello's table",
                when=("python.prov.sql",),
            ),
        ),
    ),
)


def _v(name: str, summary: str, owner: str = "python", **kw: object) -> Verb:
    return Verb.model_validate(
        {"id": name, "title": name, "summary": summary, "owner": owner, "cls": "layer", **kw}
    )


def _db(name: str, summary: str) -> Verb:
    return _v(name, summary, "python.prov.sql", cls=VerbClass.SHARED)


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
    _v("python-test-live", "Only the live tests, against real services.", v2_name="test-live"),
    _v("module-deps", "Each module's declared and actual imports.", v2_name="deps"),
    _v("module-deps-sync", "Rewrite depends_on from the imports.", v2_name="deps-sync"),
    _v("python-serve", "Dev server with reload.", "python.api", v2_name="serve", role="serve"),
    _v(
        "python-contract",
        "Write the committed contracts of what it offers (OpenAPI, MCP tools).",
        "python.api",
        since="v3",
    ),
    _v(
        "python-smoke",
        "Build the prod image, start it, probe it.",
        "python.image",
        v2_name="smoke",
        role="smoke",
    ),
    _v("python-build-image", "Build the prod image.", "python.image", since="v3", role="build"),
    _v(
        "python-publish",
        "Push the image to GHCR (#17).",
        "python.image",
        since="v3",
        role="publish",
    ),
    _v(
        "python-example-off",
        "Remove the hello example for good.",
        "python.hello",
        v2_name="example-off",
        role="off",
    ),
    _v(
        "python-worker-ping",
        "Defer a ping job; wait for the worker.",
        "python.worker",
        v2_name="worker-ping",
    ),
    _v(
        "python-build",
        "sdist and wheel into python/dist/.",
        "python.wheel",
        v2_name="build",
        role="build",
    ),
    _v(
        "python-api-check",
        "Fail on a breaking change to the public API since the last tag.",
        "python.cap.package",
        v2_name="api-check",
    ),
    _v(
        "python-test-on",
        "Tests on another Python: PYTHON=3.13.",
        "python.library",
        v2_name="test-on",
    ),
    _v(
        "python-pypi-setup",
        "Print the PyPI publisher form, filled in; check the name.",
        "python.library",
        since="v3",
    ),
    _v(
        "python-clients",
        "Regenerate the clients from python/contracts/external/.",
        "python.prov.rest",
        since="v3",
    ),
    _v("python-docs", "Docs with live reload.", "python.cap.docs-site"),
    _v("python-docs-build", "Build the site, strict.", "python.cap.docs-site"),
    _v(
        "python-docs-deploy",
        "Commit a version to gh-pages; CI pushes it.",
        "python.cap.docs-site",
        v2_name="docs-deploy",
    ),
    _db("db-migrate", "Migrate this checkout's database to every head."),
    _db("db-revision", "Write a revision for the models' changes."),
    _db("db-downgrade", "Migrate down to REV."),
    _db("db-reset", "Empty the database, then migrate to every head."),
)

GATES = (
    Gate(
        id="python.gate",
        title="python gate",
        summary="The python stack's checks.",
        layer="python",
        ref="core.workflows-ref",
        workflow=".github/workflows/python.yml",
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
        since="v3",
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
        id="python.example-off",
        number="L9c",
        title="Turn a layer's example off",
        summary="Remove the hello example for good.",
        owner="python.hello",
        verbs=("python-example-off",),
        skill="template-module",
        verifies="no hello; the gate passes",
    ),
    Lifecycle(
        id="python.module-deps",
        number="L11",
        title="Maintain module dependencies",
        summary="Keep each module's depends_on true to its imports.",
        owner="python",
        verbs=("module-deps", "module-deps-sync"),
        skill="template-module",
        verifies="lint's import contracts pass",
    ),
    Lifecycle(
        id="python.db-migrations",
        number="L13",
        title="Database migrations",
        summary="Write, apply, undo or reset migrations.",
        owner="python.prov.sql",
        verbs=("db-revision", "db-migrate", "db-downgrade", "db-reset"),
        skill="template-python-db",
        verifies="migrations apply from empty, reset and downgrade",
    ),
    Lifecycle(
        id="python.run-worker",
        title="Run the worker",
        summary="Run and check the worker locally.",
        owner="python.worker",
        verbs=("python-worker-ping",),
        skill="template-python-queue",
        verifies="the ping job runs",
        since="v3",
    ),
    Lifecycle(
        id="python.release-library",
        title="Release a library",
        summary="Bump the version and CHANGELOG; CI publishes to TestPyPI and PyPI.",
        owner="python.library",
        verbs=("python-pypi-setup", "python-build"),
        skill="template-python",
        out_of_band=("pypi-publishers",),
        verifies="the version is on PyPI and tagged",
        parts=(owned(".github/workflows/release.yml", "publishes on a merged version bump"),),
        since="v3",
    ),
    Lifecycle(
        id="python.publish-docs",
        title="Publish docs",
        summary="Deploy a versioned docs site.",
        owner="python.cap.docs-site",
        verbs=("python-docs-build", "python-docs-deploy"),
        skill="template-python",
        out_of_band=("pages-source",),
        verifies="the version is live on Pages",
        parts=(owned(".github/workflows/docs.yml", "pushes the docs site"),),
        since="v3",
    ),
)

SKILLS = (
    skill("template-python", "Work on the python stack: verbs, releases, docs.", "python"),
    skill(
        "template-python-db",
        "Migrations (renamed from template-db-migrations).",
        "python.prov.sql",
        since="v3",
    ),
    skill(
        "template-python-queue", "Jobs, the worker and schedules.", "python.prov.queue", since="v3"
    ),
    skill(
        "template-python-storage",
        "Storage: the generated client, its fake and MinIO.",
        "python.prov.storage",
        since="v3",
    ),
)
