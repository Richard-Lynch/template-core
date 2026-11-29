"""`make module` (D64): the copier module template, the registry edit, and their agreement."""

import keyword
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from tests.conftest import TEMPLATE, git, render
from tools.lint_jinja import dialect

SCAFFOLD = TEMPLATE / "template" / "{% if kind == 'app' %}scaffold{% endif %}" / "module"
CONTRACT = (
    TEMPLATE
    / "template"
    / "src"
    / "{{ package_name }}"
    / "{% if kind == 'app' %}module.py{% endif %}"
)
PACKAGE = "demo_proj"


def make(out: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    """Run make in a rendered project as the devcontainer does, tools from this repo's venv."""
    env = os.environ | {
        "IN_DEVCONTAINER": "1",
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "SKIP": "uv-lock",
        "PREK_HOME": str(out.parent / "prek"),
    }
    return subprocess.run(
        ["make", *argv], cwd=out, env=env, capture_output=True, text=True, check=False
    )


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rendered app, committed, so each test can see exactly what it wrote."""
    out = render(tmp_path_factory.mktemp("app") / "demo-proj", kind="app")
    git(out, "init", "--quiet")
    git(out, "add", "-A")
    git(out, "commit", "--quiet", "--no-verify", "-m", "rendered")
    git(out, "tag", "rendered")
    return out


@pytest.fixture
def clean(app: Path) -> Path:
    """The app as rendered, again: whatever the last test wrote is gone."""
    git(app, "reset", "--quiet", "--hard", "rendered")
    git(app, "clean", "--quiet", "-d", "--force")
    return app


def test_adds_a_registered_module_that_passes_lint(clean: Path) -> None:
    """Description verbatim through make, the bridge's quoting and copier; then the real lint."""
    added = make(clean, "module", "NAME=probe_notes", "DESCRIPTION=It's $0: free.")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "src" / PACKAGE / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "It\'s $0: free."' in module.read_text()
    assert (clean / "tests" / "modules" / "probe_notes" / "test_mcp.py").is_file()
    registry = (clean / "src" / PACKAGE / "registry.py").read_text()
    assert "build_probe_notes()," in registry
    assert (
        f"from {PACKAGE}.modules.probe_notes.module import build_module as build_probe_notes"
        in registry
    )
    git(clean, "add", "-A")
    linted = make(clean, "lint")
    output = linted.stdout + linted.stderr
    assert linted.returncode == 0, output
    assert not re.search(r"\bwarn(ing)?\b", output, re.IGNORECASE), output


def test_without_a_description_the_module_gets_its_own_default(clean: Path) -> None:
    """Not the app's: copier must not read the repo's .copier-answers.yml as this template's."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "src" / PACKAGE / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "Probe Notes tools."' in module.read_text()


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["NAME=Notes"], "snake_case only"),
        (["NAME=class"], "class is reserved"),
        (["NAME=hello"], "module 'hello' already exists"),
        (["NAME=notes", 'DESCRIPTION=Say "hi".'], "without double quotes"),
        ([], "NAME is required"),
    ],
    ids=["not-snake-case", "keyword", "exists", "quoted-description", "no-name"],
)
def test_a_bad_request_says_why_and_writes_nothing(
    clean: Path, argv: list[str], message: str
) -> None:
    result = make(clean, "module", *argv)
    assert result.returncode != 0
    assert message in result.stdout + result.stderr
    assert "Traceback" not in result.stderr  # one line saying why, not copier's stack
    assert git(clean, "status", "--porcelain") == ""


def test_a_registry_without_its_markers_writes_nothing(clean: Path) -> None:
    registry = clean / "src" / PACKAGE / "registry.py"
    registry.write_text(registry.read_text().replace("# module:modules", "# gone"))
    result = make(clean, "module", "NAME=notes")
    assert "must contain '# module:modules' exactly once" in result.stderr
    assert git(clean, "status", "--porcelain") == f" M src/{PACKAGE}/registry.py\n"  # only our edit


@pytest.mark.parametrize("change", ["no-registry", "main-ignores-registry"])
def test_an_app_from_before_modules_is_told_so(clean: Path, change: str) -> None:
    """Also after `copier update` from v1.1: registry.py arrives, the seeded main.py stays old."""
    src = clean / "src" / PACKAGE
    if change == "no-registry":
        (src / "registry.py").unlink()
    else:
        (src / "main.py").write_text('"""An app from before modules."""\n')
    result = make(clean, "module", "NAME=notes")
    assert "predates modules" in result.stderr
    assert len(git(clean, "status", "--porcelain").splitlines()) == 1  # only our edit


def name_is_valid(name: str) -> bool:
    """The copier question's verdict on ``name``, rendered in the module template's own dialect."""
    config = yaml.safe_load((SCAFFOLD / "copier.yml").read_text())
    env = dialect(config["_envops"], config["_templates_suffix"]).env
    env.add_extension(COPIER_FILTERS)
    return env.from_string(config["name"]["validator"]).render(name=name).strip() == ""


# copier renders with these filters (regex_search among them); they come with copier, a dev
# dependency, and are copier's own set, not a `_jinja_extensions` (D23).
COPIER_FILTERS = "jinja2_ansible_filters.AnsibleCoreFiltersExtension"
CONTRACT_PATTERN = re.search(r're\.compile\(r"(.+)"\)', CONTRACT.read_text())
assert CONTRACT_PATTERN, "the module contract defines NAME"
CONTRACT_NAME = re.compile(CONTRACT_PATTERN[1])


@given(st.from_regex(r"[a-zA-Z0-9_ -]{0,12}", fullmatch=True) | st.sampled_from(keyword.kwlist))
def test_copier_accepts_exactly_the_names_the_app_contract_does(name: str) -> None:
    """The question and ``Module`` agree, bar names that would not import (keywords) or clash."""
    contract = CONTRACT_NAME.fullmatch(name) is not None
    importable = not keyword.iskeyword(name) and name not in {"true", "false", "none", "type"}
    reserved = name in {"module", "modules", "registry", "test", "tests", "match", "case"}
    assert name_is_valid(name) == (contract and importable and not reserved)
