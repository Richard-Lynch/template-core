"""`make module` (D64): the copier module template, the registry edit, and their agreement."""

import keyword
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.kit.docs import assert_docs_check
from tests.kit.gate import assert_lint_clean, devcontainer_env
from tests.kit.render import TEMPLATE, commit, git, render
from tools.lint_jinja import dialect

SCAFFOLD = TEMPLATE / "template" / "python" / "scaffold" / "feature"
CONTRACT = TEMPLATE / "template" / "python" / "src" / "{{ package_name }}" / "module.py.jinja"
PACKAGE = "demo_proj"


def make(out: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    """Run make in a rendered project as the devcontainer does, tools from this repo's venv."""
    return subprocess.run(
        ["make", *argv],
        cwd=out,
        env=devcontainer_env(out),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rendered app, committed, so each test can see exactly what it wrote."""
    out = render(tmp_path_factory.mktemp("app") / "demo-proj", kind="app")
    commit(out, "rendered")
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
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "It\'s $0: free."' in module.read_text()
    assert (clean / "python" / "tests" / "modules" / "probe_notes" / "test_mcp.py").is_file()
    registry = (clean / "python" / "src" / PACKAGE / "registry.py").read_text()
    assert "build_probe_notes()," in registry
    assert (
        f"from {PACKAGE}.modules.probe_notes.module import build_module as build_probe_notes"
        in registry
    )
    assert (clean / "python" / "src" / PACKAGE / "modules" / "probe_notes" / "MODULE.md").is_file()
    assert_lint_clean(clean)


def test_a_module_is_layered_domain_ports_application_adapters(clean: Path) -> None:
    """Q28: the service is application/, and lint holds a module to its layers (near misses)."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes"
    layers = {p.name for p in module.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert layers == {"domain", "ports", "application", "adapters"}
    assert (module / "application" / "service.py").is_file()
    assert not (module / "domain" / "service.py").exists()
    (module / "application" / "leak.py").write_text(
        '"""A use case reaching for a framework and an adapter."""\n\n'
        "from fastapi import APIRouter\n\n"
        f"from {PACKAGE}.modules.probe_notes.adapters.rest import build_router\n\n"
        '__all__ = ["APIRouter", "build_router"]\n'
    )
    git(clean, "add", "-A")
    linted = make(clean, "lint")
    output = linted.stdout + linted.stderr
    assert linted.returncode != 0
    assert "domain < ports < application < adapters in every module BROKEN" in output
    assert "domain and application are framework-free BROKEN" in output


def test_cycles_are_between_modules_not_inside_a_layer(clean: Path) -> None:
    """D138: domain files naming each other's types pass; a cycle between two modules fails."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes"
    for name, other in (("note", "tag"), ("tag", "note")):
        (module / "domain" / f"{name}.py").write_text(
            f'"""A {name} that names a {other} in its annotations."""\n\n'
            "from typing import TYPE_CHECKING\n\n"
            "from pydantic import BaseModel\n\n"
            "if TYPE_CHECKING:\n"
            f"    from {PACKAGE}.modules.probe_notes.domain.{other} import {other.title()}\n\n\n"
            f"class {name.title()}(BaseModel):\n"
            f'    """A {name}."""\n\n'
            "    label: str\n\n"
            f"    def pair(self, other: {other.title()}) -> str:\n"
            f'        """This {name} beside a {other}."""\n'
            '        return f"{self.label}/{other.label}"\n'
        )
    git(clean, "add", "-A")
    linted = make(clean, "lint")
    assert linted.returncode == 0, linted.stdout + linted.stderr
    (module / "domain" / "greeting.py").write_text(
        '"""Reaches hello, which reaches back: a cycle between modules."""\n\n'
        f"from {PACKAGE}.modules.hello.domain import models\n\n"
        '__all__ = ["models"]\n'
    )
    hello = clean / "python" / "src" / PACKAGE / "modules" / "hello" / "domain" / "back.py"
    hello.write_text(
        '"""Reaches probe_notes."""\n\n'
        f"from {PACKAGE}.modules.probe_notes.domain import note\n\n"
        '__all__ = ["note"]\n'
    )
    git(clean, "add", "-A")
    linted = make(clean, "lint")
    assert linted.returncode != 0
    assert "no cycles between modules BROKEN" in linted.stdout + linted.stderr


def test_without_a_description_the_module_gets_its_own_default(clean: Path) -> None:
    """Not the app's: copier must not read the repo's .copier-answers.yml as this template's."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "Probe Notes tools."' in module.read_text()


def test_module_remove_undoes_make_module(clean: Path) -> None:
    """L9a: `make module-remove` undoes `make module`: code, tests, registry, index."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    commit(clean, "add probe_notes")
    removed = make(clean, "module-remove", "NAME=probe_notes")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    assert git(clean, "diff", "rendered") == ""  # tracked files as rendered
    assert "??" not in git(clean, "status", "--porcelain")  # and nothing left behind
    refused = make(clean, "module-remove", "NAME=common")
    assert refused.returncode != 0
    assert "common" in refused.stderr


def test_deps_sync_records_what_a_module_imports(clean: Path) -> None:
    """L11: `make deps` shows a new import's difference; `make deps-sync` writes depends_on."""
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes"
    (module / "application" / "greeting.py").write_text(
        '"""Reaches hello through its ports."""\n\n'
        f"from {PACKAGE}.modules.hello.ports.inbound import HelloUseCases\n\n"
        '__all__ = ["HelloUseCases"]\n'
    )
    shown = make(clean, "deps")
    assert "hello" in shown.stdout + shown.stderr
    synced = make(clean, "deps-sync", "MODULE=probe_notes")
    assert synced.returncode == 0, synced.stdout + synced.stderr
    meta = (module / "MODULE.md").read_text().split("---")[1]
    assert yaml.safe_load(meta)["depends_on"] == ["hello"]
    again = make(clean, "deps")
    assert again.returncode == 0, again.stdout + again.stderr
    assert_docs_check(clean)  # REPO.md's index lists depends_on: deps-sync refreshes it


def test_a_module_serves_the_apps_interfaces(tmp_path: Path) -> None:
    """dk passes the app's `interfaces`: a rest and cli app gets no MCP adapter, and a cli one (#69)
    that the app's command line mounts as `<app> probe_notes echo`."""
    out = render(tmp_path / "demo-proj", kind="app", interfaces=["rest", "cli"])
    commit(out, "rendered")
    added = make(out, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    module = out / "python" / "src" / PACKAGE / "modules" / "probe_notes"
    assert (module / "adapters" / "rest.py").is_file()
    assert (module / "adapters" / "cli.py").is_file()
    assert (out / "python" / "tests" / "modules" / "probe_notes" / "test_cli.py").is_file()
    assert not (module / "adapters" / "mcp.py").exists()
    assert "cli=build_cli(service)," in (module / "module.py").read_text()
    assert "interfaces: [rest, cli]" in (module / "MODULE.md").read_text()
    assert_lint_clean(out)


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["NAME=Notes"], "snake_case only"),
        (["NAME=class"], "class is reserved"),
        (["NAME=serve"], "serve is reserved"),
        (["NAME=hello"], "module 'hello' already exists"),
        (["NAME=notes", 'DESCRIPTION=Say "hi".'], "without double quotes"),
        ([], "NAME is required"),
    ],
    ids=["not-snake-case", "keyword", "serve", "exists", "quoted-description", "no-name"],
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
    registry = clean / "python" / "src" / PACKAGE / "registry.py"
    registry.write_text(registry.read_text().replace("# module:modules", "# gone"))
    result = make(clean, "module", "NAME=notes")
    assert "must contain '# module:modules' exactly once" in result.stderr
    assert git(clean, "status", "--porcelain") == f" M python/src/{PACKAGE}/registry.py\n"


@pytest.mark.parametrize("change", ["no-registry", "main-ignores-registry"])
def test_an_app_from_before_modules_is_told_so(clean: Path, change: str) -> None:
    """Also after `copier update` from v1.1: registry.py arrives, the seeded main.py stays old."""
    src = clean / "python" / "src" / PACKAGE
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


@settings(deadline=None)  # each example renders a Jinja template: slow on a busy machine
@given(st.from_regex(r"[a-zA-Z0-9_ -]{0,12}", fullmatch=True) | st.sampled_from(keyword.kwlist))
def test_copier_accepts_exactly_the_names_the_app_contract_does(name: str) -> None:
    """The question and ``Module`` agree, bar names that would not import (keywords) or clash."""
    contract = CONTRACT_NAME.fullmatch(name) is not None
    importable = not keyword.iskeyword(name) and name not in {"true", "false", "none", "type"}
    reserved = name in {"module", "modules", "registry", "test", "tests", "match", "case"}
    reserved |= name in {"serve", "version"}  # the app's own commands (cli.py)
    assert name_is_valid(name) == (contract and importable and not reserved)


# --- module kinds (D120) ---------------------------------------------------------------------


def test_every_kind_summarises_itself_for_make_module() -> None:
    kinds = sorted((TEMPLATE / "template").glob("*/scaffold/*/copier.yml"))
    assert kinds, "no module kinds"
    for config in kinds:
        assert re.search(r"(?m)^# summary: \S", config.read_text()), f"{config}: no `# summary:`"


def test_make_module_alone_lists_the_kinds(clean: Path) -> None:
    listed = make(clean, "module")
    assert listed.returncode != 0
    assert "python/feature" in listed.stdout
    assert "NAME is required" in listed.stderr


def test_the_module_records_its_kind(clean: Path) -> None:
    added = make(clean, "module", "NAME=probe_notes")
    assert added.returncode == 0, added.stdout + added.stderr
    record = clean / "python" / "src" / PACKAGE / "modules" / "probe_notes" / "MODULE.md"
    assert re.search(r"(?m)^scaffold: python/feature(@\S+)?$", record.read_text())
    assert_docs_check(clean)


@pytest.mark.parametrize(
    ("flag", "why"),
    [
        ("DB=1", "DB=1 needs the db stack: make add-stack STACK=db"),
        ("WORKER=1", "WORKER=1 needs DB=1"),
        ("KIND=nope", "no module kind 'nope'"),
    ],
)
def test_a_flag_the_repo_cannot_serve_is_refused(clean: Path, flag: str, why: str) -> None:
    refused = make(clean, "module", "NAME=probe_notes", flag)
    assert refused.returncode != 0
    assert why in refused.stdout + refused.stderr
    assert not (clean / "python" / "src" / PACKAGE / "modules" / "probe_notes").exists()


def test_make_module_renders_the_integration_kind(clean: Path) -> None:
    """KIND reaches dk: an integration, unregistered (no module.py), recorded, lint-clean."""
    registry = (clean / "python" / "src" / PACKAGE / "registry.py").read_text()
    added = make(clean, "module", "NAME=weather", "KIND=integration")
    assert added.returncode == 0, added.stdout + added.stderr
    module = clean / "python" / "src" / PACKAGE / "modules" / "weather"
    assert (module / "ports" / "outbound.py").is_file()
    assert not (module / "module.py").exists()
    assert (clean / "python" / "src" / PACKAGE / "registry.py").read_text() == registry
    assert re.search(
        r"(?m)^scaffold: python/integration(@\S+)?$", (module / "MODULE.md").read_text()
    )
    assert_lint_clean(clean)
