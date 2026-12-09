"""The core layer: what every repo has, its verbs, gate, lifecycles and skills."""

from tools.model.abstract import Status
from tools.model.layers import Core
from tools.model.operations import (
    Gate,
    Lifecycle,
    LifecycleWorkflow,
    OutOfBand,
    Skill,
    Verb,
    VerbClass,
)
from tools.model.runtime import DevService


def _v(
    name: str,
    summary: str,
    *,
    host: bool = False,
    status: Status = Status.SUPPORTED,
    v2: str | None = None,
) -> Verb:
    return Verb(
        id=name,
        title=name,
        summary=summary,
        owner="core",
        cls=VerbClass.SHARED,
        host=host,
        status=status,
        v2_name=v2,
    )


VERBS = (
    _v("setup", "Install every layer's dependencies and the git hooks (postCreate)."),
    _v("check", "The gate: everything CI checks, for the core and each layer."),
    _v("check-core", "The core's gate: its lint, then gitleaks over every commit."),
    _v("lint", "Every prek hook over every file, then each layer's lint."),
    _v("fix", "Format and autofix every layer."),
    _v("test", "Every layer's tests."),
    _v("audit", "Known vulnerabilities in every layer's locked dependencies."),
    _v("upgrade", "Upgrade every layer's dependencies inside the cooldown, then the gate."),
    _v("docs-index", "Rewrite REPO.md's index from every PURPOSE.md and MODULE.md."),
    _v("drift", "Fail if a newer template-core version exists."),
    _v("update", "Take a template-core version (VERSION=...), then the gate."),
    _v("regenerate", "Re-apply the template with the stored answers."),
    _v("template-why", "Whose is this path: owned, seeded, example or project."),
    _v("add-stack", "Add a stack and its seeds: STACK=python."),
    _v("remove-stack", "Remove a stack's directory and wiring: STACK=python."),
    _v("module", "Add a module of a kind to a stack: NAME=notes [KIND=] [STACK=]."),
    _v("module-remove", "Remove a module and its tests: NAME=notes."),
    _v("bootstrap", "A fresh copy to a GitHub repo with green CI.", host=True),
    _v("up", "Build and start this checkout's devcontainer.", host=True),
    _v("down", "Stop this checkout's containers (volumes kept).", host=True),
    _v("clean", "Remove everything this checkout made in Docker.", host=True),
    _v("urls", "Where the dev servers' ports are.", host=True),
    _v("repo-check", "Compare GitHub settings with .github/.", host=True),
    _v("repo-apply", "Apply .github/ rulesets, settings, environments, Pages.", host=True),
    _v("friction", "Report a template problem on template-core.", host=True),
    _v("help", "List targets."),
    _v("scorecard", "Check an entity against its base class: TYPE= NAME=.", status=Status.NEW),
    _v("conform", "Check the repo against its manifest.", status=Status.NEW),
    _v(
        "update-check",
        "In an update PR: derived files unchanged, settings converged.",
        status=Status.NEW,
    ),
)

CORE = Core(
    id="core",
    title="Core",
    summary="What every repo has: make, compose, CI, the devcontainer, docs and skills.",
    directory=".",
    declaration="layer.core.toml",
    make_file="Makefile",
    docs_page="docs/template/core.md",
    areas=("docs/", "tools/", "make/", "data/", "logs/"),
    config_dirs=(".github/", ".devcontainer/", ".claude/"),
    gate="core",
    verbs=tuple(v.id for v in VERBS),
)

GATES = (
    Gate(
        id="core",
        title="Core gate",
        summary="The core's checks: lint and secrets over every commit.",
        layer="core",
        caller=".github/workflows/core.yml",
        workflow="workflows/.github/workflows/core.yml",
        ruleset=".github/rulesets/main.json",
        runs=("check-core",),
    ),
)

DEV_SERVICES = (
    DevService(
        id="dev",
        title="dev",
        summary="The devcontainer every make target runs in.",
        stack="core",
        compose_file="compose.yaml",
        image=".devcontainer/Dockerfile",
        volumes=("uv-cache (shared)", "pnpm-store (shared)"),
    ),
)

OUT_OF_BAND = (
    OutOfBand(
        id="renovate-app",
        title="Install the Renovate app",
        summary="Renovate needs the GitHub app on the repo to open update PRs.",
        where="https://github.com/apps/renovate",
        values=("the repo",),
    ),
    OutOfBand(
        id="settings-credential",
        title="Settings credential for CI",
        summary="Lets CI apply rulesets and settings on merge (F5); a GitHub App or scoped token.",
        where="GitHub: Settings > Developer settings",
        values=("Administration: read and write", "the fleet's repos"),
        status=Status.NEW,
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="create-repo",
        number="L1",
        title="Create a repo",
        summary="Copy the template and take it to a GitHub repo with green CI.",
        owner="core",
        verbs=("bootstrap",),
        out_of_band=("renovate-app",),
        verifies="one commit, pushed, settings applied, first CI run green",
    ),
    Lifecycle(
        id="add-stack",
        number="L3",
        title="Add a stack",
        summary="Add a stack to an existing repo.",
        owner="core",
        verbs=("add-stack", "repo-apply"),
        skill="template-stack",
        verifies="the stack's gate runs and passes",
    ),
    Lifecycle(
        id="remove-stack",
        number="L9b",
        title="Remove a stack",
        summary="Remove a stack and its wiring.",
        owner="core",
        verbs=("remove-stack", "repo-apply"),
        skill="template-stack",
        verifies="no trace of the stack; the gate passes",
    ),
    Lifecycle(
        id="take-release",
        number="L4",
        title="Take a template release",
        summary="Move to a newer template-core version; CI proves nothing is left to do.",
        owner="core",
        verbs=("drift", "update", "update-check", "repo-apply"),
        skill="template-update",
        verifies="update-check and the gate pass; settings converged",
    ),
    Lifecycle(
        id="add-module",
        number="L2",
        title="Add a module",
        summary="Add a module, with a half in each stack that has its kind.",
        owner="core",
        verbs=("module",),
        skill="template-module",
        verifies="the module is registered and passes lint and tests",
    ),
    Lifecycle(
        id="remove-module",
        number="L9a",
        title="Remove a module",
        summary="Remove a module and every half.",
        owner="core",
        verbs=("module-remove",),
        skill="template-module",
        verifies="no trace of the module; the gate passes",
    ),
    Lifecycle(
        id="clean-checkout",
        number="L9d",
        title="Clean up a checkout",
        summary="Remove what this checkout made in Docker.",
        owner="core",
        verbs=("clean",),
        skill="template-clean",
        verifies="no containers, volumes or images for the checkout",
    ),
    Lifecycle(
        id="keep-docs-valid",
        number="L12",
        title="Keep the docs valid",
        summary="REPO.md, PURPOSE.md and MODULE.md valid, the index fresh.",
        owner="core",
        verbs=("docs-index",),
        skill="template-docs",
        verifies="lint passes the docs check",
    ),
    Lifecycle(
        id="report-friction",
        number="L14",
        title="Report template friction",
        summary="Report a problem that comes from the template.",
        owner="core",
        verbs=("template-why", "friction"),
        skill="template-friction",
        verifies="an issue on template-core, deduplicated",
    ),
    Lifecycle(
        id="upgrade-deps",
        number="new",
        title="Upgrade dependencies",
        summary="Upgrade every layer's dependencies inside the cooldown.",
        owner="core",
        verbs=("upgrade",),
        verifies="lockfiles move; the gate passes",
        status=Status.NEW,
    ),
    Lifecycle(
        id="develop-locally",
        number="new",
        title="Develop locally",
        summary="Start the devcontainer and dev servers, find their URLs.",
        owner="core",
        verbs=("up", "urls", "down"),
        verifies="the dev servers answer at their URLs",
        status=Status.NEW,
    ),
    Lifecycle(
        id="change-answer",
        number="new",
        title="Change an answer",
        summary="Change a selection after creation (a capability, provider or kind).",
        owner="core",
        verbs=("update",),
        skill="template-update",
        verifies="the re-render passes update-check and the gate",
        status=Status.NEW,
    ),
)

LIFECYCLE_WORKFLOWS = (
    LifecycleWorkflow(
        id="drift",
        title="drift.yml",
        summary="Opens an issue when a newer template is out.",
        file=".github/workflows/drift.yml",
        lifecycle="take-release",
    ),
)

SKILLS = (
    Skill(
        id="template-stack",
        title="template-stack",
        summary="Add or remove a stack.",
        owner="core",
    ),
    Skill(
        id="template-update",
        title="template-update",
        summary="Take a template release or change an answer.",
        owner="core",
    ),
    Skill(
        id="template-module",
        title="template-module",
        summary="Add or remove modules, and their dependencies (module-deps).",
        owner="core",
    ),
    Skill(id="template-clean", title="template-clean", summary="Clean up Docker.", owner="core"),
    Skill(id="template-docs", title="template-docs", summary="Keep the docs valid.", owner="core"),
    Skill(
        id="template-friction",
        title="template-friction",
        summary="Report template problems.",
        owner="core",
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
