"""The core layer: what every repo has, its parameters, verbs, gate, lifecycles and skills."""

from tools.model.abstract import owned, seeded
from tools.model.layers import Core
from tools.model.operations import Gate, Lifecycle, OutOfBand, Skill, Verb, VerbClass
from tools.model.runtime import DevService
from tools.model.selection import Constant, Parameter


def _v(  # ruff: ignore[too-many-arguments] a verb row reads best as one call
    name: str,
    summary: str,
    *,
    host: bool = False,
    since: str | None = None,
    v2: str | None = None,
    when: tuple[str, ...] = (),
) -> Verb:
    return Verb(
        id=name,
        title=name,
        summary=summary,
        owner="core",
        cls=VerbClass.SHARED,
        host=host,
        since=since,
        v2_name=v2,
        when=when,
    )


MODULAR = ("python.app", "web.app")
"""The kinds built from modules: the module verbs, lifecycles and skill come only with one."""


def skill(sid: str, summary: str, owner: str, when: tuple[str, ...] = (), **kw: object) -> Skill:
    """A skill and its one part, `.claude/skills/<id>/SKILL.md`.

    Returns:
        The skill.
    """
    part = owned(f".claude/skills/{sid}/SKILL.md")
    return Skill.model_validate(
        {
            "id": sid,
            "title": sid,
            "summary": summary,
            "owner": owner,
            "when": when,
            "parts": (part,),
            **kw,
        }
    )


def constant(
    layer: str, key: str, value: object, summary: str, renovate: str | None = None
) -> Constant:
    """A fleet constant, its id scoped by its layer.

    Returns:
        The constant.
    """
    return Constant.model_validate(
        {
            "id": f"{layer}.{key.replace('_', '-')}",
            "title": key,
            "summary": summary,
            "layer": layer,
            "key": key,
            "value": value,
            "renovate": renovate,
        }
    )


CONSTANTS = (
    constant("core", "github_owner", "Richard-Lynch", "The fleet's GitHub owner."),
    constant(
        "core", "workflows_repo", "workflows-python", "The reusable workflows, called by exact tag."
    ),
    constant(
        "core",
        "workflows_ref",
        "v3.2.1",
        "The workflows tag every gate calls.",
        "datasource=github-tags depName=Richard-Lynch/workflows-python",
    ),
    constant(
        "core",
        "ansible_devkit_ref",
        "v0.8.0",
        "The ansible-devkit tag whose runner guardrail checks every repo runs (D148).",
        "datasource=github-tags depName=Richard-Lynch/ansible-devkit",
    ),
    constant("core", "renovate_repo", "config-renovate", "The shared Renovate presets."),
    constant(
        "core", "org_owner", "code-is-magic", "The organisation with its own shared repos (D193)."
    ),
    constant(
        "core",
        "org_workflows_ref",
        "v4.0.1",
        "The workflows tag a repo in the organisation calls.",
        "datasource=github-tags depName=code-is-magic/workflows-python",
    ),
    constant(
        "core",
        "shared_owner",
        "{{ org_owner if repo_owner | lower == org_owner | lower else github_owner }}",
        "Whose shared workflows and Renovate presets this repo uses: derived from repo_owner.",
    ),
    constant(
        "core",
        "shared_workflows_ref",
        "{{ org_workflows_ref if shared_owner == org_owner else workflows_ref }}",
        "The workflows tag this repo calls: its shared owner's.",
    ),
    constant("core", "cooldown_days", 7, "uv exclude-newer and Renovate minimumReleaseAge (D2)."),
)

PARAMETERS = (
    Parameter(
        id="core.project-name",
        title="project_name",
        summary="The repo's name.",
        layer="core",
        key="project_name",
        pattern=r"[a-z][a-z0-9-]+",
    ),
    Parameter(
        id="core.description",
        title="description",
        summary="One line on what the repo is for.",
        layer="core",
        key="description",
        default="{{ project_name }}",
    ),
)

VERBS = (
    _v("setup", "Install every layer's dependencies and the git hooks (postCreate)."),
    _v("check", "The gate: everything CI checks, for the core and each layer."),
    _v("check-core", "The core's gate: its lint, then gitleaks over every commit."),
    _v("lint", "Every prek hook over every file git doesn't ignore, then each layer's lint."),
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
    _v("module", "Add a module to a stack: NAME=notes [KIND=] [STACK=].", when=MODULAR),
    _v("module-remove", "Remove a module and its tests: NAME=notes.", when=MODULAR),
    _v("bootstrap", "A fresh copy to a GitHub repo with green CI.", host=True),
    _v("up", "Build and start this checkout's devcontainer.", host=True),
    _v("down", "Stop this checkout's containers (volumes kept).", host=True),
    _v("clean", "Remove everything this checkout made in Docker.", host=True),
    _v("urls", "Where the dev servers' ports are.", host=True),
    _v("repo-check", "Compare GitHub settings with .github/.", host=True),
    _v("repo-apply", "Apply .github/ rulesets, settings, environments, Pages.", host=True),
    _v("friction", "Report a template problem on template-core.", host=True),
    _v("help", "List targets."),
    _v("scorecard", "Check an entity against its base class: TYPE= NAME=.", since="v3"),
    _v("conform", "Check the repo against its manifest.", since="v3"),
    _v("update-check", "In an update PR: derived files unchanged, settings converged.", since="v3"),
)

CORE = Core(
    id="core",
    title="Core",
    summary="What every repo has: make, compose, CI, the devcontainer, docs and skills.",
    directory=".",
    areas=("docs/", "tools/", "make/", "data/", "logs/"),
    config_dirs=(".github/", ".devcontainer/", ".claude/"),
    parts=(
        owned("Makefile", "the composites and the make bridge's entry"),
        owned("make/layer.mk", "the core's verbs, fed to the composites like any layer's"),
        owned("make/bridge.mk", "runs targets in the devcontainer from the host"),
        owned("make/prek_lint.py", "the prek hooks over every file git doesn't ignore"),
        owned("make/PURPOSE.md"),
        seeded("project.mk", "the project's own targets"),
        owned("compose.yaml", "includes each layer's services.yaml"),
        owned("tools/dev.py", "the host side: bootstrap, devcontainer, host dk"),
        owned("tools/PURPOSE.md"),
        owned(".devcontainer/Dockerfile", "the dev image, with dk pinned"),
        owned(".devcontainer/devcontainer.json"),
        owned(".devcontainer/devcontainer-lock.json"),
        owned(".githooks/pre-commit"),
        owned(".githooks/pre-push"),
        owned(".github/CODEOWNERS"),
        owned(".github/repo-settings.json", "settings, environments, Pages"),
        owned(".github/rulesets/tags.json"),
        owned(
            ".github/workflows/runner-guards.yml",
            "the fleet's self-hosted runner guardrails (ansible-devkit FORKGUARD, LABTRIGGER)",
        ),
        owned(".claude/settings.json"),
        owned(".copier-answers.yml", "the answers"),
        owned(".template/model.json", "the manifest (v3)"),
        owned(".editorconfig"),
        owned(".gitattributes"),
        owned(".gitignore"),
        owned(".hadolint.yaml"),
        owned(".pre-commit-config.yaml", "the core's prek hooks"),
        owned("renovate.json5"),
        owned("gitleaks.base.toml", "gitleaks' rules, bar a citation id"),
        owned("typos.base.toml"),
        seeded("_typos.toml"),
        owned("zizmor.yml"),
        seeded("README.md"),
        seeded("AGENTS.md"),
        seeded("CLAUDE.md"),
        seeded("REPO.md", "the repo map and its generated index"),
        owned("docs/PURPOSE.md"),
        owned("docs/template/core.md", "the core's docs page"),
        owned("docs/template/README.md", "the generated index of the layers present (D150)"),
        owned("docs/template/lifecycles.md"),
        owned("data/PURPOSE.md", "the data/ area: local files, ignored by git"),
        owned("logs/PURPOSE.md"),
    ),
)

GATES = (
    Gate(
        id="core.gate",
        title="Core gate",
        summary="The core's checks, and the repo's one required check over every gate (Q17).",
        layer="core",
        ref="core.workflows-ref",
        workflow=".github/workflows/core.yml",
        runs=("check-core",),
        check="gate",
        parts=(
            owned(
                ".github/workflows/ci.yml",
                "the repo's one CI workflow: a job per selected gate, and `gate`, which needs them",
            ),
            owned(".github/rulesets/main.json", "requires `gate`, and nothing else"),
        ),
    ),
)

DEV_SERVICES = (
    DevService(
        id="core.dev",
        title="dev",
        summary="The devcontainer every make target runs in.",
        layer="core",
        name="dev",
        image=".devcontainer/Dockerfile",
        volumes=("uv-cache (shared)", "pnpm-store (shared)"),
    ),
    DevService(
        id="core.minio",
        title="minio",
        summary="MinIO: the S3 contract's stand-in, for any stack that uses storage on a vendor.",
        layer="core",
        name="minio",
        image="minio/minio",
        volumes=("minio-data (checkout)",),
        on_demand=True,
        since="v3",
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
        since="v3",
    ),
)

LIFECYCLES = (
    Lifecycle(
        id="core.create-repo",
        number="L1",
        title="Create a repo",
        summary="Copy the template and take it to a GitHub repo with green CI.",
        owner="core",
        verbs=("bootstrap",),
        out_of_band=("renovate-app",),
        verifies=(
            "one commit, pushed, settings applied, every CI run on the first commit green"
            " (a library's first release only warned until PyPI is set up)"
        ),
    ),
    Lifecycle(
        id="core.add-stack",
        number="L3",
        title="Add a stack",
        summary="Add a stack to an existing repo.",
        owner="core",
        verbs=("add-stack", "repo-apply"),
        skill="template-stack",
        verifies="the stack's gate runs and passes",
    ),
    Lifecycle(
        id="core.remove-stack",
        number="L9b",
        title="Remove a stack",
        summary="Remove a stack and its wiring.",
        owner="core",
        verbs=("remove-stack", "repo-apply"),
        skill="template-stack",
        verifies="no trace of the stack; the gate passes",
    ),
    Lifecycle(
        id="core.take-release",
        number="L4",
        title="Take a template release",
        summary="Move to a newer template-core version; CI proves nothing is left to do.",
        owner="core",
        verbs=("drift", "update", "update-check", "repo-apply"),
        skill="template-update",
        verifies="update-check and the gate pass; settings converged",
        parts=(
            owned(
                ".github/workflows/template-drift.yml",
                "opens an issue when a newer template is out",
            ),
        ),
    ),
    Lifecycle(
        id="core.add-module",
        when=MODULAR,
        number="L2",
        title="Add a module",
        summary="Add a module, with a half in each stack that has its kind.",
        owner="core",
        verbs=("module",),
        skill="template-module",
        verifies="the module is registered and passes lint and tests",
    ),
    Lifecycle(
        id="core.remove-module",
        when=MODULAR,
        number="L9a",
        title="Remove a module",
        summary="Remove a module and every half.",
        owner="core",
        verbs=("module-remove",),
        skill="template-module",
        verifies="no trace of the module; the gate passes",
    ),
    Lifecycle(
        id="core.clean-checkout",
        number="L9d",
        title="Clean up a checkout",
        summary="Remove what this checkout made in Docker.",
        owner="core",
        verbs=("clean",),
        skill="template-clean",
        verifies="no containers, volumes or images for the checkout",
    ),
    Lifecycle(
        id="core.keep-docs-valid",
        number="L12",
        title="Keep the docs valid",
        summary="REPO.md, PURPOSE.md and MODULE.md valid, the index fresh.",
        owner="core",
        verbs=("docs-index",),
        skill="template-docs",
        verifies="lint passes the docs check",
    ),
    Lifecycle(
        id="core.report-friction",
        number="L14",
        title="Report template friction",
        summary="Report a problem that comes from the template.",
        owner="core",
        verbs=("template-why", "friction"),
        skill="template-friction",
        verifies="an issue on template-core, deduplicated",
    ),
    Lifecycle(
        id="core.upgrade-deps",
        title="Upgrade dependencies",
        summary="Upgrade every layer's dependencies inside the cooldown.",
        owner="core",
        verbs=("upgrade",),
        verifies="lockfiles move; the gate passes",
        since="v3",
    ),
    Lifecycle(
        id="core.develop-locally",
        title="Develop locally",
        summary="Start the devcontainer and dev servers, find their URLs.",
        owner="core",
        verbs=("up", "urls", "down"),
        verifies="the dev servers answer at their URLs",
        since="v3",
    ),
    Lifecycle(
        id="core.change-answer",
        title="Change an answer",
        summary="Change a selection after creation (a kind, an offer, a use, a backend).",
        owner="core",
        verbs=("update",),
        skill="template-update",
        verifies="the re-render passes update-check and the gate",
        since="v3",
    ),
)

SKILLS = (
    skill("template-stack", "Add or remove a stack.", "core"),
    skill("template-update", "Take a template release or change an answer.", "core"),
    skill(
        "template-module",
        "Add or remove modules, and their dependencies (module-deps); was also template-deps.",
        "core",
        when=MODULAR,
    ),
    skill("template-clean", "Clean up Docker.", "core"),
    skill("template-docs", "Keep the docs valid.", "core"),
    skill("template-friction", "Report template problems.", "core"),
)
