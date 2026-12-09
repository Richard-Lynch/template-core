"""The web stack: a browser app (React, TypeScript, Vite) served by nginx."""

from tools.model.abstract import Status
from tools.model.code import Example, ModuleKind, ModuleLayer
from tools.model.layers import Stack
from tools.model.operations import Gate, Lifecycle, Skill, Verb, VerbClass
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

NEW = Status.NEW


def _v(name: str, summary: str, owner: str = "web", status: Status = Status.SUPPORTED) -> Verb:
    return Verb(
        id=name, title=name, summary=summary, owner=owner, cls=VerbClass.LAYER, status=status
    )


VERBS = (
    _v("web-setup", "Install dependencies; creates or refreshes web/pnpm-lock.yaml."),
    _v("web-check", "The stack's gate (CI's web jobs)."),
    _v("web-lint", "Prettier and ESLint with the module layers."),
    _v("web-types", "tsc."),
    _v("web-test", "Vitest with coverage."),
    _v("web-fix", "Format and autofix."),
    _v("web-audit", "Known vulnerabilities in every locked dependency."),
    _v("web-upgrade", "Upgrade every dependency inside its range and the cooldown."),
    _v("web-add", "Add dependencies inside the cooldown, exact versions."),
    _v("web-build", "The production bundle into web/dist/.", "web.web-app"),
    _v("web-test-live", "Only the live tests, against a real API.", status=NEW),
    _v("web-example-off", "Remove the hello example for good.", "web.hello"),
    _v("web-build-image", "Build the nginx image serving web/dist.", "web.image", NEW),
    _v("web-smoke", "Run the image; check / and a deep link.", "web.image", NEW),
    _v("web-publish", "Push the image to GHCR.", "web.image", NEW),
    _v("web-contract", "Regenerate the API client and zod schemas.", "web.rest", NEW),
)

CAPABILITY_BINDINGS = (
    CapabilityBinding(
        id="web.web-app",
        title="web provides web-app",
        summary="A React app from the web modules' ui, served by nginx in prod.",
        stack="web",
        interface="web-app",
        adapter="React + Vite; nginx in prod",
        paths=("web/src/app/", "web/src/modules/<m>/ui/"),
        hosted_by="web.static",
        frontends=("person-browser",),
        verbs=("web-build",),
    ),
)

PROVIDER_BINDINGS = (
    ProviderBinding(
        id="web.rest",
        title="web relies on rest",
        summary="A typed client and zod schemas generated from a committed OpenAPI.",
        stack="web",
        interface="rest",
        adapter="openapi-typescript + openapi-fetch + zod",
        paths=("web/src/api/", "web/contracts/"),
        backends=("python-rest", "vendor-rest"),
        fake="the module's fake adapter",
        verbs=("web-contract",),
        status=NEW,
    ),
)

BACKENDS = (
    Backend(
        id="python-rest",
        title="This repo's python API",
        summary="web_api: own. The client is generated from python's committed OpenAPI.",
        interface="rest",
        kind=BackendKind.STACK,
        capability_binding="python.rest",
    ),
    Backend(
        id="vendor-rest",
        title="A vendor's API",
        summary="web_api: external. Their OpenAPI is committed under web/contracts/.",
        interface="rest",
        kind=BackendKind.EXTERNAL,
        status=NEW,
    ),
)

FRONTENDS = (
    Frontend(
        id="web-rest-client",
        title="This repo's web app",
        summary="web's rest provider, generated from python's contract.",
        interface="rest",
        kind=FrontendKind.STACK,
        provider_binding="web.rest",
    ),
    Frontend(
        id="person-browser",
        title="A person in a browser",
        summary="Uses the web app or reads the docs.",
        interface="web-app",
        kind=FrontendKind.PERSON,
    ),
)

STACK = Stack(
    id="web",
    title="web",
    summary="A browser app in TypeScript with React and Vite, built from modules.",
    language="TypeScript",
    toolchain="pnpm, Vite, Vitest, ESLint, Prettier, tsc",
    lockfile="web/pnpm-lock.yaml",
    directory="web/",
    declaration="web/layer.toml",
    make_file="web/layer.mk",
    docs_page="docs/template/web.md",
    kinds=("web.app",),
    module_kinds=("web.mod-feature", "web.mod-integration"),
    capabilities=(
        Capability(
            id="web.cap.web-app",
            title="web-app",
            summary="Serve a browser app.",
            interface="web-app",
            binding="web.web-app",
        ),
    ),
    providers=(
        Provider(
            id="web.prov.rest",
            title="rest (client)",
            summary="Call this repo's or a vendor's API.",
            interface="rest",
            binding="web.rest",
            status=NEW,
        ),
        Provider(
            id="web.prov.storage",
            title="storage",
            summary="Upload directly through presigned URLs (an idea for later).",
            interface="storage",
            status=Status.PLANNED,
        ),
        Provider(
            id="web.prov.payments",
            title="payments",
            summary="A provider's checkout in the browser (v4).",
            interface="payments",
            status=Status.PLANNED,
        ),
    ),
    not_provided={
        "rest": "static files can't serve an API.",
        "mcp": "static files can't serve MCP.",
        "cli": "no command.",
        "docs-site": "docs come from python's docs option.",
        "ios-app": "a separate client stack.",
        "android-app": "a separate client stack.",
    },
    not_consumed={
        "mcp": "browsers aren't MCP clients.",
        "db": "browser code can't reach Postgres; only server-side rendering could.",
        "datasets": "no files on a user's browser to query.",
        "queue": "enqueue through an API.",
        "schedule": "nothing runs outside the browser.",
        "email": "send through an API.",
    },
    gate="web",
    skill="template-web",
    example="web.hello",
    verbs=tuple(v.id for v in VERBS if v.owner == "web"),
)

PACKAGE_KINDS = (
    PackageKind(
        id="web.app",
        title="app",
        summary="A browser app: a static bundle served by nginx.",
        stack="web",
        artifacts=("web.image",),
        release="images to GHCR",
    ),
)

ARTIFACTS = (
    Artifact(
        id="web.image",
        title="web image",
        summary="nginx serving web/dist with SPA fallback (#85).",
        stack="web",
        build="web-build-image",
        publish="web-publish",
        destination="GHCR",
        workloads=("web.static",),
        status=NEW,
    ),
)

WORKLOADS = (
    Workload(
        id="web.static",
        title="web static",
        summary="nginx serving the bundle; proxies /api only with web_api: own.",
        stack="web",
        command="nginx",
        hosts=("web.web-app",),
        derived=True,
        health="/",
        smoke="web-smoke",
        dev_service="web",
        status=NEW,
    ),
)

DEV_SERVICES = (
    DevService(
        id="web",
        title="web",
        summary="Vite with hot reload.",
        stack="web",
        compose_file="web/services.yaml",
        image="the dev image",
    ),
)

MODULE_LAYERS = (
    ModuleLayer(
        id="web.domain",
        title="domain",
        summary="Types and pure logic.",
        stack="web",
        order=1,
        holds="domain types",
    ),
    ModuleLayer(
        id="web.ports",
        title="ports",
        summary="Interfaces the ui calls.",
        stack="web",
        order=2,
        holds="API ports",
    ),
    ModuleLayer(
        id="web.adapters",
        title="adapters",
        summary="The API client adapter and fakes.",
        stack="web",
        order=3,
        holds="adapters over the generated client",
    ),
    ModuleLayer(
        id="web.ui",
        title="ui",
        summary="React components and the module's page.",
        stack="web",
        order=4,
        holds="components",
    ),
)

MODULE_KINDS = (
    ModuleKind(
        id="web.mod-feature",
        title="feature",
        summary="A vertical slice: a page over the domain.",
        stack="web",
        layers=("web.domain", "web.ports", "web.adapters", "web.ui"),
        optional_layers=("web.ports", "web.adapters"),
        serves=("web-app",),
    ),
    ModuleKind(
        id="web.mod-integration",
        title="integration",
        summary="An adapter to an external system, shared by features.",
        stack="web",
        layers=("web.ports", "web.adapters"),
        status=NEW,
    ),
)

EXAMPLES = (
    Example(
        id="web.hello",
        title="hello",
        summary="A page that echoes through the API (or a fake without one).",
        stack="web",
        module="hello",
        kind="web.mod-feature",
        off="web-example-off",
    ),
)

GATES = (
    Gate(
        id="web",
        title="web gate",
        summary="The web stack's checks, one job per target.",
        layer="web",
        caller=".github/workflows/web.yml",
        workflow="workflows/.github/workflows/web.yml",
        ruleset=".github/rulesets/ci-web.json",
        runs=("web-lint", "web-types", "web-test", "web-build", "web-audit"),
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="web-image",
        number="new",
        title="Build and publish the web image",
        summary="Build, smoke and push the nginx image.",
        owner="web.image",
        verbs=("web-build-image", "web-smoke", "web-publish"),
        skill="template-web",
        verifies="the image answers / and a deep link; it's on GHCR",
        status=NEW,
    ),
)

SKILLS = (
    Skill(id="template-web", title="template-web", summary="Work on the web stack.", owner="web"),
)

MODULE_FLAGS = ()
LIFECYCLE_WORKFLOWS = ()
OUT_OF_BAND = ()
