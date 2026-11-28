"""Fast checks on rendered projects: no docker, no network."""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import json5
import pytest
import yaml
from copier import run_copy, run_update

from tests.conftest import TEMPLATE, git, load_yaml, render

COMBOS = [
    pytest.param({"kind": "app"}, id="app"),
    pytest.param({"kind": "app", "has_docs": True}, id="app-docs"),
    pytest.param({"kind": "library"}, id="library"),
    pytest.param({"kind": "library", "has_docs": False}, id="library-nodocs"),
    pytest.param(
        {"kind": "app", "package_name": "a_quite_long_package_name_for_wrapping"}, id="app-longname"
    ),
]
COPIER = yaml.safe_load((TEMPLATE / "copier.yml").read_text())


def const(name: str) -> object:
    return COPIER[name]["default"]


@pytest.fixture(params=COMBOS)
def project(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Path, dict[str, object]]:
    answers = request.param
    return render(tmp_path / "p", **answers), answers


def test_nothing_left_unrendered(project: tuple[Path, dict[str, object]]) -> None:
    out, _ = project
    for path in out.rglob("*"):
        assert "{%" not in path.name, path
        assert "{{" not in path.name, path
        if not path.is_file():
            continue
        text = path.read_text()
        assert "{%" not in text, path
        # just interpolates {{ var }} itself and GitHub expressions are ${{ }}: both must survive.
        if path.parent.name != "just" and path.suffix != ".yml":
            assert "{{" not in text, path


def test_pyproject_matches_kind(project: tuple[Path, dict[str, object]]) -> None:
    out, answers = project
    cfg = tomllib.loads((out / "pyproject.toml").read_text())
    assert cfg["project"]["name"] == "demo-proj"
    assert cfg["tool"]["uv"]["build-backend"]["module-name"] == answers.get(
        "package_name", "demo_proj"
    )
    pythons = const("library_pythons")
    assert isinstance(pythons, list)
    if answers["kind"] == "app":
        assert cfg["project"]["requires-python"] == "==3.14.*"
        assert (out / ".python-version").read_text().strip() == "3.14"
    else:
        assert cfg["project"]["requires-python"] == f">={pythons[0]}"
        assert (out / ".python-version").read_text().strip() == const("library_dev_python")
        assert f"Programming Language :: Python :: {pythons[-1]}" in cfg["project"]["classifiers"]


def test_cooldown_is_one_value(project: tuple[Path, dict[str, object]]) -> None:
    """D2: uv exclude-newer and Renovate minimumReleaseAge come from one constant."""
    out, _ = project
    uv = tomllib.loads((out / "pyproject.toml").read_text())["tool"]["uv"]["exclude-newer"]
    renovate = json5.loads((out / "renovate.json5").read_text())
    assert uv == renovate["minimumReleaseAge"] == f"{const('cooldown_days')} days"


def test_constants_are_not_stored_as_answers(
    project: tuple[Path, dict[str, object]],
) -> None:
    """D22: fleet constants change with the template, so they must not be sticky answers."""
    out, _ = project
    answers = load_yaml(out / ".copier-answers.yml")
    assert isinstance(answers, dict)
    for name, spec in COPIER.items():
        if isinstance(spec, dict) and spec.get("when") is False:
            assert name not in answers, name


def test_conditional_files(project: tuple[Path, dict[str, object]]) -> None:
    out, answers = project
    is_app = answers["kind"] == "app"
    has_docs = answers.get("has_docs", not is_app)
    pkg = out / "src" / str(answers.get("package_name", "demo_proj"))
    assert (out / "just" / "app.just").exists() is is_app
    assert (out / "just" / "library.just").exists() is not is_app
    assert (out / "scripts" / "smoke.py").exists() is is_app
    assert (pkg / "main.py").exists() is is_app
    assert (pkg / "observability.py").exists() is is_app
    assert (out / ".github" / "workflows" / "release.yml").exists() is not is_app
    assert (out / "zensical.toml").exists() is has_docs
    assert (out / "just" / "docs.just").exists() is has_docs


def test_justfile_imports_exist(project: tuple[Path, dict[str, object]]) -> None:
    out, _ = project
    imports = re.findall(r'^import "([^"]+)"', (out / "justfile").read_text(), flags=re.MULTILINE)
    assert imports
    for imported in imports:
        assert (out / imported).is_file(), imported


def test_ci_caller_uses_the_reusable_workflow(
    project: tuple[Path, dict[str, object]],
) -> None:
    out, answers = project
    ci = load_yaml(out / ".github" / "workflows" / "ci.yml")
    assert isinstance(ci, dict)
    job = ci["jobs"]["python"]
    assert (
        job["uses"] == f"{const('github_owner')}/ci/.github/workflows/python.yml@{const('ci_ref')}"
    )
    if answers["kind"] == "library":
        assert json5.loads(job["with"]["python-versions"]) == const("library_pythons")
    else:
        assert job["with"] == {"smoke": True}


def test_devcontainer_builds_the_dev_stage(
    project: tuple[Path, dict[str, object]],
) -> None:
    out, _ = project
    dc = json5.loads((out / ".devcontainer" / "devcontainer.json").read_text())
    assert dc["build"] == {
        "dockerfile": "../Dockerfile",
        "context": "..",
        "target": "dev",
    }
    assert dc["postCreateCommand"] == "just setup"
    assert "AS dev" in (out / "Dockerfile").read_text()


def test_every_yaml_parses(project: tuple[Path, dict[str, object]]) -> None:
    out, _ = project
    for path in [*out.rglob("*.yml"), *out.rglob("*.yaml")]:
        load_yaml(path)


def test_seeded_files_survive_update_and_owned_files_follow(tmp_path: Path) -> None:
    """F1/F2: an update rewrites owned files and leaves seeded ones alone."""
    tpl = tmp_path / "tpl"
    git(tmp_path, "clone", "--quiet", str(TEMPLATE), str(tpl))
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

    shared = tpl / "template" / "just" / "shared.just"
    shared.write_text(shared.read_text() + "\n# v1.1 marker\n")
    git(tpl, "commit", "--quiet", "-am", "v1.1")
    git(tpl, "tag", "v1.1.0")

    run_update(out, defaults=True, overwrite=True, quiet=True)

    assert "# v1.1 marker" in (out / "just" / "shared.just").read_text()
    assert readme.read_text() == "# mine\n"
    assert "local-only/" in gitignore.read_text()
    assert "<<<<<<<" not in gitignore.read_text()
    answers = load_yaml(out / ".copier-answers.yml")
    assert isinstance(answers, dict)
    assert answers["_commit"] == "v1.1.0"


def test_rendered_structured_files_parse(project: tuple[Path, dict[str, object]]) -> None:
    out, _ = project
    for path in out.rglob("*.toml"):
        tomllib.loads(path.read_text())
    for path in [*out.rglob("*.json"), *out.rglob("*.json5")]:
        json5.loads(path.read_text())


def test_claude_code_config(project: tuple[Path, dict[str, object]]) -> None:
    """Apps register their dev MCP server for Claude Code and pre-approve it; libraries don't."""
    out, answers = project
    settings = json5.loads((out / ".claude" / "settings.json").read_text())
    assert "Bash(just:*)" in settings["permissions"]["allow"]
    assert "Read(./.env)" in settings["permissions"]["deny"]
    mcp = out / ".mcp.json"
    if answers["kind"] == "app":
        servers = json5.loads(mcp.read_text())["mcpServers"]
        assert servers == {"demo-proj": {"type": "http", "url": "http://localhost:8000/mcp"}}
        assert settings["enabledMcpjsonServers"] == list(servers)
        assert "--port 8000" in (out / "just" / "app.just").read_text()
    else:
        assert not mcp.exists()
        assert "enabledMcpjsonServers" not in settings


def test_rendered_project_passes_its_own_lint(project: tuple[Path, dict[str, object]]) -> None:
    """Run the rendered project's real `just lint` (its prek hooks, ast-grep rule tests, deptry).

    The checks are the project's own, read from its files: a hook added to the template is exercised
    here with no change to this test, and a tool missing from this repo's dev group fails loudly.
    Tools come from this repo's venv (UV_NO_SYNC: nothing is installed). `uv lock --check` is
    skipped, as there is no lock offline; Pyrefly, pytest and the lock run in the e2e gate.
    """
    out, _ = project
    git(out, "init", "--quiet")
    git(out, "add", "-A")
    env = os.environ | {
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "SKIP": "uv-lock",
        "PREK_HOME": str(out.parent / "prek"),
    }
    result = subprocess.run(
        ["just", "lint"], cwd=out, env=env, capture_output=True, text=True, check=False
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not re.search(r"\bwarn(ing)?\b", output, re.IGNORECASE), output


def test_devcontainer_forwards_the_dev_servers(project: tuple[Path, dict[str, object]]) -> None:
    out, answers = project
    dc = json5.loads((out / ".devcontainer" / "devcontainer.json").read_text())
    expected = ([8000] if answers["kind"] == "app" else []) + (
        [8001] if answers.get("has_docs", answers["kind"] == "library") else []
    )
    assert dc.get("forwardPorts", []) == expected
