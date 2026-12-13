"""The web stack: a browser app (React, TypeScript, Vite) served by nginx, in build order."""

from tools.model.abstract import Status, example, owned, seeded
from tools.model.code import Example, ModuleKind, ModuleLayer
from tools.model.data.core import skill
from tools.model.kinds import PackageKind
from tools.model.layers import Stack
from tools.model.operations import Gate, Lifecycle, Verb, VerbClass
from tools.model.ports import Capability, Provider
from tools.model.runtime import Artifact, DevService, Workload
from tools.model.selection import Choice, Parameter

PARAMETERS = (
    Parameter(
        id="web.serving",
        title="web_serving",
        summary="How the app is served: a static bundle behind nginx; server rendering later.",
        layer="web",
        key="web_serving",
        default="static",
        choices=(
            Choice(value="static", note="nginx serves the bundle (#85)"),
            Choice(
                value="ssr",
                status=Status.DEFERRED,
                note="server rendering inside web (Q3); replaces the web-next stack",
            ),
        ),
    ),
)

STACK = Stack(
    id="web",
    title="web",
    summary="A browser app in TypeScript with React and Vite, built from modules.",
    language="TypeScript",
    toolchain="pnpm, Vite, Vitest, ESLint, Prettier, tsc",
    directory="web/",
    not_offered={
        "rest": "static files can't serve an API.",
        "mcp": "static files can't serve MCP.",
        "package": "a browser app isn't imported by other code.",
        "cli": "no command.",
        "docs-site": "docs come from python's docs-site.",
        "ios-app": "a separate client stack.",
        "android-app": "a separate client stack.",
    },
    not_used={
        "db": "browser code can't reach Postgres.",
        "datasets": "no files on a user's browser to query.",
        "queue": "enqueue through an API.",
        "schedule": "nothing runs outside the browser.",
        "email": "send through an API.",
    },
    parts=(
        owned("web/PURPOSE.md"),
        seeded("web/README.md"),
        owned("web/layer.mk", "the stack's verbs (v3)"),
        owned("web/package.json"),
        owned("web/pnpm-lock.yaml", "the lockfile"),
        owned("web/pnpm-workspace.yaml", "pnpm settings and accepted advisories"),
        owned("web/.gitignore"),
        owned("web/.pre-commit-config.yaml"),
        owned("web/.prettierrc.json"),
        owned("web/.prettierignore"),
        owned("web/eslint.base.js"),
        seeded("web/eslint.config.js"),
        owned("web/tsconfig.base.json"),
        seeded("web/tsconfig.json"),
        owned("web/vite.base.ts"),
        seeded("web/vite.config.ts"),
        seeded("web/index.html"),
        seeded("web/src/main.tsx"),
        seeded("web/src/App.tsx", "finds the modules"),
        seeded("web/src/App.test.tsx"),
        owned("web/src/common/", "the module contract, HTTP helper, errors"),
        owned("web/src/test/setup.ts"),
        owned("docs/template/web.md"),
    ),
)

PACKAGE_KINDS = (
    PackageKind(
        id="web.app",
        title="app",
        summary="A browser app: a static bundle served by nginx.",
        stack="web",
        name="app",
        artifacts=("web.image",),
        release="images to GHCR",
        has_modules=True,
    ),
)

CAPABILITIES = (
    Capability(
        id="web.cap.web-app",
        title="web offers web-app",
        summary="A React app from the web modules' ui, served by nginx in prod.",
        stack="web",
        interface="web-app",
        binding="React + Vite; nginx in prod",
    ),
)

PROVIDERS = (
    Provider(
        id="web.prov.rest",
        title="web uses rest",
        summary="A typed client and zod schemas generated from a committed OpenAPI.",
        stack="web",
        interface="rest",
        backends=("rest-own", "rest-external"),
        since="v3",
    ),
    Provider(
        id="web.prov.storage",
        title="web uses storage",
        summary="Upload directly through presigned URLs (an idea for later).",
        stack="web",
        interface="storage",
        status=Status.PLANNED,
    ),
    Provider(
        id="web.prov.payments",
        title="web uses payments",
        summary="A vendor's checkout in the browser (v4).",
        stack="web",
        interface="payments",
        status=Status.PLANNED,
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
        parts=(owned("web/Dockerfile", "nginx (v3, #85)"), owned("web/nginx.conf")),
        since="v3",
    ),
)

WORKLOADS = (
    Workload(
        id="web.static",
        title="web static",
        summary="nginx serving the bundle; proxies /api only with web_rest_backend: own.",
        stack="web",
        name="static",
        command="nginx",
        hosts=("web.cap.web-app",),
        health="/",
        smoke="web-smoke",
        dev_service="web.vite",
        since="v3",
    ),
)

DEV_SERVICES = (
    DevService(
        id="web.vite",
        title="web",
        summary="Vite with hot reload.",
        layer="web",
        name="web",
        image="the dev image",
        parts=(owned("web/services.yaml", "the web dev service (Vite)"),),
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
        offers=("web-app",),
        parts=(owned("web/scaffold/feature/", "the module template"),),
    ),
    ModuleKind(
        id="web.mod-integration",
        title="integration",
        summary="An adapter to an external system, shared by features.",
        stack="web",
        layers=("web.ports", "web.adapters"),
        since="v3",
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
        parts=(example("web/src/modules/hello/", "domain, ports, adapters, ui, tests"),),
    ),
)


def _v(name: str, summary: str, owner: str = "web", since: str | None = None) -> Verb:
    return Verb(id=name, title=name, summary=summary, owner=owner, cls=VerbClass.LAYER, since=since)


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
    _v("web-build", "The production bundle into web/dist/.", "web.cap.web-app"),
    _v("web-test-live", "Only the live tests, against a real API.", since="v3"),
    _v("web-example-off", "Remove the hello example for good.", "web.hello"),
    _v("web-build-image", "Build the nginx image serving web/dist.", "web.image", "v3"),
    _v("web-smoke", "Run the image; check / and a deep link.", "web.image", "v3"),
    _v("web-publish", "Push the image to GHCR.", "web.image", "v3"),
    _v("web-contract", "Regenerate the API client and zod schemas.", "web.prov.rest", "v3"),
)

GATES = (
    Gate(
        id="web.gate",
        title="web gate",
        summary="The web stack's checks, one job per target.",
        layer="web",
        workflow="workflows/.github/workflows/web.yml",
        runs=("web-lint", "web-types", "web-test", "web-build", "web-audit"),
        parts=(
            owned(".github/workflows/web.yml", "the gate's caller"),
            owned(".github/rulesets/ci-web.json", "requires the gate check"),
        ),
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="web.publish-image",
        title="Build and publish the web image",
        summary="Build, smoke and push the nginx image.",
        owner="web.image",
        verbs=("web-build-image", "web-smoke", "web-publish"),
        skill="template-web",
        verifies="the image answers / and a deep link; it's on GHCR",
        since="v3",
    ),
)

SKILLS = (skill("template-web", "Work on the web stack.", "web"),)
