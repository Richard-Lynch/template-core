"""The python `integration` module kind (#43, D100): rendered into an app as dk renders it."""

import re
import tomllib
from pathlib import Path

import pytest
from copier import run_copy

from tests.kit.files import assert_absent, assert_exists
from tests.kit.gate import assert_format_clean, assert_lint_clean, make
from tests.kit.render import TEMPLATE, add_module, commit, git, render

SCAFFOLD = TEMPLATE / "template" / "python" / "scaffold" / "integration"
SUMMARY = re.compile(r"^# summary: (.+)$", re.MULTILINE)  # what `dk module kinds` reads


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("app") / "demo-proj", kind="app")
    commit(out, "rendered")
    git(out, "tag", "rendered")
    return out


@pytest.fixture
def clean(app: Path) -> Path:
    git(app, "reset", "--quiet", "--hard", "rendered")
    git(app, "clean", "--quiet", "-d", "--force")
    return app


def test_renders_a_port_adapters_and_their_tests_but_no_interface(clean: Path) -> None:
    module = add_module(clean, "probe_api", "integration")
    assert_exists(
        module,
        "MODULE.md",
        "__init__.py",
        "domain/models.py",
        "ports/outbound.py",
        "adapters/http.py",
        "settings.py",
    )
    assert_absent(module, "module.py", "application", "adapters/rest.py", "adapters/mcp.py")
    tests = clean / "python" / "tests" / "modules" / "probe_api"
    files = ("fakes.py", "contract.py", "test_contract.py", "test_http.py", "test_live.py")
    assert_exists(tests, "__init__.py", *files)
    # The contract suite runs against the fake and the adapter, each named for the check.
    contract = (tests / "test_contract.py").read_text()
    assert "implementation = FakeProbeApi" in contract
    assert "implementation = ProbeApiHttp" in contract
    assert "pytest.mark.live" in (tests / "test_live.py").read_text()
    settings = (module / "settings.py").read_text()
    assert 'env_prefix="DEMO_PROJ_PROBE_API_"' in settings
    assert "api_key: SecretStr\n" in settings  # required: a missing credential fails at startup


@pytest.mark.parametrize(
    ("project", "name"),
    [("demo-proj", "probe_api"), ("a-rather-long-project-name-for-tests", "payment_gateway_x")],
    ids=["short", "long-names"],
)
def test_an_integration_passes_the_apps_lint_as_rendered(
    tmp_path: Path, project: str, name: str
) -> None:
    """Formatted and lint-clean straight from copier, before dk's Ruff, for any name's length."""
    out = render(tmp_path / project, kind="app", project_name=project)
    commit(out, "rendered")
    add_module(out, name, "integration")
    registry = out / "python" / "src" / project.replace("-", "_") / "registry.py"
    before = registry.read_text()
    assert_format_clean(out)
    make(out, "docs-index")  # as `make module` does after dk
    assert_lint_clean(out)
    assert registry.read_text() == before  # no module.py: nothing to register


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"name": "outbound"}, "outbound is reserved"),
        ({"name": "common"}, "common is reserved"),
        ({"name": "Weather"}, "snake_case only"),
        ({"name": "weather", "kind": "library"}, "an integration is part of an app"),
    ],
    ids=["outbound", "common", "not-snake-case", "library"],
)
def test_a_bad_request_says_why(tmp_path: Path, data: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run_copy(
            str(SCAFFOLD),
            tmp_path / "out",
            data={"package_name": "demo_proj", **data},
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


def test_live_tests_are_deselected_unless_asked_for() -> None:
    """`make test` never talks to a real system; `make test-live` runs only those tests."""
    pytest_toml = tomllib.loads((TEMPLATE / "template" / "python" / "pytest.toml").read_text())
    config = pytest_toml["pytest"]
    assert any(marker.startswith("live:") for marker in config["markers"])
    addopts = config["addopts"]
    assert addopts[addopts.index("-m") + 1] == "not live"
    stack = (TEMPLATE / "template" / "python" / "stack.mk.jinja").read_text()
    assert re.search(r"^test-live:.*\n\t\$\(UV\) run pytest -m live ", stack, re.MULTILINE)
