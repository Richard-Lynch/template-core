"""The python `cli` module kind (#70, D131): command-only modules, `<app> <name> <command>`."""

import re
from pathlib import Path

import pytest
from copier import run_copy

from tests.kit.files import assert_absent, assert_exists
from tests.kit.gate import assert_format_clean, assert_lint_clean, make
from tests.kit.render import TEMPLATE, add_module, commit, git, render

SCAFFOLD = TEMPLATE / "template" / "python" / "scaffold" / "cli"
SUMMARY = re.compile(r"^# summary: (.+)$", re.MULTILINE)  # what `dk module kinds` reads
PACKAGE = "demo_proj"
CLI_APP: dict[str, object] = {"kind": "app", "interfaces": ["rest", "mcp", "cli"]}


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An app with the cli interface, committed, so each test can see exactly what it wrote."""
    out = render(tmp_path_factory.mktemp("app") / "demo-proj", CLI_APP)
    commit(out, "rendered")
    git(out, "tag", "rendered")
    return out


@pytest.fixture
def clean(app: Path) -> Path:
    git(app, "reset", "--quiet", "--hard", "rendered")
    git(app, "clean", "--quiet", "-d", "--force")
    return app


def test_make_module_renders_the_cli_kind(clean: Path) -> None:
    """KIND reaches dk: commands only, registered (it has a module.py), recorded, lint-clean."""
    make(clean, "module", "NAME=probe_ops", "KIND=cli", "DESCRIPTION=Ops commands.")
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_ops"
    assert_exists(
        module,
        "MODULE.md",
        "module.py",
        "domain/models.py",
        "ports/inbound.py",
        "application/service.py",
        "adapters/cli.py",
    )
    assert_absent(module, "adapters/rest.py", "adapters/mcp.py", "ports/outbound.py")
    tests = clean / "python" / "tests" / "modules" / "probe_ops"
    assert_exists(tests, "fakes.py", "conftest.py", "test_cli.py", "test_service.py")
    registry = (clean / "python" / "src" / PACKAGE / "registry.py").read_text()
    assert "build_probe_ops()," in registry
    record = (module / "MODULE.md").read_text()
    assert "interfaces: [cli]" in record
    assert "depends_on: []" in record  # `make deps-sync` derives it once a command drives a module
    assert re.search(r"(?m)^scaffold: python/cli(@\S+)?$", record)
    assert "router" not in (module / "module.py").read_text()
    assert_lint_clean(clean)


@pytest.mark.parametrize(
    ("project", "name"),
    [("demo-proj", "probe_ops"), ("a-rather-long-project-name-for-tests", "nightly_backfill_x")],
    ids=["short", "long-names"],
)
def test_a_cli_module_passes_the_apps_lint_as_rendered(
    tmp_path: Path, project: str, name: str
) -> None:
    """Formatted and lint-clean straight from copier, before dk's Ruff, for any name's length."""
    out = render(tmp_path / project, CLI_APP, project_name=project)
    commit(out, "rendered")
    add_module(out, name, "cli")
    assert_format_clean(out)
    make(out, "docs-index")  # as `make module` does after dk
    assert_lint_clean(out)


def test_an_app_without_the_cli_interface_is_refused(tmp_path: Path) -> None:
    out = render(tmp_path / "demo-proj", kind="app", interfaces=["rest", "mcp"])
    commit(out, "rendered")
    refused = make(out, "module", "NAME=probe_ops", "KIND=cli", check=False)
    assert "KIND=cli needs the app's cli interface (interfaces: rest, mcp)" in refused
    assert "Traceback" not in refused
    assert git(out, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"name": "ops", "kind": "library"}, "a cli module is part of an app"),
        (
            {"name": "ops", "interfaces": '["rest", "mcp"]'},
            "KIND=cli needs the app's cli interface",
        ),
        ({"name": "serve"}, "serve is reserved"),
        ({"name": "version"}, "version is reserved"),
        ({"name": "Ops"}, "snake_case only"),
    ],
    ids=["library", "no-cli", "serve", "version", "not-snake-case"],
)
def test_a_bad_request_says_why(tmp_path: Path, data: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        run_copy(
            str(SCAFFOLD),
            tmp_path / "out",
            data={"package_name": PACKAGE, "interfaces": '["cli"]', **data},
            defaults=True,
            quiet=True,
        )
    assert not (tmp_path / "out").exists()


def test_the_kind_summarises_itself_after_its_header() -> None:
    """`dk module kinds` lists the summary: the line after the managed-by header block."""
    lines = (SCAFFOLD / "copier.yml").read_text().splitlines()
    assert "managed by template-core" in lines[0]
    at = next(i for i, line in enumerate(lines) if SUMMARY.match(line))
    assert all(line.startswith("# ") for line in lines[:at]), "the summary follows the header"
    assert len(lines[at]) <= 100
