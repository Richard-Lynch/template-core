"""Fast checks on rendered projects: no docker, no network.

Each combination of answers is rendered once per test; `Answers` resolves the copier defaults the
same way copier does, so every expectation reads from one place.
"""

import os
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

import json5
import pytest
import yaml
from copier import run_copy, run_update
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.conftest import TEMPLATE, git, load_yaml, render

COPIER = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
FEATURES = ("http", "cli", "data")
FEATURE_DEPS = {"http": {"httpx2"}, "cli": {"typer"}, "data": {"duckdb", "polars", "pyarrow"}}
APP_DEPS = {"fastapi", "fastmcp", "logfire", "mcp", "pydantic", "pydantic-settings", "starlette"}
APP_DEPS |= {"structlog", "uvicorn"}


def const(name: str) -> object:
    return COPIER[name]["default"]


@dataclass(frozen=True)
class Answers:
    """The answers a render used, with copier's defaults filled in."""

    kind: str = "app"
    project_name: str = "demo-proj"
    package_name: str | None = None
    has_docs: bool | None = None
    features: tuple[str, ...] = FEATURES

    @property
    def app(self) -> bool:
        return self.kind == "app"

    @property
    def package(self) -> str:
        return self.package_name or self.project_name.replace("-", "_")

    @property
    def docs(self) -> bool:
        return (not self.app) if self.has_docs is None else self.has_docs

    def data(self) -> dict[str, object]:
        given_answers: dict[str, object] = {"kind": self.kind, "project_name": self.project_name}
        given_answers["features"] = list(self.features)
        if self.package_name is not None:
            given_answers["package_name"] = self.package_name
        if self.has_docs is not None:
            given_answers["has_docs"] = self.has_docs
        return given_answers


COMBOS = [
    pytest.param(Answers(), id="app"),
    pytest.param(Answers(has_docs=True), id="app-docs"),
    pytest.param(Answers(features=()), id="app-bare"),
    pytest.param(Answers(package_name="a_quite_long_package_name_for_wrapping"), id="app-longname"),
    pytest.param(Answers(kind="library"), id="library"),
    pytest.param(Answers(kind="library", has_docs=False, features=()), id="library-bare"),
]

type Project = tuple[Path, Answers]


@pytest.fixture(params=COMBOS)
def project(request: pytest.FixtureRequest, tmp_path: Path) -> Project:
    answers: Answers = request.param
    return render(tmp_path / answers.project_name, answers.data()), answers


def read_json5(path: Path) -> dict[str, object]:
    loaded = json5.loads(path.read_text())
    assert isinstance(loaded, dict)
    return loaded


def test_renders_cleanly(project: Project) -> None:
    """No Jinja survives, and every structured file parses."""
    out, _ = project
    for path in out.rglob("*"):
        assert "{%" not in path.name, path
        assert "{{" not in path.name, path
        if not path.is_file():
            continue
        text = path.read_text()
        assert "{%" not in text, path
        # GitHub expressions are ${{ }}: they must survive.
        if path.suffix != ".yml":
            assert "{{" not in text, path
        match path.suffix:
            case ".toml":
                tomllib.loads(text)
            case ".json" | ".json5":
                json5.loads(text)
            case ".yml" | ".yaml":
                yaml.safe_load(text)


def test_pyproject(project: Project) -> None:
    out, answers = project
    cfg = tomllib.loads((out / "pyproject.toml").read_text())
    pythons = const("library_pythons")
    assert isinstance(pythons, list)
    assert cfg["project"]["name"] == answers.project_name
    assert cfg["tool"]["uv"]["build-backend"]["module-name"] == answers.package
    deps = {re.split(r"[<>=@ ]", dep)[0] for dep in cfg["project"]["dependencies"]}
    expected = (APP_DEPS if answers.app else set()).union(
        *(FEATURE_DEPS[f] for f in answers.features)
    )
    assert deps == expected
    assert cfg["project"]["dependencies"] == sorted(cfg["project"]["dependencies"])
    scripts = cfg["project"].get("scripts", {})
    assert scripts == (
        {answers.project_name: f"{answers.package}.cli:app"} if "cli" in answers.features else {}
    )
    if answers.app:
        assert cfg["project"]["requires-python"] == "==3.14.*"
        assert (out / ".python-version").read_text().strip() == "3.14"
    else:
        assert cfg["project"]["requires-python"] == f">={pythons[0]}"
        assert (out / ".python-version").read_text().strip() == const("library_dev_python")
        assert f"Programming Language :: Python :: {pythons[-1]}" in cfg["project"]["classifiers"]
    assert ("docs" in cfg["dependency-groups"]) is answers.docs


def test_renovate_presets_name_their_json5_file(project: Project) -> None:
    """Renovate reads `github>o/r` as default.json and `:x` as x.json: the presets are .json5."""
    out, _ = project
    for path in (out / "renovate.json5", TEMPLATE / "renovate.json5"):
        extends = read_json5(path)["extends"]
        assert isinstance(extends, list)
        for preset in extends:
            assert re.fullmatch(r"github>[\w.-]+/[\w.-]+:[\w-]+\.json5", preset), (path, preset)


def test_fleet_constants(project: Project) -> None:
    """D2: one cooldown value in both places. D22: constants are never stored as answers."""
    out, _ = project
    uv = tomllib.loads((out / "pyproject.toml").read_text())["tool"]["uv"]["exclude-newer"]
    assert uv == read_json5(out / "renovate.json5")["minimumReleaseAge"]
    assert uv == f"{const('cooldown_days')} days"
    stored = load_yaml(out / ".copier-answers.yml")
    assert isinstance(stored, dict)
    constants = [
        name
        for name, spec in COPIER.items()
        if isinstance(spec, dict) and spec.get("when") is False
    ]
    assert constants
    assert not set(constants) & set(stored)


def test_expected_files(project: Project) -> None:
    out, answers = project
    pkg = f"src/{answers.package}"
    library = not answers.app
    expected = {
        "Makefile": True,
        "make/bridge.mk": True,
        "project.mk": True,
        "tools/make_help.py": True,
        "zensical.toml": answers.docs,
        ".github/workflows/docs.yml": answers.docs,
        ".github/workflows/release.yml": library,
        "CHANGELOG.md": library,
        "tools/release.py": library,
        "tools/api_check.py": library,
        "tools/smoke.py": answers.app,
        "tools/mcp_stdio.py": answers.app,
        ".mcp.json": answers.app,
        f"{pkg}/main.py": answers.app,
        f"{pkg}/observability.py": answers.app,
        f"{pkg}/clock.py": answers.app,
        f"{pkg}/module.py": answers.app,
        f"{pkg}/registry.py": answers.app,
        f"{pkg}/modules/hello/module.py": answers.app,
        "tests/modules/hello/test_mcp.py": answers.app,
        "tools/module.py": answers.app,
        "scaffold/module/copier.yml": answers.app,
        f"{pkg}/http.py": "http" in answers.features,
        f"{pkg}/cli.py": "cli" in answers.features,
        f"{pkg}/data.py": "data" in answers.features,
        "tests/test_http.py": "http" in answers.features,
        "tests/test_cli.py": "cli" in answers.features,
        "tests/test_data.py": "data" in answers.features,
        # always
        "tools/dev.py": True,
        "tools/repo.py": True,
        ".githooks/pre-commit": True,
        ".githooks/pre-push": True,
        ".github/rulesets/main.json": True,
        ".github/rulesets/tags.json": True,
        ".github/repo-settings.json": True,
        ".hadolint.yaml": True,
    }
    wrong = {path: want for path, want in expected.items() if (out / path).exists() is not want}
    assert not wrong, f"exists != expected for {wrong}"
    for hook in (".githooks/pre-commit", ".githooks/pre-push"):
        assert os.access(out / hook, os.X_OK), hook


def make(out: Path, *argv: str) -> str:
    """Run make in a rendered project as the devcontainer does (IN_DEVCONTAINER=1: run here)."""
    env = os.environ | {
        "IN_DEVCONTAINER": "1",
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
    }
    result = subprocess.run(
        ["make", *argv], cwd=out, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_make_is_the_one_entrypoint(project: Project) -> None:
    """`make help` lists the targets; the gate's kind-specific part names real targets (D63)."""
    out, answers = project
    listed = {line.split()[0] for line in make(out, "help").splitlines()[2:] if line.strip()}
    want = {"up", "down", "clean", "urls", "repo-check", "repo-apply", "help", "setup", "ci"}
    want |= {"check", "fix"}
    want |= {"lint", "types", "test", "test-on", "add", "audit", "upgrade", "drift", "update"}
    want |= {"serve", "smoke", "module"} if answers.app else {"build", "api-check"}
    want |= {"docs", "docs-build", "docs-deploy"} if answers.docs else set()
    assert listed == want
    extra = ["docs-build"] if answers.docs else []
    extra += [] if answers.app else ["api-check"]
    dry_run = make(out, "--dry-run", "check-extra")
    for target, command in (("docs-build", "zensical build"), ("api-check", "tools/api_check.py")):
        assert (command in dry_run) is (target in extra), target


def test_workflows(project: Project) -> None:
    out, answers = project
    ci = load_yaml(out / ".github" / "workflows" / "ci.yml")
    assert isinstance(ci, dict)
    job = ci["jobs"]["python"]
    owner, repo, ref = const("github_owner"), const("workflows_repo"), const("workflows_ref")
    assert job["uses"] == f"{owner}/{repo}/.github/workflows/python.yml@{ref}"
    assert job["permissions"] == {"contents": "read", "packages": "write"}
    if answers.app:
        assert job["with"] == {"smoke": True}
    else:
        assert json5.loads(job["with"]["python-versions"]) == const("library_pythons")
        assert job["with"]["fetch-depth"] == 0


def test_required_checks_match_the_jobs(project: Project) -> None:
    """The main ruleset requires exactly the checks the reusable workflow reports for this kind."""
    out, answers = project
    main = read_json5(out / ".github" / "rulesets" / "main.json")
    rule_list = main["rules"]
    assert isinstance(rule_list, list)
    rules = {rule["type"]: rule for rule in rule_list}
    contexts = [
        c["context"]
        for c in rules["required_status_checks"]["parameters"]["required_status_checks"]
    ]
    want = ["python / make check (devcontainer)", "python / make audit (devcontainer)"]
    if answers.app:
        want.append("python / make smoke (devcontainer)")
    else:
        pythons = const("library_pythons")
        assert isinstance(pythons, list)
        want += [f"python / make test-on {v} (devcontainer)" for v in pythons]
    assert contexts == want
    assert rules["pull_request"]["parameters"]["allowed_merge_methods"] == ["squash"]
    environments = read_json5(out / ".github" / "repo-settings.json")["environments"]
    assert environments == (
        {} if answers.app else {"testpypi": {"branches": ["main"]}, "pypi": {"branches": ["main"]}}
    )


def test_devcontainer(project: Project) -> None:
    """One container per checkout: host-path mount, own venv, Docker-assigned ports (O16)."""
    out, answers = project
    dc = read_json5(out / ".devcontainer" / "devcontainer.json")
    assert dc["build"] == {"dockerfile": "../Dockerfile", "context": "..", "target": "dev"}
    assert dc["postCreateCommand"] == "make setup"
    assert dc["workspaceFolder"] == "${localWorkspaceFolder}"
    assert "target=${localWorkspaceFolder}" in str(dc["workspaceMount"])
    mounts, run_args = dc["mounts"], dc.get("runArgs", [])
    assert isinstance(mounts, list)
    assert isinstance(run_args, list)
    assert "source=venv-${devcontainerId},target=/opt/venv,type=volume" in mounts
    ports = ([8000] if answers.app else []) + ([8001] if answers.docs else [])
    published = re.findall(r"127\.0\.0\.1::(\d+)", " ".join(map(str, run_args)))
    assert [int(p) for p in published] == ports
    assert "forwardPorts" not in dc
    assert ("features" in dc) is answers.app  # docker-outside-of-docker, for `make smoke`


def test_claude_code_config(project: Project) -> None:
    """Apps register their MCP server as a git-rooted stdio bridge and pre-approve it (O16)."""
    out, answers = project
    settings_json = read_json5(out / ".claude" / "settings.json")
    permissions = settings_json["permissions"]
    assert isinstance(permissions, dict)
    assert "Bash(make:*)" in permissions["allow"]
    assert "Read(./.env)" in permissions["deny"]
    if answers.app:
        servers = read_json5(out / ".mcp.json")["mcpServers"]
        assert isinstance(servers, dict)
        assert list(servers) == settings_json["enabledMcpjsonServers"] == [answers.project_name]
        command = servers[answers.project_name]
        assert command["command"] == "sh"
        assert "$(git rev-parse --show-toplevel)/tools/mcp_stdio.py" in command["args"][1]
        assert "localhost" not in json5.dumps(command)
    else:
        assert "enabledMcpjsonServers" not in settings_json


def test_rendered_project_passes_its_own_lint(project: Project) -> None:
    """Run the rendered project's real `make lint` (its prek hooks, ast-grep rule tests, deptry).

    The checks are the project's own, read from its files: a hook added to the template is exercised
    here with no change to this test, and a tool missing from this repo's dev group fails loudly.
    Tools come from this repo's venv (UV_NO_SYNC: nothing is installed). `uv lock --check` is
    skipped, as there is no lock offline; Pyrefly, pytest and the lock run in the e2e gate.
    """
    out, _ = project
    git(out, "init", "--quiet")
    git(out, "add", "-A")
    env = os.environ | {
        "IN_DEVCONTAINER": "1",
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "SKIP": "uv-lock",
        "PREK_HOME": str(out.parent / "prek"),
    }
    result = subprocess.run(
        ["make", "lint"], cwd=out, env=env, capture_output=True, text=True, check=False
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not re.search(r"\bwarn(ing)?\b", output, re.IGNORECASE), output


valid_names = st.from_regex(r"[a-z][a-z0-9]{1,8}(-[a-z0-9]{1,8}){0,3}", fullmatch=True)
feature_sets = st.lists(st.sampled_from(FEATURES), unique=True).map(tuple)


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(name=valid_names, kind=st.sampled_from(["app", "library"]), features=feature_sets)
def test_any_valid_answers_render_a_consistent_project(
    name: str, kind: str, features: tuple[str, ...]
) -> None:
    answers = Answers(kind=kind, project_name=name, features=features)
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / name, answers.data())
        cfg = tomllib.loads((out / "pyproject.toml").read_text())
        assert cfg["project"]["name"] == name
        assert (out / "src" / answers.package / "__init__.py").is_file()
        stored = load_yaml(out / ".copier-answers.yml")
        assert isinstance(stored, dict)
        # copier stores a multiselect in the order of its choices
        in_order = [feature for feature in FEATURES if feature in features]
        assert (stored["project_name"], stored["kind"], stored["features"]) == (
            name,
            kind,
            in_order,
        )


invalid_names = st.from_regex(r"([A-Z_0-9].*|.*[A-Z_ ].*|[a-z])", fullmatch=True).filter(
    lambda s: s.strip() == s
)


@settings(max_examples=12, deadline=None)
@given(name=invalid_names)
def test_invalid_project_names_are_refused(name: str) -> None:
    with tempfile.TemporaryDirectory() as tmp, pytest.raises(ValueError, match="kebab-case"):
        render(Path(tmp) / "p", project_name=name)


def test_seeded_files_survive_update_and_owned_files_follow(tmp_path: Path) -> None:
    """F1/F2: an update rewrites owned files and leaves seeded ones alone."""
    tpl = tmp_path / "tpl"
    git(tmp_path, "clone", "--quiet", str(TEMPLATE), str(tpl))
    for tag in git(tpl, "tag", "--list").split():  # this test makes its own versions
        git(tpl, "tag", "--delete", tag)
    # The working tree may hold uncommitted template changes: test against exactly what is on disk.
    for path in TEMPLATE.joinpath("template").rglob("*"):
        if path.is_file():
            dst = tpl / path.relative_to(TEMPLATE)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(path.read_bytes())
    (tpl / "copier.yml").write_bytes((TEMPLATE / "copier.yml").read_bytes())
    git(tpl, "add", "-A")
    git(tpl, "commit", "--quiet", "--allow-empty", "-m", "v1")
    git(tpl, "tag", "v1.0.0")

    out = tmp_path / "p"
    run_copy(
        str(tpl),
        out,
        data={"project_name": "demo-proj"},
        vcs_ref="v1.0.0",
        defaults=True,
        quiet=True,
    )
    git(out, "init", "--quiet")
    readme = out / "README.md"
    readme.write_text("# mine\n")
    gitignore = out / ".gitignore"
    gitignore.write_text(gitignore.read_text() + "local-only/\n")
    git(out, "add", "-A")
    git(out, "commit", "--quiet", "-m", "init")

    shared = tpl / "template" / "make" / "bridge.mk"
    shared.write_text(shared.read_text() + "\n# v1.1 marker\n")
    git(tpl, "commit", "--quiet", "-am", "v1.1")
    git(tpl, "tag", "v1.1.0")

    run_update(out, defaults=True, overwrite=True, quiet=True)

    assert "# v1.1 marker" in (out / "make" / "bridge.mk").read_text()
    assert readme.read_text() == "# mine\n"
    assert "local-only/" in gitignore.read_text()
    assert "<<<<<<<" not in gitignore.read_text()
    stored = load_yaml(out / ".copier-answers.yml")
    assert isinstance(stored, dict)
    assert stored["_commit"] == "v1.1.0"
