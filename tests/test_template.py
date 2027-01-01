"""Fast checks on rendered projects, one per tier combination: no docker, no network.

The combinations of tests/kit/tiers.py are rendered (tests/conftest.py) and checked here: every
one in `make test-full` and CI, only the one with everything on in `make test`. The single,
all-but-one and all tiers also run the project's own `make lint` (pairwise rows skip it).
"""

import ast
import itertools
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import types
from collections.abc import Callable
from pathlib import Path

import json5
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.conftest import DEFAULT_ANSWERS, Project, params
from tests.kit.answers import answers, assert_answers, assert_no_conflicts, assert_one_answers_file
from tests.kit.combinations import LINTED
from tests.kit.docker import host_env
from tests.kit.docs import assert_docs_check, assert_links_resolve
from tests.kit.files import assert_text, ca_check_script, load
from tests.kit.gate import assert_lint_clean, assert_targets, devcontainer_env, make
from tests.kit.render import TEMPLATE, commit, git, render
from tests.kit.tiers import layers, questions

ALL = params()
FULL_LINT = params(full_lint=True)
APP_DEPS = {"fastapi", "httpx2", "logfire", "pydantic", "pydantic-settings"}
APP_DEPS |= {"structlog", "uvicorn"}
INTERFACE_DEPS = {
    "rest": set(),
    "mcp": {"fastmcp", "starlette"},
    "cli": {"typer"},
    "worker": {"procrastinate"},
}
FEATURE_DEPS = {"data": {"duckdb", "polars", "pyarrow"}}
DB_DEPS = {"alembic", "psycopg", "sqlalchemy"}
# Stacks that are services only: no code of their own to check, so no CI caller or ruleset. The
# stacks using them test against them (db: the python app's integration tests, in its job).
SERVICE_STACKS = {"db"}


def const(name: str) -> object:
    return DEFAULT_ANSWERS[name]


def read_json5(path: Path) -> dict[str, object]:
    loaded = json5.loads(path.read_text())
    assert isinstance(loaded, dict)
    return loaded


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_renders_cleanly(project: Project) -> None:
    """No Jinja survives, every structured file parses, one answers file, no conflict."""
    for path in project.path.rglob("*"):
        parts = path.relative_to(project.path).parts
        if ".git" in parts or "node_modules" in parts:
            continue  # not rendered: the lint test installs web/'s dependencies in the same render
        if "scaffold" in path.parts:
            continue  # the module template is Jinja in its own dialect, on purpose
        assert "{%" not in path.name, path
        assert "{{" not in path.name, path
        if not path.is_file():
            continue
        text = path.read_text()
        assert "{%" not in text, path
        if path.suffix != ".yml":  # GitHub expressions are ${{ }}: they must survive
            assert "{{" not in text, path
        if path.suffix in {".toml", ".json", ".json5", ".yml", ".yaml"}:
            load(path)
    assert_one_answers_file(project.path)
    assert_no_conflicts(project.path)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_expected_files(project: Project) -> None:
    pkg = f"python/src/{project.package}"
    app, library, interfaces = project.app, project.library, project.interfaces
    expected = {
        # core, always
        "Makefile": True,
        "make/bridge.mk": True,
        "make/core.mk": True,  # the core's verbs
        "make/prek_lint.py": True,  # the hooks take new files too (D171)
        "project.mk": True,
        "compose.yaml": True,
        ".devcontainer/Dockerfile": True,
        ".devcontainer/devcontainer.json": True,
        "tools/dev.py": True,
        "tools/editor.py": True,
        "tools/protect_venv.py": True,
        ".vscode/settings.json": True,
        "tools/stack.py": False,  # `dk stack` (#25)
        "tools/repo.py": False,  # behaviour is devkit-core's `dk` (AC6)
        "tools/make_help.py": False,
        "REPO.md": True,
        "docs/PURPOSE.md": True,
        "docs/template/README.md": True,  # the layer docs index (D150)
        "docs/template/core.md": True,
        "docs/template/lifecycles.md": True,
        "docs/template/web.md": project.web,
        "logs/PURPOSE.md": True,
        "data/PURPOSE.md": True,
        ".github/CODEOWNERS": True,
        ".github/rulesets/main.json": True,
        ".github/rulesets/ci-python.json": project.python,
        ".github/workflows/core.yml": True,
        ".github/workflows/ci.yml": False,  # one caller per stack (#35)
        ".github/workflows/python.yml": project.python,
        "typos.base.toml": True,
        "_typos.toml": True,
        # python
        "python": project.python,
        "python/stack.mk": project.python,
        "web/stack.mk": project.web,
        "python/PURPOSE.md": project.python,
        "docs/template/python.md": project.python,
        "python/ruff.base.toml": project.python,
        "python/ruff.toml": project.python,
        "python/pyrefly.toml": project.python,
        "python/pytest.toml": project.python,
        "python/.coveragerc.toml": project.python,
        "python/.importlinter": app,
        "python/importlinter.base.ini": app,
        "python/Dockerfile": app,
        "python/zensical.toml": project.docs,
        ".github/workflows/docs.yml": project.docs,
        ".github/workflows/release.yml": library,
        ".github/workflows/image.yml": bool(project.platforms),  # `publish_image`, apps only
        "python/CHANGELOG.md": library,
        "python/changelog.d/README.md": library,  # the fragments' seed (D143)
        ".claude/skills/template-release/SKILL.md": library,  # L16
        "CHANGELOG.md": False,
        "python/tools": False,
        "python/scaffold/feature/copier.yml": app,
        "python/scaffold/app.yml": False,  # dk passes the interfaces (v0.1.1)
        f"{pkg}/main.py": app,
        f"{pkg}/module.py": app,
        f"{pkg}/registry.py": app,
        f"{pkg}/observability.py": app,
        f"{pkg}/modules/common/MODULE.md": app,
        f"{pkg}/modules/common/adapters/http.py": False,  # the owned outbound/http.py (D116)
        f"{pkg}/outbound/errors.py": app,
        f"{pkg}/outbound/http.py": app,
        "python/tests/outbound.py": app,
        "python/tests/test_outbound.py": app,
        "python/tests/test_telemetry.py": app,
        "python/conftest.py": app,  # no telemetry from a test run (D179); the db fixtures
        "python/scaffold/integration/copier.yml": app,
        "python/scaffold/cli/copier.yml": app,  # refused without the cli interface (D131)
        f"{pkg}/modules/hello/MODULE.md": project.example,
        f"{pkg}/modules/hello/application/service.py": project.example,  # Q28
        f"{pkg}/modules/hello/domain/service.py": False,
        f"{pkg}/modules/hello/adapters/rest.py": project.example and "rest" in interfaces,
        f"{pkg}/modules/hello/adapters/mcp.py": project.example and "mcp" in interfaces,
        "python/tests/modules/hello/test_rest.py": project.example and "rest" in interfaces,
        "python/tests/modules/hello/test_mcp.py": project.example and "mcp" in interfaces,
        f"{pkg}/modules/hello/adapters/cli.py": project.example and "cli" in interfaces,
        "python/tests/modules/hello/test_cli.py": project.example and "cli" in interfaces,
        ".mcp.json": "mcp" in interfaces,
        f"{pkg}/cli.py": "cli" in interfaces,
        "python/tests/test_cli.py": "cli" in interfaces,
        f"{pkg}/data.py": "data" in project.features,
        "python/tests/test_data.py": "data" in project.features,
        "python/tests/test_version.py": library,
        "python/tests/live.py": project.python,  # owned: the live-test helper
        "python/tests/test_live.py": project.python,
        # db, and its python integration (apps)
        "db/services.yaml": project.db,
        "db/PURPOSE.md": project.db,
        "db/.env.example": project.db,
        "docs/template/db.md": project.db,
        "python/tests/test_migrations.py": project.app_db,
        f"{pkg}/migrations/env.py": project.app_db,
        f"{pkg}/migrations/script.py.mako": project.app_db,
        f"{pkg}/migrations/versions/__init__.py": project.app_db,
        f"{pkg}/migrations/versions/hello_0001_echoes.py": project.app_db and project.example,
        f"{pkg}/modules/common/adapters/db.py": project.app_db,
        "python/tests/modules/common/test_db.py": project.app_db,
        f"{pkg}/modules/hello/adapters/db.py": project.app_db and project.example,
        "python/tests/modules/hello/test_db.py": project.app_db and project.example,
        # the worker interface (needs db)
        f"{pkg}/worker.py": "worker" in interfaces,
        "python/tests/test_worker.py": "worker" in interfaces,
        f"{pkg}/modules/hello/adapters/tasks.py": project.example and "worker" in interfaces,
        "python/tests/modules/hello/test_tasks.py": project.example and "worker" in interfaces,
    }
    wrong = {p: want for p, want in expected.items() if (project.path / p).exists() is not want}
    assert not wrong, f"exists != expected for {wrong}"


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_pyproject(project: Project) -> None:
    if not project.python:
        pytest.skip("no python stack")
    cfg = tomllib.loads((project.path / "python" / "pyproject.toml").read_text())
    pythons = const("library_pythons")
    assert isinstance(pythons, list)
    assert cfg["tool"]["uv"]["build-backend"]["module-name"] == project.package
    deps = {re.split(r"[<>=@ \[]", dep)[0] for dep in cfg["project"]["dependencies"]}
    expected = (APP_DEPS if project.app else set()).union(
        *(INTERFACE_DEPS[i] for i in project.interfaces),
        *(FEATURE_DEPS[f] for f in project.features),
        DB_DEPS if project.app_db else set(),
    )
    assert deps == expected
    assert cfg["project"]["dependencies"] == sorted(cfg["project"]["dependencies"])
    scripts = cfg["project"].get("scripts", {})
    want_scripts = {}
    if "cli" in project.interfaces:
        want_scripts["demo-proj"] = f"{project.package}.cli:app"
    if "worker" in project.interfaces:
        want_scripts["demo-proj-worker"] = f"{project.package}.worker:main"
    assert scripts == want_scripts
    if "worker" in project.interfaces:  # the queue's tables are procrastinate's own branch
        locations = cfg["tool"]["alembic"]["version_locations"]
        assert "procrastinate.contrib.alembic:versions" in locations
        assert "watchfiles" in str(cfg["dependency-groups"]["dev"])
    version = (project.path / "python" / ".python-version").read_text().strip()
    if project.app:
        assert cfg["project"]["requires-python"] == "==3.14.*"
        assert version == "3.14"
    else:
        assert cfg["project"]["requires-python"] == f">={pythons[0]}"
        assert version == const("library_dev_python")
    assert ("docs" in cfg["dependency-groups"]) is project.docs
    tools = {"uv", "inline-snapshot", "deptry"} | ({"alembic"} if project.app_db else set())
    assert set(cfg["tool"]) == tools, "tool config has its files (Alembic has none: S2)"
    if project.app_db:
        alembic = cfg["tool"]["alembic"]
        assert alembic["script_location"] == f"%(here)s/src/{project.package}/migrations"
        ignored = cfg["tool"]["deptry"]["per_rule_ignores"]["DEP002"]
        assert "psycopg" in ignored


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_fleet_constants(project: Project) -> None:
    """D2: one cooldown value in both places. D22: constants (and reseed) are never stored."""
    renovate = read_json5(project.path / "renovate.json5")
    assert renovate["minimumReleaseAge"] == f"{const('cooldown_days')} days"
    if project.python:
        pyproject = tomllib.loads((project.path / "python" / "pyproject.toml").read_text())
        assert pyproject["tool"]["uv"]["exclude-newer"] == renovate["minimumReleaseAge"]
    hidden = {name for name, spec in questions().items() if spec.get("when") is False}
    assert {"reseed", "workflows_ref", "cooldown_days"} <= hidden
    assert not hidden & set(answers(project.path))


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_projects_own_renovate_rules_have_a_place(project: Project) -> None:
    """D196: `renovate.json` is the project's (Renovate reads it first), so the template renders its
    own config as `renovate.json5` only, and the documented file extends that one."""
    configs = [path.name for path in project.path.rglob("*renovate*") if ".git" not in path.parts]
    assert configs == ["renovate.json5"]
    doc = project.path / "docs" / "template" / "core.md"
    if not doc.exists():
        return
    section = doc.read_text().partition("## Renovate rules of your own")[2]
    example = json.loads(section.partition("```json\n")[2].partition("```")[0])
    assert example["extends"] == ["github><owner>/<repo>:renovate.json5"]
    assert example["packageRules"]
    assert "ignorePaths" not in example  # it would replace the template's list


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_renovate_presets_name_their_json5_file(project: Project) -> None:
    """Renovate reads `github>o/r` as default.json and `:x` as x.json: the presets are .json5."""
    for path in (project.path / "renovate.json5", TEMPLATE / "renovate.json5"):
        extends = read_json5(path)["extends"]
        assert isinstance(extends, list)
        for preset in extends:
            assert re.fullmatch(r"github>[\w.-]+/[\w.-]+:[\w-]+\.json5", preset), (path, preset)


STACK_TARGETS = {
    "ansible": {
        "ansible-prefetch", "ansible-refresh",
        "ansible-setup", "ansible-check", "ansible-lint", "ansible-sanity", "ansible-test",
        "ansible-build", "ansible-upgrade", "ansible-add", "ansible-gates", "ansible-disclose",
        "ansible-molecule",
        "ansible-release-status", "ansible-release-notes", "ansible-release-build",
    },
    "ansible-project": {
        "ansible-project-setup", "ansible-project-check", "ansible-project-static",
        "ansible-project-lint", "ansible-project-build", "ansible-project-test",
        "ansible-project-upgrade", "ansible-project-add",
    },
    "deploy": {
        "play", "deploy", "deploy-setup", "deploy-check", "deploy-units", "deploy-lint",
        "deploy-test", "deploy-plan", "deploy-upgrade", "deploy-add", "deploy-verify",
    },
}  # fmt: skip


def expected_targets(project: Project) -> set[str]:
    want = {"bootstrap", "up", "down", "clean", "urls", "repo-check", "repo-apply", "help", "setup"}
    want |= {"check", "run", "bootstrap-local", "bootstrap-public", "friction-dry-run"}
    want |= {"lint", "fix", "test", "audit", "upgrade", "drift", "update", "docs-index"}
    want |= {"add-stack", "remove-stack", "check-core", "template-why", "friction", "regenerate"}
    want |= {"editor", "editor-check"}
    stacks = answers(project.path)["stacks"]
    assert isinstance(stacks, list)
    want = want.union(*(STACK_TARGETS.get(str(stack), set()) for stack in stacks))
    if project.python:
        want |= {"python-check", "python-setup", "python-lint", "python-types", "python-test"}
        want |= {"python-fix"}
        want |= {"python-audit", "python-upgrade", "python-add", "test-on", "test-live"}
    if project.app:
        want |= {"serve", "smoke", "module", "deps", "deps-sync", "example-off"}
        want |= {"module-remove", "module-remove-keep-code"}
    if project.app_db:
        want |= {"db-migrate", "db-revision", "db-downgrade", "db-reset"}
    if "worker" in project.interfaces:
        want.add("worker-ping")
    if project.platforms:
        want.add("python-image")
    if project.library:
        want |= {
            "build",
            "api-check",
            "fragment",
            "python-fragments",
            "release-pr",
            "release-pr-dry-run",
        }
    if project.docs:
        want |= {"python-docs", "python-docs-build", "docs-deploy"}
    if project.web:
        want |= {"web-setup", "web-check", "web-lint", "web-types", "web-test", "web-build"}
        want |= {"web-fix"}
        want |= {"web-audit", "web-upgrade", "web-add", "web-example-off"}
        if not project.app:  # a python app's `make module` renders web's half too
            want |= {"module", "module-remove"}
    return want


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_make_is_the_one_entrypoint(project: Project) -> None:
    """`make help` lists the targets; the gate runs every stack's checks (D63)."""
    assert_targets(project.path, expected_targets(project))
    dry_run = make(project.path, "--dry-run", "check")
    assert "python3 make/prek_lint.py" in dry_run
    assert "dk docs check" in dry_run
    assert "gitleaks git" in dry_run  # the whole history, not only what is being committed
    assert ("prek_lint.py --skip python/" in dry_run) is project.python
    assert ("prek_lint.py python/" in dry_run) is project.python
    for command, wanted in (
        ("pyrefly check", project.python),
        ("cd.py lint", project.deploy),
        ("run pytest", project.python),  # not "pytest": the ansible stack's commands name the path
        ("deptry src", project.python),
        ("zensical build", project.docs),
        ("dk python api-check", project.library),
        ("prek_lint.py web/", project.web),
        ("exec tsc", project.web),
        ("exec vitest run", project.web),
        ("exec vite build", project.web),
    ):
        assert (command in dry_run) is wanted, command
    if project.app:  # make passes the flags; the kind's validators say what each needs (D120)
        with_db = make(project.path, "--dry-run", "module", "NAME=x", "DB=1", "KIND=integration")
        assert "--kind integration" in with_db
        assert " --db" in with_db
        plain = make(project.path, "--dry-run", "module", "NAME=x")
        assert "--kind feature" in plain
        assert " --db" not in plain
        # WORKER=1 is passed on; the kind refuses it without DB=1 or the worker interface
        jobs = make(project.path, "--dry-run", "module", "NAME=x", "DB=1", "WORKER=1")
        assert " --worker" in jobs
    # `make setup` (postCreate) migrates this checkout's database; the gate migrates its own.
    assert ("alembic upgrade heads" in make(project.path, "--dry-run", "setup")) is project.app_db


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_every_stack_feeds_the_same_composites(project: Project) -> None:
    """The Makefile is the composites only, the same in every profile; the core's make/core.mk and
    each stack present's stack.mk feed their gate to STACK_CHECK."""
    composites = (TEMPLATE / "template" / "Makefile").read_text()
    assert (project.path / "Makefile").read_text() == composites
    present = {s for s in ("ansible", "deploy", "python", "web") if getattr(project, s)}
    present |= {"ansible-project"} if project.ansible_project else set()
    have = {path.parent.name: path.read_text() for path in project.path.glob("*/stack.mk")}
    assert set(have) == present
    assert "STACK_CHECK += check-core\n" in (project.path / "make" / "core.mk").read_text()
    for stack, text in have.items():
        assert f"STACK_CHECK += {stack}-check\n" in text, stack


FLOOR_NOTE = "the coverage floor was not applied"
PYTHON_FLOOR_OFF = "--cov-fail-under=0"
WEB_FLOOR_OFF = "--coverage.thresholds=false"


def test_only_args_typed_after_a_test_target_drop_the_coverage_floor(tmp_path: Path) -> None:
    """D172: whatever ARGS says. Everything else keeps the floor, above all the gate."""
    out = render(tmp_path / "p", stacks=["python", "web"], kind="app")

    def floors_off(*argv: str, **env: str) -> set[str]:
        output = make(out, "--dry-run", *argv, env=devcontainer_env(out) | env)
        off = {flag for flag in (PYTHON_FLOOR_OFF, WEB_FLOOR_OFF) if flag in output}
        assert output.count(FLOOR_NOTE) == len(off), output  # and it says so
        return off

    both = {PYTHON_FLOOR_OFF, WEB_FLOOR_OFF}
    for args in ("tests/", "'tests/a.py::b[c d]'", "-k hello -x", "-x", "--count=2"):
        assert floors_off("python-test", f"ARGS={args}") == {PYTHON_FLOOR_OFF}, args
        assert floors_off("test-on", "PYTHON=3.13", f"ARGS={args}") == {PYTHON_FLOOR_OFF}, args
        assert floors_off("web-test", f"ARGS={args}") == {WEB_FLOOR_OFF}, args
        assert floors_off("test", f"ARGS={args}") == both, args
        for gate in ("check", "python-check", "web-check"):
            assert floors_off(gate, f"ARGS={args}") == set(), gate
            assert floors_off(gate, "test", f"ARGS={args}") == set(), gate
    for args in ("", " "):
        assert floors_off("python-test", "web-test", f"ARGS={args}") == set()
    assert floors_off("python-test", "web-test", ARGS="-x") == set()
    (out / "project.mk").write_text("ARGS := -x\n")
    assert floors_off("python-test", "web-test") == set()


# uv in place of a test run that is stopped early: it leaves a killed subprocess's data file behind.
UV_LEAVES_COVERAGE_DATA = """#!/bin/sh
touch "$COVERAGE_FILE" "$COVERAGE_FILE.host.pid7.Xkilledx"
echo "wrote $COVERAGE_FILE: $(ls -A "$(dirname "$COVERAGE_FILE")" | wc -l)"
exit "$UV_STATUS"
"""


@pytest.mark.parametrize("target", ["python-test", "test-on"])
def test_a_run_s_coverage_data_is_its_own_and_goes_with_it(tmp_path: Path, target: str) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/214: no run finds another's data
    files, passed or failed, and what a make target ran leaves none. The e2e has the real ones."""
    out = render(tmp_path / "p", stacks=["python"], kind="library")
    stub = tmp_path / "bin"
    stub.mkdir()
    # rm works and still says it failed: the tests' exit status has to stand
    rm = f'#!/bin/sh\n{shutil.which("rm")} "$@"\nexit 19\n'
    for name, script in {"uv": UV_LEAVES_COVERAGE_DATA, "rm": rm}.items():
        (stub / name).write_text(script)
        (stub / name).chmod(0o755)
    shared = tmp_path / ".coverage"  # the image names one for every run
    env = devcontainer_env(out) | {"COVERAGE_FILE": str(shared), "TMPDIR": "."}
    env["PATH"] = f"{stub}{os.pathsep}{env['PATH']}"

    def run(status: int, args: str = "") -> tuple[Path, int]:
        argv = (target, "PYTHON=3.13", f"ARGS={args}")
        output = make(out, *argv, check=False, env=env | {"UV_STATUS": str(status)})
        failed = re.findall(r"Error (\d+)", output)
        assert failed == ([str(status)] if status else []), output
        wrote = re.search(r"^wrote (.+): +(\d+)$", output, re.MULTILINE)
        assert wrote, output
        return Path(wrote[1]), int(wrote[2])

    used = set()
    for status in (0, 0, 1, 5):
        data, files = run(status)
        assert files == 2  # it started empty
        assert data.is_absolute()  # whatever TMPDIR is
        assert not data.parent.exists()
        used.add(data)
    assert len(used) == 4
    assert not shared.exists()

    assert run(0, "-k a --cov-append")[0] == shared  # it adds to the last run's data, so that stays
    assert shared.exists()


# tools/dev.py's `run`, with a dry run in place of the devcontainer (no host variable reaches it).
RUN_IN_DEVCONTAINER = """\
import os, sys
env = {"PATH": os.environ["PATH"], "IN_DEVCONTAINER": "1"}
os.execvpe("make", ["make", "--dry-run", *sys.argv[3:]], env)
"""
PROJECT_TARGETS = """\
HOST_TARGETS += on-host
on-host: ; @$(MAKE) python-test
verify: ; @$(MAKE) python-test
"""


def test_the_goals_typed_decide_about_the_coverage_floor(tmp_path: Path) -> None:
    """D172: also through the host's bridge, which runs each goal by itself, and in a make that
    another make runs."""
    out = render(tmp_path / "p", stacks=["python"], kind="app")
    (out / "project.mk").write_text(PROJECT_TARGETS)
    (out / "tools" / "dev.py").write_text(RUN_IN_DEVCONTAINER)

    def floor_off(*argv: str, env: dict[str, str]) -> bool:
        output = make(out, *argv, "ARGS=-x", env=env)
        assert re.search(r"run pytest .*-x", output), output
        return PYTHON_FLOOR_OFF in output

    assert floor_off("python-test", env=host_env())
    assert floor_off("test", "python-test", env=host_env())
    for goals in (
        ["python-test", "python-types"],
        ["python-types", "test"],
        ["on-host"],
        ["verify"],
    ):
        assert not floor_off(*goals, env=host_env()), goals
    inside = devcontainer_env(out)
    assert floor_off("--dry-run", "python-test", env=inside)
    assert not floor_off("--dry-run", "verify", env=inside)
    # Left over in a shell: a value can only keep the floor
    for stale in ({"MAKELEVEL": "1"}, {"TYPED_GOALS": "lint"}):
        assert not floor_off("--dry-run", "python-test", env=inside | stale), stale
    assert not floor_off("--dry-run", "check", env=inside | {"TYPED_GOALS": "python-test"})


def caller(project: Project, name: str) -> dict[str, object]:
    """The one job of ``.github/workflows/<name>.yml``: workflows-python, by its commit."""
    workflow = load(project.path / ".github" / "workflows" / f"{name}.yml")
    assert isinstance(workflow, dict)
    assert list(workflow["jobs"]) == [name]
    job = workflow["jobs"][name]
    owner, repo, sha = const("shared_owner"), const("workflows_repo"), const("workflows_sha")
    assert job["uses"] == f"{owner}/{repo}/.github/workflows/python.yml@{sha}"
    # pull-requests: read for the gate's fragments check (D145), which workflows-python's gate
    # job asks for in every caller (a job may hold no more than its caller grants)
    want = {"contents": "read", "packages": "write", "pull-requests": "read"}
    assert job["permissions"] == want
    return job


def required_checks(project: Project, ruleset: str) -> list[str]:
    declared = read_json5(project.path / ".github" / "rulesets" / f"{ruleset}.json")
    assert declared["name"] == ruleset
    rules = declared["rules"]
    assert isinstance(rules, list)
    (checks,) = [r for r in rules if r["type"] == "required_status_checks"]
    return [c["context"] for c in checks["parameters"]["required_status_checks"]]


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_rulesets_declare_what_github_enforces(project: Project) -> None:
    """D234: a PR need not be up to date with main, in any ruleset; and the field GitHub adds to
    every pull request rule is declared, or `make repo-check` could not see it change."""
    found = []
    for path in (project.path / ".github" / "rulesets").glob("*.json"):
        rules = read_json5(path)["rules"]
        assert isinstance(rules, list)
        for rule in rules:
            found.append(rule["type"])
            if rule["type"] == "required_status_checks":
                assert rule["parameters"]["strict_required_status_checks_policy"] is False, path
            if rule["type"] == "pull_request":
                field = "require_extra_approval_for_unattributed_changes"
                assert rule["parameters"][field] is True, path
    assert {"pull_request", "required_status_checks"} <= set(found)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_ci_caller_and_required_checks_per_stack(project: Project) -> None:
    """#35: the core and each stack present have their own caller and ruleset, nothing else."""
    workflows = {p.stem for p in (project.path / ".github" / "workflows").glob("*.yml")}
    rulesets = {p.stem for p in (project.path / ".github" / "rulesets").glob("*.json")}
    stacks = answers(project.path)["stacks"]
    assert isinstance(stacks, list)
    checked = [s for s in stacks if s not in SERVICE_STACKS]
    other = {"ansible-disclose", "ansible-publish", "docs", "release", "runner-guards"}
    other |= {"ansible-macos", "cd", "image", "template-drift"}
    assert ("cd" in workflows) is project.deploy
    assert ("image" in workflows) is bool(project.platforms)  # which no ruleset requires
    assert workflows - other == {"core", *checked}
    assert rulesets == {"main", "tags", *(f"ci-{s}" for s in checked)}

    core = caller(project, "core")
    assert core["with"] == {"target": "check-core", "audit": "", "fetch-depth": 0}
    assert required_checks(project, "main") == ["core / make check-core (devcontainer)"]
    main = read_json5(project.path / ".github" / "rulesets" / "main.json")["rules"]
    assert isinstance(main, list)
    (pull_request,) = [r for r in main if r["type"] == "pull_request"]
    assert pull_request["parameters"]["allowed_merge_methods"] == ["squash"]

    if project.deploy:
        required = ["deploy / make deploy-check (devcontainer)", "runner guards (ansible-devkit)"]
        guards = load(project.path / ".github" / "workflows" / "runner-guards.yml")
        assert isinstance(guards, dict)
        assert guards["jobs"]["runner-guards"]["name"] == required[1]
        assert required_checks(project, "ci-deploy") == required

    if project.python:
        python = caller(project, "python")
        common = {"target": "python-check", "audit": "python-audit", "image": False}
        want = [f"python / make {t} (devcontainer)" for t in ("python-check", "python-audit")]
        if project.app:
            assert python["with"] == common | {"smoke": True}
            want.append("python / make smoke (devcontainer)")
        else:
            pythons = const("library_pythons")
            assert isinstance(pythons, list)
            with_ = python["with"]
            assert isinstance(with_, dict)
            assert json5.loads(with_.pop("python-versions")) == pythons
            assert with_ == common | {"fetch-depth": 0}
            want += [f"python / make test-on {v} (devcontainer)" for v in pythons]
        assert required_checks(project, "ci-python") == want
    environments = read_json5(project.path / ".github" / "repo-settings.json")["environments"]
    publish = {"testpypi": {"branches": ["main"]}, "pypi": {"branches": ["main"]}}
    release = {"release": {"branches": ["main"]}} if project.ansible else {}
    release |= {"deploy": {"branches": ["main"]}} if project.deploy else {}
    assert environments == release | (publish if project.library else {})
    # the collection's own release tags are protected where there is a collection, and only there
    tags = read_json5(project.path / ".github" / "rulesets" / "tags.json")["conditions"]
    protected = ["refs/tags/v*", *(["refs/tags/ansible-v*"] if project.ansible else [])]
    assert tags == {"ref_name": {"include": protected, "exclude": []}}


FULL_SHA = re.compile(r"^[\w./-]+@[0-9a-f]{40}$")


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_repo_md_lists_the_required_checks(project: Project) -> None:
    """#116 (D141): REPO.md's generated table is every check the rulesets require, fresh as
    rendered (dk docs check fails a stale or missing block), so a new repo's lint passes."""
    text = (project.path / "REPO.md").read_text()
    assert text.count("<!-- dk:checks -->") == 1
    assert text.count("<!-- /dk:checks -->") == 1
    block = text.split("<!-- dk:checks -->")[1].split("<!-- /dk:checks -->")[0]
    listed = re.findall(r"^\| `([^`]+)` \|", block, re.MULTILINE)
    # by file name, as dk lists them: `ci-ansible-project.json` comes before `ci-ansible.json`
    rulesets = [p.stem for p in sorted((project.path / ".github" / "rulesets").glob("*.json"))]
    want = [c for r in rulesets if r != "tags" for c in required_checks(project, r)]
    assert listed == want
    if not (project.path / ".git").exists():
        git(project.path, "init", "--quiet")
    assert_docs_check(project.path)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_drift_workflow_checks_the_rulesets(project: Project) -> None:
    """#116 (D142): weekly, read-only, the pinned dk run as the host runs it; actions by SHA."""
    workflow = load(project.path / ".github" / "workflows" / "template-drift.yml")
    assert isinstance(workflow, dict)
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["rulesets"]
    assert job["permissions"] == {"contents": "read", "checks": "read"}
    steps = job["steps"]
    uses = [s["uses"] for s in steps if "uses" in s]
    assert uses
    assert all(FULL_SHA.fullmatch(u) for u in uses), uses
    (run,) = [s for s in steps if "run" in s]
    assert run["run"] == "python3 tools/dev.py dk repo check --rulesets-only --contexts"
    assert run["env"] == {"GH_TOKEN": "${{ github.token }}"}


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_runner_guards_run_on_every_repo(project: Project) -> None:
    """D148 (IaaC#936): FORKGUARD-01/02 and LABTRIGGER-01 run on every PR and push to main, hosted,
    read-only, from ansible-devkit at the pinned release, over the repo's own workflows; and the
    rendered workflows pass them (the fleet's reusable workflows trusted at their release tag)."""
    workflow = load(project.path / ".github" / "workflows" / "runner-guards.yml")
    assert isinstance(workflow, dict)
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    assert set(triggers) == {"pull_request", "push"}
    assert triggers["push"] == {"branches": ["main"]}
    assert workflow["permissions"] == {"contents": "read"}
    (job,) = workflow["jobs"].values()
    assert job["runs-on"] == "ubuntu-latest"
    assert job["permissions"] == {"contents": "read"}
    sha = const("ansible_devkit_sha")
    assert job["env"]["DEVKIT"] == (
        f"git+https://github.com/code-is-magic/devkit-core@{sha}#subdirectory=ansible-tools"
    )
    steps = job["steps"]
    uses = [s["uses"] for s in steps if "uses" in s]
    assert uses
    assert all(FULL_SHA.fullmatch(u) for u in uses), uses
    runs = [s["run"] for s in steps if "run" in s]
    for check in ("workflow-fork-guard", "lab-triggers"):
        assert any(f"devkit check {check} " in r for r in runs), (check, runs)
    config = next(r for r in runs if "devkit.toml" in r)
    owner, repo = const("shared_owner"), const("workflows_repo")
    assert f'"{owner}/{repo}"' in config
    assert f'"{owner}/workflows-web"' in config
    labels = '["lab", "deploy"]' if project.deploy else '["lab"]'
    assert f"privileged_labels = {labels}" in config
    assert 'unprivileged_labels = ["isolated"]' in config


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_library_releases_from_changelog_fragments(project: Project) -> None:
    """#117 (D143, D144): a library seeds changelog.d/, adds `make fragment` and the host's
    `make release-pr`, checks fragments in check-core (re-run on label changes), and labels
    Renovate's PRs `no-changelog`. Nothing of it reaches an app or a repo without python."""
    library = project.library
    readme = project.path / "python" / "changelog.d" / "README.md"
    assert readme.exists() is library
    workflow = load(project.path / ".github" / "workflows" / "core.yml")
    assert isinstance(workflow, dict)
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    types = (triggers["pull_request"] or {}).get("types", [])
    assert ({"labeled", "unlabeled"} <= set(types)) is library
    assert (read_json5(project.path / "renovate.json5").get("addLabels") == ["no-changelog"]) is (
        library
    )
    labels = read_json5(project.path / ".github" / "repo-settings.json").get("labels", [])
    assert isinstance(labels, list)
    # declared, so `make repo-apply` creates it before anyone needs to label a PR
    assert ([label["name"] for label in labels] == ["no-changelog"]) is library
    assert ("dk release check-fragments" in make(project.path, "--dry-run", "check-core")) is (
        library
    )
    if not library:
        return
    assert_text(readme, "Seeded by template-core", "make fragment", "no-changelog")
    assert_text(project.path / "python" / "CHANGELOG.md", "changelog.d/", "make release-pr")
    release_pr = make(project.path, "--dry-run", "release-pr", "ARGS=--dry-run")
    assert (
        'tools/dev.py --with-args dk release pr --lock "uv lock --directory python"' in release_pr
    )
    fragment = make(project.path, "--dry-run", "fragment", "TYPE=fixed", "TEXT=it's $x")
    assert 'dk release fragment "$FRAGMENT_TYPE" "$FRAGMENT_TEXT"' in fragment
    missing = make(project.path, "--dry-run", "fragment", "TYPE=fixed", check=False)
    assert "TEXT is required" in missing


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_ansible_stack_is_a_collection_with_its_gate_and_release(project: Project) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/45: the ansible stack is a collection
    in ansible/ whose gate is one required check, and whose release publishes galaxy.yml's version
    once: from the `release` environment, in jobs with no repository code, to the destinations the
    repo answered yes to (their jobs: tests/test_ansible_publish.py). Beside a python library it
    keeps its own tag. Nothing of it reaches a repo without the stack."""
    workflows = project.path / ".github" / "workflows"
    ruleset = project.path / ".github" / "rulesets" / "ci-ansible.json"
    settings_json = read_json5(project.path / ".github" / "repo-settings.json")
    environments = settings_json["environments"]
    assert isinstance(environments, dict)
    for path in (project.path / "ansible", workflows / "ansible.yml", ruleset):
        assert path.exists() is project.ansible, path
    assert (workflows / "ansible-publish.yml").exists() is bool(project.publishes)
    assert (workflows / "ansible-disclose.yml").exists() is project.ansible
    assert ("release" in environments) is project.ansible
    if not project.ansible:
        return
    galaxy = load(project.path / "ansible" / "galaxy.yml")
    assert isinstance(galaxy, dict)
    assert (galaxy["namespace"], galaxy["name"]) == ("richard_lynch", "demo_proj")
    assert environments["release"] == {"branches": ["main"]}
    # the stack's own tooling is never in the tarball
    assert {"collection.py", "stack.mk", "pyproject.toml", "uv.lock"} <= set(galaxy["build_ignore"])
    gate = make(project.path, "--dry-run", "ansible-check")
    for action in ("lint", "gates", "sanity", "units", "molecule", "build", "notes"):
        assert f"collection.py {project.path / 'ansible'} {action}" in gate, action
    assert "collection.py" in make(project.path, "--dry-run", "check")  # in the repo's gate
    # a collection that keeps galaxy.yml at the repo's root says so in project.mk
    rooted = make(project.path, "--dry-run", "ansible-build", "ANSIBLE_COLLECTION=.")
    assert f"collection.py {project.path} build" in rooted
    assert_text(ruleset, '"context": "ansible / make ansible-check (devcontainer)"')
    assert required_checks(project, "ci-ansible")[1:] == ["disclosure gate"]
    if not project.publishes:
        return
    release = load(workflows / "ansible-publish.yml")
    assert isinstance(release, dict)
    prefix = "ansible-v" if project.library else "v"
    assert f"ANSIBLE_TAG_PREFIX={prefix} " in json.dumps(release["jobs"]["build"])
    assert f'== \\"{prefix}${{VERSION}}\\"' in json.dumps(release["jobs"]["tag"])


@pytest.mark.parametrize("asked", [False, True])
def test_a_collection_s_scenarios_run_on_a_hosted_mac_when_asked(
    tmp_path: Path, asked: bool
) -> None:
    """https://github.com/code-is-magic/template-core/issues/511: a Mac's minutes cost
    more, so the job is asked for, never runs on a pull request, and ends after 10 minutes."""
    out = render(tmp_path / "out", stacks=["ansible"], macos_ansible=asked)
    workflow = out / ".github" / "workflows" / "ansible-macos.yml"
    assert workflow.exists() is asked
    if not asked:
        return
    found = load(workflow)
    assert isinstance(found, dict)
    triggers = found.get("on", found.get(True))
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"]["branches"] == ["main"]
    job = found["jobs"]["molecule"]
    assert job["runs-on"].startswith("macos-")
    assert job["timeout-minutes"] == 10
    assert "make ansible-molecule IN_DEVCONTAINER=1" in job["steps"][-1]["run"]


def test_the_mac_job_is_refused_with_the_private_reader(tmp_path: Path) -> None:
    """It has no step that fetches the reader's archives, so it could only fail."""
    url = "https://registry.example.com/repos/group/api/"
    reader = {"registry_ansible": "active", "registry_url_ansible": url}
    with pytest.raises(ValueError, match="the Mac job has no private dependency reader"):
        render(tmp_path / "out", stacks=["ansible"], macos_ansible=True, **reader)


def test_a_collection_s_scenario_is_whole_or_fails(tmp_path: Path) -> None:
    """A scenario without its verify is an error and never skipped. A collection that has no
    scenario is told so."""
    out = render(tmp_path / "out", stacks=["ansible"])
    commit(out)

    def run() -> subprocess.CompletedProcess[str]:
        argv = [sys.executable, "ansible/collection.py", "ansible", "molecule"]
        env = {"PATH": "/usr/bin:/bin", "ANSIBLE_WORKSPACE": str(tmp_path / "workspace")}
        return subprocess.run(argv, cwd=out, env=env, capture_output=True, text=True, check=False)

    scenario = out / "ansible" / "extensions" / "molecule" / "default"
    (scenario / "verify.yml").unlink()
    refused = run()
    assert refused.returncode == 1
    assert "extensions/molecule/default has no verify.yml" in refused.stderr
    scenario.rename(scenario.with_name("macos-only"))
    assert "extensions/molecule/macos-only has no verify.yml" in run().stderr  # on Linux too
    shutil.rmtree(scenario.with_name("macos-only"))
    none = run()
    assert none.returncode == 0
    assert "no role is run here" in none.stdout


def stack_module(project: Project) -> types.ModuleType:
    """ansible/collection.py as a module, without leaving bytecode in the rendered repo."""
    source = project.path / "ansible" / "collection.py"
    module = types.ModuleType("collection")
    module.__file__ = str(source)
    exec(compile(source.read_text(), str(source), "exec"), module.__dict__)  # ruff: ignore[exec-builtin] the template's own script
    return module


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_ansible_stack_tests_a_declared_list_of_ansible_core_versions(project: Project) -> None:
    """D189: sanity and the unit tests run on each ansible-core of `ANSIBLE_CORE_VERSIONS`, which
    holds one. A move to another adds it in one line and removes it afterwards (expand and
    contract): both then run in the same required job, never a standing matrix."""
    if not project.ansible:
        return
    run = f"python collection.py {project.path / 'ansible'}"
    for target, action in (("ansible-sanity", "sanity"), ("ansible-test", "units")):
        one = make(project.path, "--dry-run", target)
        assert one.count(f"{run} {action}") == 1
        assert re.search(r"for core in \d+\.\d+; do", one), one
        assert '--with "ansible-core==$core.*"' in one
        both = make(project.path, "--dry-run", target, "ANSIBLE_CORE_VERSIONS=2.21 2.22")
        assert "for core in 2.21 2.22; do" in both
    empty = make(project.path, "--dry-run", "ansible-sanity", "ANSIBLE_CORE_VERSIONS=", check=False)
    assert "ANSIBLE_CORE_VERSIONS is empty" in empty  # never a gate that tested nothing
    # the one line a repo adds is its project.mk's, read after the stack's default
    project_mk = project.path / "project.mk"
    seeded = project_mk.read_text()
    try:
        project_mk.write_text(seeded + "ANSIBLE_CORE_VERSIONS := 2.20 2.21\n")
        assert "for core in 2.20 2.21; do" in make(project.path, "--dry-run", "ansible-check")
    finally:
        project_mk.write_text(seeded)  # the render is shared with the other tests
    assert_text(
        project.path / "docs" / "template" / "ansible.md", "## Moving to another ansible-core"
    )


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_collection_is_tested_on_its_hosts_pythons(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D197: a module runs on the managed host's Python. Each of `ANSIBLE_PYTHONS` gets
    ansible-test's compile and import tests and the unit tests, beside the full run on the
    devcontainer's; an empty list is refused."""
    if not project.ansible:
        return
    for target in ("ansible-sanity", "ansible-test"):
        assert " --pythons 3.11 3.12 3.13;" in make(project.path, "--dry-run", target)
        asked = make(project.path, "--dry-run", target, "ANSIBLE_PYTHONS=3.9 3.11")
        assert " --pythons 3.9 3.11;" in asked
        empty = make(project.path, "--dry-run", target, "ANSIBLE_PYTHONS=", check=False)
        assert "ANSIBLE_PYTHONS is empty" in empty
    collection = stack_module(project)
    ran: list[tuple[str, ...]] = []

    def note(*argv: str, **_: object) -> None:
        ran.append(argv)

    monkeypatch.setattr(collection, "workspace", lambda _root: (tmp_path, {}))
    monkeypatch.setattr(collection, "run", note)
    monkeypatch.setattr(collection, "run_every_test", note)
    monkeypatch.setattr(collection, "installed", lambda _pythons: {})
    monkeypatch.setattr(collection, "on_ansible_core", lambda: None)
    own = collection.python()
    collection.sanity(tmp_path, ["3.11", own])
    venv = ("ansible-test", "sanity", "--venv", "--python")
    assert ran == [
        (*venv, own, "--color"),
        (*venv, "3.11", "--test", "compile", "--test", "import", "--color"),
    ]
    ran.clear()
    (tmp_path / "tests" / "unit").mkdir(parents=True)
    collection.units(tmp_path, ["3.11", own])
    assert [argv[4] for argv in ran] == [own, "3.11"]
    # ansible-test picks a managed host's tests by their path: with modules, some must be there
    unit = tmp_path / "tests" / "unit"
    for file in (tmp_path / "plugins" / "modules" / "thing.py", unit / "test_thing.py"):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    with pytest.raises(collection.CollectionError, match=r"Move the modules' own: test_thing\.py"):
        collection.units(tmp_path, ["3.11", own])
    (unit / "plugins" / "modules").mkdir(parents=True)
    (unit / "test_thing.py").rename(unit / "plugins" / "modules" / "test_thing.py")
    collection.units(tmp_path, ["3.11", own])


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_ansible_stack_runs_ansible_devkit_s_gates_itself(project: Project) -> None:
    """D189: the static gates are in the ansible job and the disclosure gate in the core's (it reads
    commits), from ansible-devkit as a locked tool at the fleet's pinned release; no workflow of
    ansible-devkit is called. Beside a collection at the repo's root, nothing the template renders
    is the collection's (D188: the gates never need an exception for a template file)."""
    if not project.ansible:
        return
    stack = project.path / "ansible"
    assert f"collection.py {stack} disclose" in make(project.path, "--dry-run", "check-core")
    assert "disclose" not in make(project.path, "--dry-run", "ansible-check")
    tools = tomllib.loads((stack / "pyproject.toml").read_text())
    assert "ansible-devkit" in tools["dependency-groups"]["dev"]
    assert tools["tool"]["uv"]["sources"]["ansible-devkit"] == {
        "git": "https://github.com/code-is-magic/devkit-core",
        "rev": const("ansible_devkit_sha"),
        "subdirectory": "ansible-tools",
    }
    for workflow in (project.path / ".github" / "workflows").glob("*.yml"):
        assert "ansible-devkit/.github/workflows" not in workflow.read_text(), workflow
    collection = stack_module(project)
    assert {"silent-guards", "diff-leak", "molecule-verify", "dependencies"} <= set(
        collection.GATES
    )
    assert not {"workflow-fork-guard", "lab-triggers"} & set(collection.GATES)  # the core's (D148)
    assert "<namespace>.<name>" in tomllib.loads(collection.DEVKIT_TOML)["silent_guards"].values()
    other_layers = set(layers()) - {"ansible", "ansible-project"}
    for path in project.path.iterdir():
        if path.name in {".git", ".gitignore", "README.md", "docs", *other_layers}:
            continue  # the collection's own beside a root galaxy.yml, and stacks it does not have
        assert collection.template_owned(path.name, project.path), path.name
    for path in (project.path / "docs").iterdir():
        assert collection.template_owned(f"docs/{path.name}", project.path) or project.python, path
    assert not collection.template_owned("roles/hello/tasks/main.yml", project.path)
    assert not collection.template_owned("docs/usage.md", project.path)
    # what ANSIBLE_INCLUDE never takes (D213) is what the template put in tools/
    tools = {str(p.relative_to(project.path)) for p in (project.path / "tools").rglob("*")}
    assert set(collection.TEMPLATE_TOOLS) == {t for t in tools if "__pycache__" not in t}
    assert collection.template_owned("collection.py", stack)
    assert not collection.template_owned("docs/template/x.md", stack)
    renovate = read_json5(project.path / "renovate.json5")
    managers = renovate["customManagers"]
    assert isinstance(managers, list)
    (manager,) = managers
    assert manager["datasourceTemplate"] == "galaxy-collection"
    galaxy = (
        'dependencies:\n  community.general: ">=8.0.0,<13.0.0"\n  "ansible.posix": \'>=1.5.0\'\n'
    )
    pattern = str(manager["matchStrings"][0]).replace("(?<", "(?P<")
    assert [found.group("depName", "currentValue") for found in re.finditer(pattern, galaxy)] == [
        ("community.general", ">=8.0.0,<13.0.0"),
        ("ansible.posix", ">=1.5.0"),
    ]
    assert re.search(str(manager["managerFilePatterns"][0]).strip("/"), "ansible/galaxy.yml")
    assert renovate["packageRules"] == [
        {
            "matchDatasources": ["galaxy-collection"],
            "groupName": "Galaxy collections",
            "rangeStrategy": "widen",
            "automerge": False,
        }
    ]


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_root_collection_s_lists_name_only_its_own_files_in_the_copy(project: Project) -> None:
    """D188: what ansible-devkit's own workflow still needs for the template's files (dependency
    baseline entries, sanity ignores) is dropped from the copy the stack checks, where those files
    are not; a malformed baseline is a message, not a traceback."""
    if not project.ansible:
        return
    stack = project.path / "ansible"
    collection = stack_module(project)
    # while ansible-devkit's own workflow still checks the whole repo, its baseline of dependency
    # findings names template files: the copy's keeps the collection's own entries only
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch)
        (copy / "devkit.toml").write_text('[dependencies]\nbaseline = "known.json"\n')
        ours, theirs = "DEP-02|roles/a/tasks/main.yml|x", "DEP-04|.github/workflows/core.yml|y"
        recorded = {"entries": {ours: 1, theirs: 2}, "reasons": {ours: "a b c", theirs: "d e f"}}
        (copy / "known.json").write_text(json.dumps(recorded))
        collection.own_baseline(copy, project.path)
        # the same for ansible-test's ignores: one of a file that is not in the copy fails sanity
        ignores = copy / "tests" / "sanity" / "ignore-2.21.txt"
        ignores.parent.mkdir(parents=True)
        kept = "# why\nplugins/modules/x.py validate-modules:doc-missing # ours\n"
        ignores.write_text(
            kept + "tools/dev.py pylint:disallowed-name\n.githooks/pre-commit shebang\n"
        )
        collection.own_ignores(copy, project.path)
        assert ignores.read_text() == kept
        collection.own_ignores(copy, stack)  # in ansible/, only the stack's own files are left out
        assert ignores.read_text() == kept
        (copy / "known.json").write_text('{"entries": {"no-bar": 1}, "reasons": null}')
        # a malformed key is devkit's to refuse, not a crash here
        collection.own_baseline(copy, stack)
        (copy / "known.json").write_text(json.dumps(recorded))
        collection.own_baseline(copy, project.path)
        assert json.loads((copy / "known.json").read_text()) == {
            "entries": {ours: 1},
            "reasons": {ours: "a b c"},
        }


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_sanity_test_skipped_for_want_of_its_program_fails(project: Project) -> None:
    """D194: ansible-test only warns, and exits 0, when a sanity test's program is missing."""
    if not project.ansible:
        return
    collection = stack_module(project)

    def sanity(script: str) -> None:
        collection.run_every_test(sys.executable, "-c", script, cwd=project.path, env={})

    warning = """print('WARNING: Required program "pwsh" not found.')"""
    sanity("print('all good')")
    with pytest.raises(collection.CollectionError, match="pwsh not installed here"):
        sanity(warning)
    with pytest.raises(collection.CollectionError, match="exit 3"):
        sanity(f"{warning}; raise SystemExit(3)")


# What ansible-devkit's disclosure gate reads as a reference to a 1Password item (its `op-ref`).
SECRET_REFERENCE = re.compile(r"op://[A-Za-z0-9][^\s'\"`<>]*")


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_no_rendered_file_looks_like_a_secret_reference(project: Project) -> None:
    """D188: a generated repo passes every gate with no exception. The placeholder for where
    1Password keeps a secret is `op://<vault>/<item>/<field>`, which a scanner for secret
    references does not read as one."""
    for path in project.path.rglob("*"):
        if path.is_file() and ".git" not in path.relative_to(project.path).parts:
            try:
                text = path.read_text()
            except UnicodeDecodeError:
                continue
            assert not SECRET_REFERENCE.search(text), path


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_library_scopes_api_check_and_declares_its_breaks(project: Project) -> None:
    """#119 (dk v0.9.0): `[tool.devkit] api` is the project's to edit in the 3-way-merged
    pyproject.toml, and the python docs say how to scope `make api-check` and declare a break."""
    if not project.python:
        pytest.skip("no python stack")
    header = (project.path / "python" / "pyproject.toml").read_text().split("\n[", 1)[0]
    assert "[tool.devkit]" in header
    docs = project.path / "docs" / "template" / "python.md"
    assert_text(docs, "## The API check (libraries)", "TYPE=breaking", "a major above")
    example = re.search(r"```toml\n(.*?)```", docs.read_text(), re.DOTALL)
    assert example, "python.md shows the [tool.devkit] table"
    table = tomllib.loads(textwrap.dedent(example.group(1)))
    assert table["tool"]["devkit"]["api"]  # a non-empty list, as dk wants
    if project.library:
        assert_text(project.path / "python" / "changelog.d" / "README.md", "make api-check")


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_an_app_gives_smoke_made_up_settings_in_a_file_of_its_own(project: Project) -> None:
    """D192 (dk v0.10.0): the python docs show an app's `python/smoke.toml` as `dk python smoke`
    takes it, and the template ships no such file, which is the project's."""
    if not project.python:
        pytest.skip("no python stack")
    assert not (project.path / "python" / "smoke.toml").exists()
    docs = (project.path / "docs" / "template" / "python.md").read_text()
    section = docs.partition("\n## Settings for `make smoke`\n")[2].partition("\n## ")[0]
    assert bool(section) is project.app
    assert ("(#settings-for-make-smoke)" in docs) is project.app
    assert "python-smoke" not in docs.replace(section, "")  # no other way out is named
    if not project.app:
        return
    example = re.search(r"```toml\n(.*?)```", section, re.DOTALL)
    assert example, "python.md shows a smoke.toml"
    (table,) = tomllib.loads(example.group(1)).items()  # one table and nothing else
    assert table[0] == "made-up-settings"
    prefix = f"{project.package.upper()}_"  # the settings' env_prefix
    assert all(
        name.startswith(prefix) and isinstance(value, str) for name, value in table[1].items()
    )
    for said in ("Never a real credential", "`op://`", "`DATABASE_URL`", "commit it"):
        assert said in section, said


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_prod_image_is_not_built_without_ca_certificates(
    project: Project, tmp_path: Path
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/401: the prod stage installs the
    system's CA certificates, and its last build step, as the app's user and offline, runs the
    script below. tests/test_e2e.py builds the image and calls HTTPS servers from it."""
    if not project.app:
        return
    script = ca_check_script(project.path / "python" / "Dockerfile")

    def check(store: Path) -> subprocess.CompletedProcess[str]:
        env = os.environ | {"SSL_CERT_DIR": str(store), "SSL_CERT_FILE": str(tmp_path / "none")}
        return subprocess.run(
            [sys.executable, "-c", script], env=env, capture_output=True, text=True, check=False
        )

    system = Path("/etc/ssl/certs")
    assert check(system).returncode == 0, check(system).stderr
    unread = tmp_path / "unread"  # the bundle alone, under a name that OpenSSL doesn't look up
    unread.mkdir()
    shutil.copy(system / "ca-certificates.crt", unread)
    for store in (tmp_path / "missing", unread):
        refused = check(store)
        assert refused.returncode == 1, refused.stdout
        assert "no CA certificates in " in refused.stderr


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_compose_devcontainer(project: Project) -> None:
    """OD-3: compose, one project per checkout, the guard's hash label, loopback-only ports."""
    dc = read_json5(project.path / ".devcontainer" / "devcontainer.json")
    assert dc["dockerComposeFile"] == ["../compose.yaml"]
    assert dc["service"] == "dev"
    assert dc["initializeCommand"] == "python3 tools/dev.py env"
    assert dc["workspaceFolder"] == "${localWorkspaceFolder}"
    assert dc["postCreateCommand"] == "make setup"
    # docker-outside-of-docker in every repo (D139): `make smoke`, and a feature gives the CI
    # build its context. Its committed lock pins each feature's version and digest, so `make up`
    # dirties nothing.
    features = dc["features"]
    assert isinstance(features, dict)
    assert "ghcr.io/devcontainers/features/docker-outside-of-docker:1" in features
    lock = project.path / ".devcontainer" / "devcontainer-lock.json"
    assert json.loads(lock.read_text())["features"].keys() == features.keys()
    compose = load(project.path / "compose.yaml")
    assert isinstance(compose, dict)
    assert (
        compose["name"] == "${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}"
    )  # .env, by dev.py env
    dev = compose["services"]["dev"]
    assert dev["labels"]["config_hash"] == "${CONFIG_HASH:?run python3 tools/dev.py env}"
    assert dev["build"]["context"] == ".devcontainer"
    python = "3.14" if not project.library else const("library_dev_python")
    assert dev["build"]["args"]["PYTHON_VERSION"] == python
    subpath = "envs/${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}/venv"
    mount = {
        "type": "volume",
        "source": "uv-shared",
        "target": "/opt/venv",
        "volume": {"subpath": subpath},
    }
    assert mount in dev["volumes"]
    assert "uv-shared:/uv" in dev["volumes"]
    assert dev["environment"]["UV_PROJECT_ENVIRONMENT"] == f"/uv/{subpath}"
    assert compose["volumes"]["uv-shared"] == {"external": True}
    setup = (project.path / "Makefile").read_text().split("\nsetup:", 1)[1].split("\n\n", 1)[0]
    assert setup.strip().splitlines()[-1].strip() == "@python3 tools/protect_venv.py"
    dockerfile = (project.path / ".devcontainer" / "Dockerfile").read_text()
    assert "UV_CACHE_DIR=/uv/cache" in dockerfile
    assert "UV_LINK_MODE=hardlink" in dockerfile
    assert "UV_PROJECT_ENVIRONMENT=/opt/venv" in dockerfile
    assert "/cache/uv" not in dockerfile
    # docker-outside-of-docker reaches the host's socket directly, never through its socat proxy,
    # which cuts an exec's output once its stdin closes (#50).
    assert dev["group_add"] == ["0"]
    assert dev["environment"]["DOCKER_HOST"] == "unix:///var/run/docker-host.sock"
    ports = ([8000] if project.app else []) + ([8001] if project.docs else [])
    published = [int(p.removeprefix("127.0.0.1::")) for p in dev.get("ports", [])]
    assert published == ports


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_compose_stack_services(project: Project) -> None:
    """db's Postgres (included, waited for, reached by DATABASE_URL) and the app's worker."""
    compose = load(project.path / "compose.yaml")
    assert isinstance(compose, dict)
    dev = compose["services"]["dev"]
    included = [f"{s}/services.yaml" for s in ("db", "web") if getattr(project, s)]
    assert compose.get("include", []) == included
    url = "postgresql://app:app@db:5432/app"
    if project.db:
        assert dev["depends_on"] == {"db": {"condition": "service_healthy"}}
        assert dev["environment"]["DATABASE_URL"] == url
        db = load(project.path / "db" / "services.yaml")
        assert isinstance(db, dict)
        postgres = db["services"]["db"]
        assert re.fullmatch(r"postgres:18-trixie@sha256:[0-9a-f]{64}", postgres["image"])
        user, password, name = (
            postgres["environment"][f"POSTGRES_{k}"] for k in ("USER", "PASSWORD", "DB")
        )
        assert url == f"postgresql://{user}:{password}@db:5432/{name}"
        assert f"DATABASE_URL={url}" in (project.path / "db" / ".env.example").read_text()
        assert db["volumes"] == {"pgdata": None}  # this checkout's: `make clean` removes it
        # Probed quickly only while it starts, then at most every 30 s (D226); Docker ignores
        # `start_interval` when `start_period` is zero.
        health = postgres["healthcheck"]
        assert health["start_period"] == "60s"
        assert health["start_interval"] == "1s"
        assert health["interval"] == "60s"
    else:
        assert "depends_on" not in dev
        assert "DATABASE_URL" not in dev["environment"]
    # The worker runs in compose, from dev's image and venv, and reloads on a change.
    assert ("worker" in compose["services"]) is ("worker" in project.interfaces)
    if "worker" in project.interfaces:
        worker = compose["services"]["worker"]
        assert worker["build"] == dev["build"]
        subpath = "envs/${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}/venv"
        mount = {
            "type": "volume",
            "source": "uv-shared",
            "target": "/opt/venv",
            "volume": {"subpath": subpath},
        }
        assert mount in worker["volumes"]
        assert {**mount, "target": f"/uv/{subpath}"} in worker["volumes"]
        assert "uv-shared:/uv" not in worker["volumes"]
        assert worker["environment"]["DATABASE_URL"] == url
        assert worker["command"][-1].endswith(
            "exec sh ../.devcontainer/supervise.sh /opt/venv/bin/watchfiles"
            " --filter python /opt/venv/bin/demo-proj-worker src"
        )
        # It starts once `make setup` has synced the venv, not once its script exists (#76).
        assert worker["command"][-1].startswith("until [ -f /opt/venv/.synced ]")
        stack = (project.path / "python" / "stack.mk").read_text()
        assert "SYNCED := $(UV_PROJECT_ENVIRONMENT)/.synced" in stack
        assert (
            "\trm -f $(SYNCED)\n\t$(UV) sync --all-groups --compile-bytecode\n\ttouch $(SYNCED)\n"
            in stack
        )
        assert "restart" not in worker  # the command's loop recovers a crash (D226)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_no_service_restarts_after_an_engine_restart(project: Project) -> None:
    """Any restart policy brings a container back after an engine restart, `on-failure` too (a
    process that ended on the stop signal counts as failed), so `web` and `worker` would come back
    without `dev`. Their command's loop recovers a crash instead (D226)."""
    root = load(project.path / "compose.yaml")
    assert isinstance(root, dict)
    files = [project.path / "compose.yaml", *(project.path / n for n in root.get("include", []))]
    for file in files:
        compose = load(file)
        assert isinstance(compose, dict)
        for name, service in compose["services"].items():
            assert service.get("restart", "no") == "no", f"{file.name}: {name}"


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_new_app_has_no_default_database(project: Project) -> None:
    """The app's own tests of a missing DATABASE_URL skip while db.py has a default (an older repo
    keeps one), so a new app's field is checked here."""
    if not project.app_db:
        return
    src = project.path / "python" / "src" / project.package
    tree = ast.parse((src / "modules/common/adapters/db.py").read_text())
    (field,) = (
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign) and ast.unparse(node.target) == "database_url"
    )
    assert field is not None
    assert ast.unparse(field) == "Field(validation_alias='DATABASE_URL', repr=False)"
    # Without it, the app's own tests of an address from a file skip too.
    assert "SECRETS_DIR = Path('/run/secrets')" in map(ast.unparse, tree.body)
    assert not [path for path in src.rglob("*.py") if "app:app@" in path.read_text()]


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_an_init_runs_every_service_but_postgres(project: Project) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/300: an init as process 1 passes the
    stop signal on and reaps orphans. Postgres handles its own signal, and nothing may cut its
    shutdown short. A service added to a stack has to pick a side here."""
    services: dict[str, dict[str, object]] = {}
    for path in (project.path / "compose.yaml", *project.path.glob("*/services.yaml")):
        config = load(path)
        assert isinstance(config, dict)
        services |= config["services"]
    assert {name for name, service in services.items() if service.get("init") is not True} == (
        {"db"} if project.db else set()
    )
    for name, service in services.items():
        assert not {"stop_signal", "stop_grace_period"} & service.keys(), name


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_only_the_install_compiles_bytecode(project: Project) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/313: `make setup` compiles what it
    installs in the checkout's shared-volume environment; Python itself writes none, or it would
    land in the checkout. As a variable, uv would check every installed file on each `uv run`."""
    if project.python:
        setup = (project.path / "python" / "stack.mk").read_text()
        assert setup.count("$(UV) sync --all-groups --compile-bytecode\n") == 1
        assert setup.count("$(UV) sync") == 1
    image = (project.path / ".devcontainer" / "Dockerfile").read_text()
    assert re.search(r"^ +PYTHONDONTWRITEBYTECODE=1 ", image, re.MULTILINE)
    for path in (".devcontainer/Dockerfile", "compose.yaml"):
        assert "UV_COMPILE_BYTECODE" not in (project.path / path).read_text(), path


def test_this_repos_own_devcontainer_runs_an_init() -> None:
    compose = load(TEMPLATE / "compose.yaml")
    assert isinstance(compose, dict)
    assert {name: service.get("init") for name, service in compose["services"].items()} == {
        "dev": True
    }


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_lone_dev_service_makes_no_network(project: Project) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/193: a network per checkout takes one
    of the daemon's ~31 address pools. `dev` alone runs on Docker's default bridge; with db or web
    every service stays on the project's network, where they (and smoke) find each other."""
    compose = load(project.path / "compose.yaml")
    assert isinstance(compose, dict)
    alone = not (project.db or project.web)
    if alone:
        assert set(compose["services"]) == {"dev"}
    for name, service in compose["services"].items():
        assert service.get("network_mode") == ("bridge" if alone else None), name
        assert "networks" not in service, name
    assert "networks" not in compose


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_web_dev_server(project: Project) -> None:
    """D134: Vite is compose's `web` service on the dev image's node stage, proxying to dev:8000."""
    compose = load(project.path / "compose.yaml")
    assert isinstance(compose, dict)
    dev = compose["services"]["dev"]
    assert ("pnpm-store:/cache/pnpm" in dev["volumes"]) is project.web
    if not project.web:
        return
    assert compose["volumes"]["pnpm-store"] == {"external": True}
    web = load(project.path / "web" / "services.yaml")
    assert isinstance(web, dict)
    vite = web["services"]["web"]
    assert vite["build"] == {"context": "../.devcontainer", "target": "node"}  # the one node pin
    assert vite["ports"] == ["127.0.0.1::5173"]
    assert vite["environment"] == {"WEB_API_URL": "http://dev:8000"}
    assert all(v.endswith(":ro") for v in vite["volumes"])  # it writes nothing in the checkout


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_claude_code_config(project: Project) -> None:
    """Apps serving MCP register it as a git-rooted stdio bridge and pre-approve it (O16)."""
    settings_json = read_json5(project.path / ".claude" / "settings.json")
    permissions = settings_json["permissions"]
    assert isinstance(permissions, dict)
    assert "Bash(make:*)" in permissions["allow"]
    assert "Read(./.env)" in permissions["deny"]
    if not project.deploy:
        assert set(permissions) == {"allow", "deny"}  # no `ask_targets`, so no prompt
    if "mcp" in project.interfaces:
        servers = read_json5(project.path / ".mcp.json")["mcpServers"]
        assert isinstance(servers, dict)
        assert list(servers) == settings_json["enabledMcpjsonServers"] == ["demo-proj"]
        command = servers["demo-proj"]
        assert command["command"] == "sh"
        assert '$(git rev-parse --show-toplevel)/tools/dev.py" mcp' in command["args"][1]
    else:
        assert "enabledMcpjsonServers" not in settings_json


@pytest.mark.parametrize("project", FULL_LINT, indirect=True)
def test_rendered_project_passes_its_own_lint(
    project: Project, record_property: Callable[[str, object], None]
) -> None:
    """The rendered project's real `make lint`: its prek hooks (every stack's), rule tests, deptry.

    The checks are the project's own, read from its files: a hook added to the template is exercised
    here with no change to this test. Pyrefly, pytest and the lock run in the e2e.
    """
    assert_lint_clean(project.path)
    record_property(LINTED, True)


# Alembic draws a revision id at random; typos reads one misspelling in each of these.
UNLUCKY_REVISIONS = ("6dbe1969d9d8", "00db90d5f8ba", "00ded0b6996f")
MIGRATION = '''"""{message}.

Revision ID: {revision}
Revises: {revises}
"""

revision: str = "{revision}"
down_revision: str | None = "{revises}"
'''


def test_typos_skips_revision_ids_but_not_the_words_around_them(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/234: a migration passes as generated,
    whatever its id; a misspelled message is still caught in its text and in its file name."""

    def typos(*options: str) -> str:
        argv = ["typos", *options, "--format=brief", str(versions.relative_to(out))]
        done = subprocess.run(argv, cwd=out, capture_output=True, text=True, check=False)
        assert done.returncode in {0, 2}, done.stderr  # 2: misspellings found
        return done.stdout + done.stderr

    out = render(tmp_path / "demo-proj", stacks=["python", "db"])
    versions = out / "python" / "src" / "demo_proj" / "migrations" / "versions"
    own_word = "separate".replace("para", "pera")  # a misspelling only the project's pattern covers
    (versions / "own_word.py").write_text(f'"""A {own_word} note."""\n')
    assert f"`{own_word}` should be" in typos("--config=typos.base.toml")
    with (out / "_typos.toml").open("a") as own:  # a project's own patterns add to the template's
        own.write(f'\n[default]\nextend-ignore-re = ["{own_word}"]\n')
    for revision, revises in itertools.pairwise((*UNLUCKY_REVISIONS, UNLUCKY_REVISIONS[0])):
        text = MIGRATION.format(message="add notes", revision=revision, revises=revises)
        (versions / f"{revision}_add_notes.py").write_text(text)

    bare = typos("--isolated")  # no config: the ids are ones typos rejects, in names and in text
    assert bare.count("should be") == len(UNLUCKY_REVISIONS) * 5 + 1, bare  # and own_word
    assert typos("--config=typos.base.toml") == ""

    wrong = "receive".replace("ei", "ie")
    revision = UNLUCKY_REVISIONS[0]
    text = MIGRATION.format(message=f"{wrong} notes", revision=revision, revises=revision)
    (versions / f"{revision}_{wrong}_notes.py").write_text(text)
    found = typos("--config=typos.base.toml")
    assert found.count("should be") == found.count(f"`{wrong}` should be") == 2, found


def test_typos_accepts_unparented_and_still_finds_misspellings(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/265"""
    out = render(tmp_path / "p", stacks=[])
    wrong = "receive".replace("ei", "ie")
    (out / "words.md").write_text(f"unparented Unparented issue-unparented is_unparented {wrong}\n")

    def typos(option: str) -> list[str]:
        argv = ["typos", option, "--format=brief", "words.md"]
        done = subprocess.run(argv, cwd=out, capture_output=True, text=True, check=False)
        assert done.returncode == 2, done.stderr  # misspellings found
        return re.findall(r"`(\w+)` should be", done.stdout)

    words = ["unparented", "Unparented", "unparented", "unparented", wrong]
    assert typos("--isolated") == words
    assert typos("--config=typos.base.toml") == [wrong]


GH_STUB = """#!/bin/sh
# gh as the gate's token sees it: every `gh api .../pulls` answers with the one open PR.
cat "$GH_STUB_PULLS"
"""


def test_the_fragments_gate_finds_ci_s_pull_request_through_gh(tmp_path: Path) -> None:
    """D145: CI's core job runs `make check-core` in the devcontainer, detached at the PR's merge
    commit, with CI=true and no GITHUB_EVENT_PATH. dk then asks gh (in the dev image) for the open
    PR whose head is the merge's second parent, and applies its branch and labels."""
    out = render(tmp_path / "demo-proj", kind="library")
    commit(out, "copier copy")
    git(out, "remote", "add", "origin", "https://github.com/o/demo-proj.git")
    git(out, "update-ref", "refs/remotes/origin/main", "HEAD")
    base = git(out, "rev-parse", "HEAD").strip()
    git(out, "switch", "--quiet", "--detach")
    local = devcontainer_env(out)  # an untouched checkout of main: GitHub isn't asked
    local.pop("CI", None)
    on_main = "nothing here that isn't on origin/main"
    assert on_main in make(out, "python-fragments", env=local)
    git(out, "config", "status.showUntrackedFiles", "no")  # a new file counts all the same
    new = out / "python" / "src" / "demo_proj" / "new.py"
    new.touch()
    assert on_main not in make(out, "python-fragments", check=False, env=local)
    new.unlink()
    git(out, "switch", "--quiet", "-c", "feat/faster")
    module = out / "python" / "src" / "demo_proj" / "__init__.py"
    module.write_text(module.read_text() + "\n# faster\n")
    head = commit(out, "a shipped change, no fragment")
    git(out, "switch", "--quiet", "--detach", base)
    git(out, "merge", "--quiet", "--no-ff", "--no-edit", head)  # Actions' refs/pull/N/merge
    env = devcontainer_env(out) | {"CI": "true"}
    env.pop("GITHUB_EVENT_PATH", None)

    # The real gh, from the dev image: dk reaches it (it fails on the made-up repo, not on gh).
    real = make(out, "python-fragments", check=False, env=env)
    assert shutil.which("gh", path=env["PATH"]), "the dev image has no gh"
    assert "gh is not installed" not in real
    assert "gh api" in real

    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "gh").write_text(GH_STUB)
    (stub / "gh").chmod(0o755)
    pulls = tmp_path / "pulls.jsonl"
    env |= {"PATH": f"{stub}{os.pathsep}{env['PATH']}", "GH_STUB_PULLS": str(pulls)}

    def pull(*labels: str) -> None:
        repo = {"full_name": "o/demo-proj"}
        found = {
            "number": 7,
            "state": "open",
            "head": {"sha": head, "ref": "feat/faster", "repo": repo},
            "base": {"sha": base, "repo": repo},
            "labels": [{"name": name} for name in labels],
        }
        pulls.write_text(json.dumps(found) + "\n")

    pull()
    assert "without a fragment" in make(out, "python-fragments", check=False, env=env)
    pull("no-changelog")
    assert "changelog fragments: ok" in make(out, "python-fragments", env=env)


valid_names = st.from_regex(r"[a-z][a-z0-9]{1,8}(-[a-z0-9]{1,8}){0,3}", fullmatch=True)


@settings(max_examples=8, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(name=valid_names, kind=st.sampled_from(["app", "library"]))
def test_any_valid_name_renders_a_consistent_project(name: str, kind: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / name, project_name=name, kind=kind)
        package = name.replace("-", "_")
        cfg = tomllib.loads((out / "python" / "pyproject.toml").read_text())
        assert cfg["project"]["name"] == name
        assert (out / "python" / "src" / package / "__init__.py").is_file()
        stored = answers(out)
        assert (stored["project_name"], stored["kind"], stored["stacks"]) == (
            name,
            kind,
            ["python"],
        )


invalid_names = st.from_regex(r"([A-Z_0-9].*|.*[A-Z_ ].*|[a-z])", fullmatch=True).filter(
    lambda s: s.strip() == s
)


@settings(max_examples=8, deadline=None)
@given(name=invalid_names)
def test_invalid_project_names_are_refused(name: str) -> None:
    with tempfile.TemporaryDirectory() as tmp, pytest.raises(ValueError, match="kebab-case"):
        render(Path(tmp) / "p", project_name=name)


def test_an_app_must_serve_rest_or_mcp(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="rest, mcp or both"):
        render(tmp_path / "p", interfaces=["cli"])
    render(tmp_path / "q", interfaces=["mcp", "cli"])  # the near miss


def test_the_worker_interface_needs_the_db_stack(tmp_path: Path) -> None:
    """OD-5: procrastinate's queue is Postgres."""
    with pytest.raises(ValueError, match="worker needs the db stack"):
        render(tmp_path / "p", interfaces=["rest", "worker"])
    render(tmp_path / "q", interfaces=["rest", "worker"], stacks=["python", "db"])


def test_env_py_can_retire_every_example_revision() -> None:
    """D190: env.py takes the example out of a database by its revision and its table's columns. A
    second example revision, or another column, has to be added there."""
    (migrations,) = (TEMPLATE / "template" / "python").glob("src/*/migrations")
    (example,) = (migrations / "versions").glob("hello_*.py")
    revision = example.read_text()
    env = (migrations / "env.py.jinja").read_text()
    assert re.findall(r'^EXAMPLE = "(\w+)"', env, re.MULTILINE) == re.findall(
        r'^revision: str = "(\w+)"', revision, re.MULTILINE
    )
    (columns,) = re.findall(r"^EXAMPLE_COLUMNS = (.+)$", env, re.MULTILINE)
    assert ast.literal_eval(columns) == set(re.findall(r'sa\.Column\("(\w+)"', revision))
    assert re.findall(r'^TABLE = "(\w+)"', env, re.MULTILINE) == re.findall(
        r'op\.create_table\(\s*"(\w+)"', revision
    )


# The seeds every repo has; they describe only the core and link the layer docs index (D150).
CORE_SEEDS = ("README.md", "AGENTS.md", "REPO.md")


def test_the_core_seeds_carry_no_layer_conditionals() -> None:
    """#143 (D150): README.md and AGENTS.md are the same in every repo; the layers' prose lives in
    their docs. (REPO.md's conditionals are `dk docs index`'s generated blocks.)"""
    for seed in ("README.md.jinja", "AGENTS.md.jinja"):
        assert "{%" not in (TEMPLATE / "template" / seed).read_text(), seed


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_the_layer_docs_index_lists_the_layers_present(project: Project) -> None:
    """#143 (D150): docs/template/README.md links the core's doc and each present layer's, and no
    other; README.md, AGENTS.md and REPO.md link it, the first two name no layer; links resolve."""
    assert (
        "https://github.com/code-is-magic/template-core" in (project.path / "README.md").read_text()
    )
    assert (
        "gh:code-is-magic/template-core"
        in (project.path / "docs/template/lifecycles.md").read_text()
    )
    docs = project.path / "docs" / "template"
    stacks = answers(project.path)["stacks"]
    assert isinstance(stacks, list)
    linked = assert_links_resolve(docs / "README.md")
    assert set(linked) == {"core.md", "lifecycles.md", *(f"{name}.md" for name in stacks)}
    for name in layers():
        assert (docs / f"{name}.md").exists() is (name in stacks), name
    for doc in sorted(docs.glob("*.md")):
        assert_links_resolve(doc)
    for seed in CORE_SEEDS:
        assert "docs/template/README.md" in assert_links_resolve(project.path / seed), seed
    for seed in ("README.md", "AGENTS.md"):  # P4, P6: no prose about a layer the repo lacks
        text = (project.path / seed).read_text()
        named = [name for name in layers() if re.search(rf"\b{name}\b", text)]
        assert not named, f"{seed} names layers {named}"


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_agents_md_says_how_to_tell_and_report_template_friction(project: Project) -> None:
    """#40: an agent in any generated repo knows the signals, the rule and the reporting skill."""
    agents = (project.path / "AGENTS.md").read_text()
    for fragment in (
        "Is it the template's problem?",
        "make template-why FILE=",
        "template-friction",
    ):
        assert fragment in agents, fragment
    skill = project.path / ".claude" / "skills" / "template-friction" / "SKILL.md"
    assert "Never hand-edit an owned file" in skill.read_text()


def test_a_repo_in_another_account_names_its_own_owner(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/IaaC/issues/934: `repo_owner` and `codeowners` say where the
    repo lives and who owns its code; the shared workflows stay with the fleet's owner."""
    out = render(
        tmp_path / "p",
        stacks=["python"],
        kind="library",
        repo_owner="some-org",
        codeowners="@some-org/maintainers",
    )
    assert (out / ".github" / "CODEOWNERS").read_text().splitlines()[1:] == [
        "* @some-org/maintainers",
        "/python/ @some-org/maintainers",
    ]
    assert 'owner: "@some-org/maintainers"' in (out / "REPO.md").read_text()
    assert (
        'repo_url = "https://github.com/some-org/' in (out / "python" / "zensical.toml").read_text()
    )
    core = (out / ".github" / "workflows" / "core.yml").read_text()
    assert f"uses: {const('shared_owner')}/{const('workflows_repo')}/" in core
    # Unanswered, the code owner of a repo outside the fleet owner's account is its team.
    team = render(tmp_path / "q", stacks=["python"], kind="library", repo_owner="some-org")
    assert (team / ".github" / "CODEOWNERS").read_text().splitlines()[
        1
    ] == "* @some-org/maintainers"


@pytest.mark.parametrize("owner", ["Richard-Lynch", "code-is-magic"])
def test_shared_sources_do_not_change_project_ownership(tmp_path: Path, owner: str) -> None:
    """D232: one trusted source for both owners, with their separate CODEOWNERS."""
    org, home = str(const("shared_owner")), str(const("github_owner"))
    assert org == "code-is-magic"
    ref = f"{const('workflows_sha')} # {const('workflows_ref')}"
    web_ref = f"{const('workflows_web_sha')} # {const('workflows_web_ref')}"
    out = render(tmp_path / "p", stacks=["python", "web"], repo_owner=owner)
    workflows = out / ".github" / "workflows"
    used = {
        line.split("uses: ")[1].split("/.github/")[0] + "@" + line.rsplit("@", 1)[1]
        for path in workflows.glob("*.yml")
        for line in path.read_text().splitlines()
        if "uses: " in line and "/.github/" in line
    }
    assert used == {f"{org}/{const('workflows_repo')}@{ref}", f"{org}/workflows-web@{web_ref}"}
    guards = (workflows / "runner-guards.yml").read_text()
    assert f'["{org}/{const("workflows_repo")}", "{org}/workflows-web"]' in guards
    renovate = read_json5(out / "renovate.json5")
    assert renovate["extends"] == [f"github>{org}/{const('renovate_repo')}:project.json5"]
    zizmor = load(out / "zizmor.yml")
    assert isinstance(zizmor, dict)
    policies = zizmor["rules"]["unpinned-uses"]["config"]["policies"]
    assert policies == {"*": "hash-pin"}
    codeowners = out / ".github" / "CODEOWNERS"
    expected = f"@{org}/maintainers" if owner == org else f"@{home}"
    assert codeowners.read_text().splitlines()[1] == f"* {expected}"
    # The only remaining references to the personal account are links.
    left = [
        line
        for path in (
            *workflows.glob("*.yml"),
            out / "renovate.json5",
            out / "zizmor.yml",
        )
        for line in path.read_text().splitlines()
        if home in line and f"github.com/{home}/" not in line
    ]
    assert left == []
    stored = set(answers(out))
    assert "repo_owner" in stored
    constants = {"workflows_ref", "workflows_sha", "workflows_web_ref", "workflows_web_sha"}
    assert not stored & {"org_owner", "shared_owner", *constants}


def test_a_pull_request_cannot_change_its_disclosure_gate(tmp_path: Path) -> None:
    """D198: the required check comes from main (`pull_request_target`), checks out main alone, and
    gives the pull request's commit to main's gate as an argument. It holds nothing worth taking."""
    out = render(tmp_path / "p", stacks=["ansible"])
    workflow = load(out / ".github" / "workflows" / "ansible-disclose.yml")
    assert isinstance(workflow, dict)
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    types = ["opened", "synchronize", "reopened", "edited"]
    assert triggers == {
        "pull_request_target": {"branches": ["main"], "types": types},
        "push": {"branches": ["main"]},
    }
    assert workflow["permissions"] == {"contents": "read"}
    (job,) = workflow["jobs"].values()
    declared = read_json5(out / ".github" / "rulesets" / "ci-ansible.json")
    assert f'"context": "{job["name"]}"' in json.dumps(declared)
    assert job["runs-on"] == "ubuntu-latest"
    assert job["permissions"] == {"contents": "read"}
    text = json.dumps(job)
    for never in ("secrets.", "github.token", "GH_TOKEN", "git checkout", "git merge"):
        assert never not in text
    (checkout,) = [s for s in job["steps"] if "checkout" in s.get("uses", "")]
    assert checkout["with"] == {
        "ref": "refs/heads/main",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    assert all(FULL_SHA.fullmatch(s["uses"]) for s in job["steps"] if "uses" in s)
    # what is fetched, and what is read, is the pull request's head: `github.sha` is main's there
    head = "${{ github.event.pull_request.head.sha || github.sha }}"
    fetch, gate = (s for s in job["steps"] if "HEAD_SHA" in s.get("env", {}))
    assert (fetch["env"]["HEAD_SHA"], gate["env"]["HEAD_SHA"]) == (head, head)
    assert fetch["run"].endswith('origin "$HEAD_SHA"')
    assert gate["run"].rstrip().endswith('disclose --commit "$HEAD_SHA"')
    assert all("${{" not in s["run"] for s in job["steps"] if "run" in s)  # no injection
    # the scanner is the devcontainer's: the step finds the pin in the Dockerfile
    (pin,) = [s["run"] for s in job["steps"] if "docker cp" in s.get("run", "")]
    found = subprocess.run(
        ["bash", "-ec", pin.split("container=")[0] + 'echo "$image"'],
        cwd=out,
        capture_output=True,
        text=True,
        check=True,
    )
    assert re.fullmatch(r"ghcr\.io/gitleaks/gitleaks:v[\d.]+@sha256:[0-9a-f]{64}\n", found.stdout)


def test_the_disclosure_gate_reads_a_commit_it_never_checks_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D198: on main, `disclose --commit <pull request's head>` reads what that adds to main,
    with the exemptions main has now: not its own, nor older ones it branched from."""
    out = render(tmp_path / "p", stacks=["ansible"])
    allow = out / ".disclose-allow"
    allow.write_text("op-ref * long gone from main\n")
    base = commit(out)
    git(out, "checkout", "--quiet", "-b", "pr")
    allow.write_text("op-ref * the pull request's own\n")
    head = commit(out)
    git(out, "checkout", "--quiet", "main")
    allow.write_text("op-ref notes.txt main has it now\n")
    now = commit(out)
    git(out, "update-ref", "refs/remotes/origin/main", "main")
    git(out, "tag", "origin/main", head)  # a tag wins over a remote branch's short name
    source = out / "ansible" / "collection.py"
    collection = types.ModuleType("collection")
    collection.__file__ = str(source)
    exec(compile(source.read_text(), str(source), "exec"), collection.__dict__)  # ruff: ignore[exec-builtin] the template's own script
    calls: list[tuple[dict[str, str], str]] = []

    def ran(*argv: str, **_: object) -> None:
        options = {a: b for a, b in itertools.pairwise(argv) if a.startswith("--")}
        calls.append((options, Path(options["--allow"]).read_text()))

    monkeypatch.setattr(collection, "run", ran)
    for commit_, since, exemptions in (
        (head, base, "main has it now"),  # a pull request
        (now, base, "long gone from main"),  # the push to main: as main had it before
    ):
        monkeypatch.setattr(
            "sys.argv", ["collection.py", str(out), "disclose", "--commit", commit_]
        )
        assert collection.main() == 0
        options, allowed = calls.pop()
        assert (options["--sha"], options["--since"]) == (commit_, since)
        assert exemptions in allowed
        assert "pull request" not in allowed
    monkeypatch.setattr("sys.argv", ["collection.py", str(out), "disclose", "--commit", "0" * 40])
    assert collection.main() == 1  # a commit that isn't there is no pass
    assert calls == []


def test_a_repos_admins_and_release_app_may_bypass_its_rulesets(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/408: the rules of a repo adopted from
    ansible-devkit are answers, so `make repo-apply` declares them, bypass actors included."""
    admins = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    app = {"actor_id": 1234, "actor_type": "Integration", "bypass_mode": "always"}

    def rulesets(out: Path) -> dict[str, dict[str, object]]:
        found = (out / ".github" / "rulesets").glob("*.json")
        return {p.stem: json.loads(p.read_text()) for p in found}

    plain = rulesets(render(tmp_path / "plain", stacks=["ansible"]))
    assert set(plain) == {"main", "tags", "ci-ansible"}
    assert all(one["bypass_actors"] == [] for one in plain.values())

    out = render(tmp_path / "own", stacks=["ansible"], release_app_id=1234, admin_bypass=True)
    own = rulesets(out)
    creation = own.pop("release-tag-creation")
    assert (creation["target"], creation["enforcement"]) == ("tag", "active")
    assert creation["rules"] == [{"type": "creation"}]
    assert creation["bypass_actors"] == [admins, app]
    assert creation["conditions"] == plain["tags"]["conditions"]  # the tags that `tags` protects
    assert own == {name: one | {"bypass_actors": [admins]} for name, one in plain.items()}
    # beside a python library, release.yml's own token creates the library's `v*` tags
    both = render(tmp_path / "both", stacks=["ansible", "python"], kind="library", release_app_id=1)
    assert rulesets(both)["release-tag-creation"]["conditions"] == {
        "ref_name": {"include": ["refs/tags/ansible-v*"], "exclude": []}
    }
    # https://github.com/Richard-Lynch/template-core/issues/437: without the answer, the App alone
    alone = rulesets(render(tmp_path / "alone", stacks=["ansible"], release_app_id=1234))
    assert alone == plain | {"release-tag-creation": creation | {"bypass_actors": [app]}}
    git(out, "init", "--quiet")
    assert_docs_check(out)


def asks(rules: list[str], command: str) -> bool:
    """Whether one of the ``Bash(...)`` rules matches, as Claude Code documents it: `*` is any text,
    and a rule whose one `*` is a trailing ` *` matches the bare command too.
    https://code.claude.com/docs/en/permissions#wildcard-patterns"""
    for rule in rules:
        pattern = rule.removeprefix("Bash(").removesuffix(")")
        if pattern.count("*") == 1 and command == pattern.removesuffix(" *"):
            return True
        if re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), command, re.DOTALL):
            return True
    return False


def test_a_repo_puts_its_own_make_targets_behind_a_prompt(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/425: `ask` outranks `make:*`, which
    stays. The forms that no rule can catch are in docs/template/core.md."""
    out = render(tmp_path / "p", stacks=[], ask_targets=["deploy", "org-apply"])
    permissions = json.loads((out / ".claude" / "settings.json").read_text())["permissions"]
    assert "Bash(make:*)" in permissions["allow"]
    rules = permissions["ask"]
    for command in (
        "make deploy",
        "make deploy ARGS=--check",
        "make check deploy",
        "make -C sub deploy ARGS=x",
        "make ARGS=x org-apply",
    ):
        assert asks(rules, command), command
    for command in ("make", "make check", "make deploy-status", "make redeploy", "make -n check"):
        assert not asks(rules, command), command
    assert_answers(out, ask_targets=["deploy", "org-apply"])


@pytest.mark.parametrize("bad", ["deploy", ["two words"], ["*"], ["x)"], {"deploy": True}], ids=str)
def test_an_ask_target_is_a_target_name(tmp_path: Path, bad: object) -> None:
    with pytest.raises(ValueError, match="a list of make target names"):
        render(tmp_path / "p", stacks=[], ask_targets=bad)


def leaks(out: Path, path: str, line: str) -> tuple[bool, bool]:
    """Whether the commit hook and the gate each refuse ``line`` in ``path``: real gitleaks."""
    (out / path).parent.mkdir(parents=True, exist_ok=True)
    (out / path).write_text(line + "\n")
    git(out, "add", path)
    argv = ["prek", "run", "gitleaks"]
    env = devcontainer_env(out)
    hook = subprocess.run(argv, cwd=out, env=env, capture_output=True, text=True, check=False)
    commit(out, "data")
    gate = make(out, "check-core", "--assume-old=lint-core", check=False)
    git(out, "reset", "--hard", "--quiet", "HEAD~")
    if hook.returncode:  # it found something, rather than failed to run
        assert "leaks found: " in hook.stdout + hook.stderr
    assert "leaks found: " in gate or "no leaks found" in gate
    return hook.returncode != 0, "leaks found: " in gate


def test_the_documented_gitleaks_exemption_is_as_narrow_as_it_says(tmp_path: Path) -> None:
    """The .gitleaks.toml that core.md shows, in the hook and in the gate; the template ships none.
    https://github.com/Richard-Lynch/template-core/issues/432"""
    assert not list((TEMPLATE / "template").rglob("*gitleaks*"))
    out = render(tmp_path / "p", stacks=[])
    commit(out, "copier copy")
    listed = "path/to/citations.json"
    made_up = "brannock1995-absorbed-ratio-hold10"
    citation = f'"key": "{made_up}"'
    assert leaks(out, listed, citation) == (True, True)  # what the exemption is for
    words = "winter2024-purple-monkey-dishwasher"
    for name in ("password", "secret", "token", "api_key", "passwd"):  # no exemption of our own
        line = f'{name} = "{words}"'
        argv = ["gitleaks", "stdin", "--no-banner", "--exit-code=3"]
        stock = subprocess.run(argv, cwd=tmp_path, input=line, text=True, check=False).returncode
        assert stock in {0, 3}
        assert leaks(out, "settings.py", line) == (stock == 3, stock == 3), name

    docs = (out / "docs" / "template" / "core.md").read_text()
    section = docs.partition("\n## The secret scan\n")[2]
    (snippet,) = re.findall(r"```toml\n(.*?)```", section, re.DOTALL)
    (out / ".gitleaks.toml").write_text(snippet)
    commit(out, "our exemption")
    assert leaks(out, listed, citation) == (False, False)

    # Made here, so that no scan of this repo finds one; the same in every run.
    pick = random.Random(432)  # ruff: ignore[suspicious-non-cryptographic-random-usage] fakes
    mixed = string.ascii_letters + string.digits
    key, token = "".join(pick.choices(mixed, k=40)), "".join(pick.choices(mixed, k=36))
    base36 = "".join(pick.choices(string.ascii_lowercase + string.digits, k=24))
    planted = {
        "a random key": (listed, f'"key": "{key}"'),
        "a random key after a citation": (listed, f'"key": "brannock1995-ratio-{key}"'),
        "base36 after a citation": (listed, f'"key": "brannock1995-ratio-{base36}"'),
        "a GitHub token": (listed, f'"key": "ghp_{token}"'),
        "an api_key in another file": ("settings.py", f'api_key = "{key}"'),
        "a citation in a file not listed": ("path/to/other.json", citation),
        "a citation in the same name elsewhere": ("elsewhere/citations.json", citation),
        "a citation in the same path further down": (f"elsewhere/{listed}", citation),
    }
    found = {what: leaks(out, *where) for what, where in planted.items()}
    assert found == dict.fromkeys(planted, (True, True)), "(hook, gate) that reported it"


HOSTILE = (
    "x; touch pwned",
    "$(touch pwned)",
    "$(shell touch pwned)",
    "`touch pwned`",
    "'; touch pwned; '",
    '"; touch pwned; "',
    "x\ntouch pwned",
    "--delete-ruleset 'a name with spaces'",
)
# Each target that runs on the host with a value from the command line, and what it reads.
HOST_VALUES = {
    "bootstrap": "ARGS", "bootstrap-local": "ARGS", "bootstrap-public": "ARGS",
    "repo-apply": "ARGS", "release-pr": "ARGS", "release-pr-dry-run": "ARGS",
    "friction": "FILE", "friction-dry-run": "FILE",
    "deploy": "UNIT", "play": "EXTRA", "check": "ARGS",
}  # fmt: skip


@pytest.mark.parametrize("target", HOST_VALUES)
def test_a_value_on_the_command_line_runs_nothing_on_the_host(tmp_path: Path, target: str) -> None:
    """Neither make nor the recipe's shell expands it. python3 and uv are stand-ins that write down
    what they got: nothing here reaches Docker, GitHub or a host."""
    out = render(tmp_path / "p", stacks=["python", "deploy"], kind="library")
    stubs, said = tmp_path / "bin", tmp_path / "said.json"
    stubs.mkdir()
    note = "json.dump([sys.argv[1:], dict(os.environ)], open(os.environ['SAID'], 'w'))"
    for name in ("python3", "uv"):
        (stubs / name).write_text(f"#!{sys.executable}\nimport json, os, sys\n{note}\n")
        (stubs / name).chmod(0o755)
    env = {"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path), "SAID": str(said)}
    name = HOST_VALUES[target]
    for value in HOSTILE:
        argv = ["make", target, f"{name}={value}"]
        done = subprocess.run(argv, cwd=out, env=env, capture_output=True, check=False)
        if target == "check" and "\n" in value:  # the bridge can't quote one: an error, and no run
            assert done.returncode != 0
            assert not said.exists()
            assert not (out / "pwned").exists()
            continue
        assert done.returncode == 0, done.stderr
        got, seen = json.loads(said.read_text())
        said.unlink()
        assert not (out / "pwned").exists(), value
        if target == "check":  # sent on to the devcontainer's make
            assert got == ["tools/dev.py", "run", "make", "check", f"ARGS={value}"]
        else:
            assert seen[name] == value


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_help_has_no_fixed_mode_args(project: Project) -> None:
    """Help uses named targets for flags with no value, in both kinds of checkout."""
    for root in (Path(__file__).resolve().parents[1], project.path):
        lines = make(root, "help")
        # dk help consumes the makefiles' ## lines; inspect those lines directly too.
        assert "bootstrap-local" in lines
        assert not re.search(r"ARGS=[\"']?--[\w-]+(?=[\]\"'|]|$)", lines)
        for path in [root / "Makefile", *root.glob("make/*.mk"), *root.glob("*/stack.mk")]:
            for line in path.read_text().splitlines():
                if "##" in line:
                    assert not re.search(r"ARGS=[\"']?--[\w-]+(?=[\]\"'|]|$)", line), (path, line)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_mode_targets_in_rendered_project(project: Project) -> None:
    """Modes use the same command as their plain target and pass through extra arguments."""
    if project.app:
        output = make(
            project.path, "--dry-run", "module-remove-keep-code", "NAME=notes", "ARGS=--extra"
        )
        assert 'dk module remove "$MODULE_NAME" --keep-code --extra' in output
    if project.library:
        output = make(project.path, "--dry-run", "release-pr-dry-run", "ARGS=--extra")
        assert "tools/dev.py --with-args" in output
        assert 'dk release pr --lock "uv lock --directory python" --dry-run' in output
