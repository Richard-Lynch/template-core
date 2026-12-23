"""What a PR has to run (tools/select_tests.py, D152): right, never silent, never stale."""

import ast
import inspect
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests import test_e2e
from tests.kit.render import TEMPLATE, commit, git, render
from tests.kit.tiers import TIERS
from tools import select_tests
from tools.select_tests import ALL_ON, E2E, PR_SET, RULES, classify, select

LAYERS = sorted(select_tests.layers())
COMBINATIONS = select_tests.combination_stacks()
E2E_TESTS = select_tests.e2e_stacks()
PACKAGE = "{{ package_name }}"


def repo_files() -> list[str]:
    listed = git(TEMPLATE, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [path for path in listed.split("\0") if path]


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[dict[str, object], str]:
    """The script's --json answer and the explanation beside it."""
    select_tests.main([*argv, "--json"])
    printed = capsys.readouterr()
    return json.loads(printed.out), printed.err


# --- what a change selects ---


@pytest.mark.parametrize(
    "path",
    [
        "copier.yml",
        "template/copier.core.yml",
        "template/python/copier.python.yml",
        "template/web/layer.toml",
        "template/new_layer/layer.toml",
        "tests/kit/tiers.py",
        "tests/conftest.py",
        "tests/test_e2e.py",
        "tests/test_e2e_new.py",
        "tools/select_tests.py",
        ".github/workflows/ci.yml",
        "uv.lock",
        "unheard-of/file.txt",
        "UNHEARD_OF.md",
        "docs/../copier.yml",
        "/etc/hosts",
        "./README.md",
        "",
    ],
)
def test_an_unclear_or_test_selection_path_runs_everything(path: str) -> None:
    """Also beside files that need nothing."""
    plan = select(["README.md", path])
    assert plan.everything
    assert plan.combinations == list(PR_SET)
    assert plan.e2e == list(E2E_TESTS)
    assert path in [changed for changed, _ in plan.reasons]


def test_a_docs_only_change_runs_no_combination_and_no_e2e_test() -> None:
    plan = select(["README.md", "DECISIONS.md", "docs/design/x.md", "changelog.d/x.fixed.md"])
    assert not plan.everything
    assert plan.combinations == plan.e2e == []
    assert plan.skipped_combinations == list(PR_SET)
    assert plan.skipped_e2e == list(E2E_TESTS)


@pytest.mark.parametrize("layer", LAYERS)
def test_a_layers_file_runs_what_renders_that_layer(layer: str) -> None:
    plan = select([f"template/{layer}/some/file.txt"])
    assert not plan.everything
    assert plan.combinations == [name for name, has in COMBINATIONS.items() if layer in has]
    assert plan.e2e == [name for name, made in E2E_TESTS.items() if any(layer in s for s in made)]


def test_the_web_layer_leaves_the_other_layers_tests_out() -> None:
    """The derivation, checked against names once: web's files in and outside template/web/."""
    web = select(["template/web/package.json", "template/.github/workflows/web.yml.jinja"])
    assert web.combinations == ["all", "web"]
    assert web.e2e == [f"{E2E}::test_web"]
    assert f"{E2E}::test_db_alone" in web.skipped_e2e


def test_a_file_that_needs_two_stacks_runs_only_what_has_both() -> None:
    plan = select(["template/python/src/{{ package_name }}/migrations/env.py.jinja"])
    assert plan.combinations == ["all"]
    assert f"{E2E}::test_app" in plan.e2e
    assert not {f"{E2E}::test_web", f"{E2E}::test_db_alone"} & set(plan.e2e)


def test_a_core_file_runs_the_whole_pr_set() -> None:
    plan = select(["template/Makefile"])
    assert not plan.everything
    assert plan.combinations == list(PR_SET)
    assert plan.e2e == list(E2E_TESTS)


def test_this_repos_code_runs_the_combinations_only() -> None:
    plan = select(["tools/fleet.py", "tests/test_template.py"])
    assert plan.combinations == list(PR_SET)
    assert plan.e2e == []


def test_changes_add_up() -> None:
    both = select(["template/web/package.json", "template/db/services.yaml", "README.md"])
    assert both.combinations == ["all", "db", "web"]


def test_a_layer_no_e2e_test_renders_runs_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    without = {name: made for name, made in E2E_TESTS.items() if not name.endswith("test_web")}
    monkeypatch.setattr(select_tests, "e2e_stacks", lambda: without)
    assert select(["template/web/package.json"]).everything


# --- the changed files ---


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with one commit on main, which the script compares with."""
    (tmp_path / "docs").mkdir()
    for name in ("moved", "deleted", "edited", "kept"):
        (tmp_path / "docs" / f"{name}.md").write_text(f"{name}\n" * 20)
    commit(tmp_path)
    monkeypatch.setattr(select_tests, "ROOT", tmp_path)
    return tmp_path


def test_every_kind_of_change_counts_and_a_rename_under_both_names(repo: Path) -> None:
    git(repo, "switch", "--quiet", "-c", "feature")
    (repo / "template").mkdir()
    (repo / "docs" / "moved.md").rename(repo / "template" / "\u00fcber {{ x }}.md")
    (repo / "docs" / "deleted.md").unlink()
    commit(repo)
    (repo / "docs" / "edited.md").write_text("uncommitted\n")
    (repo / "untracked.md").write_text("new\n")
    assert sorted(select_tests.changed_since("main")) == [
        "docs/deleted.md",
        "docs/edited.md",
        "docs/moved.md",
        "template/\u00fcber {{ x }}.md",
        "untracked.md",
    ]


def test_what_main_gained_since_is_not_a_change_of_this_branch(repo: Path) -> None:
    git(repo, "switch", "--quiet", "-c", "feature")
    (repo / "docs" / "edited.md").write_text("mine\n")
    commit(repo)
    git(repo, "switch", "--quiet", "main")
    (repo / "docs" / "kept.md").write_text("theirs\n")
    commit(repo)
    git(repo, "switch", "--quiet", "feature")
    assert select_tests.changed_since("main") == ["docs/edited.md"]


@pytest.mark.parametrize("base", ["main", "no-such-ref", "--help", ""])
def test_an_empty_or_failed_diff_runs_everything(
    repo: Path, capsys: pytest.CaptureFixture[str], base: str
) -> None:
    answer, explained = run(capsys, f"--base={base}")
    assert answer["everything"] is True
    assert answer["e2e"] == [E2E], "this repo has no e2e file to list, so the whole file is named"
    assert "unknown" in explained or "could not be worked out" in explained


def test_no_paths_at_all_runs_everything(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys)[0]["everything"] is True


# --- the output ---


def test_the_output_says_what_is_skipped_and_why(capsys: pytest.CaptureFixture[str]) -> None:
    answer, explained = run(capsys, "template/web/package.json")
    skipped = answer["skipped"]
    assert isinstance(skipped, dict)
    assert skipped["combinations"] == ["default", "library", "db", "core"]
    for test in skipped["e2e"]:
        assert test in explained
    assert "every combination outside the PR set" in explained
    assert answer["reasons"] == [
        {"path": "template/web/package.json", "why": "rendered only in repos with web"}
    ]
    select_tests.main(["template/web/package.json"])
    assert capsys.readouterr().out == explained, "a person reads the same explanation"


def test_it_runs_on_the_standard_library_alone() -> None:
    """-S leaves out installed packages: a CI job needs only Python and git."""
    script = TEMPLATE / "tools" / "select_tests.py"
    argv = [sys.executable, "-I", "-S", str(script), "--json", "template/web/package.json"]
    out = subprocess.run(argv, check=True, capture_output=True, text=True).stdout
    assert out.count("\n") == 1, "one line, for a GitHub Actions output"
    assert json.loads(out)["e2e"] == [f"{E2E}::test_web"]


# --- it can't go stale ---


def test_every_file_of_this_repo_has_a_rule() -> None:
    unknown = {path for path in repo_files() if classify(path) is None}
    assert not unknown, f"say what a change to these runs, in tools/select_tests.py: {unknown}"


def test_every_rule_still_has_a_file() -> None:
    files = repo_files()
    stale = [r.pattern for r in RULES if not any(classify(path) is r for path in files)]
    assert not stale, f"tools/select_tests.py: no file has these rules: {stale}"


def test_every_e2e_test_is_known() -> None:
    """The names read from the syntax tree are the module's tests, and no other file has any."""
    names = {name for name, _ in inspect.getmembers(test_e2e, inspect.isfunction)}
    defined = {name for name in names if name.startswith("test_")}
    assert {f"{E2E}::{name}" for name in defined} == set(E2E_TESTS)
    assert not [n for n, _ in inspect.getmembers(test_e2e, inspect.isclass) if n[:4] == "Test"]
    marked = {
        str(path.relative_to(TEMPLATE))
        for path in (TEMPLATE / "tests").rglob("*.py")
        if re.search(r"\bmark\.e2e\b", path.read_text()) and path != Path(__file__)
    }
    assert marked == {E2E}


@pytest.mark.parametrize(
    "source",
    [
        "def test_new():\n    pass\n",
        "@pytest.mark.parametrize('workspace', ['nope'], indirect=True)\ndef test_new(): ...\n",
        "def broken(:\n",
        "",
    ],
    ids=["no-workspace", "unknown-workspace", "syntax-error", "no-tests"],
)
def test_an_e2e_file_it_cant_read_runs_everything(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    source: str,
) -> None:
    e2e = tmp_path / "test_e2e.py"
    e2e.write_text(source)
    monkeypatch.setattr(select_tests, "E2E", str(e2e))
    answer, _ = run(capsys, "README.md")
    assert answer["everything"] is True
    assert answer["e2e"] == [str(e2e)]


@pytest.mark.parametrize("layer", LAYERS)
def test_every_layer_is_covered(layer: str) -> None:
    """copier.yml drops the layer's directory with its stack, and a PR to it runs something."""
    files = [path for path in repo_files() if path.startswith(f"template/{layer}/")]
    gated = select_tests.gates()
    assert files
    assert all(layer in select_tests.needs(path, gated) for path in files)
    assert any(layer in stacks for stacks in COMBINATIONS.values())
    assert any(layer in stacks for made in E2E_TESTS.values() for stacks in made)


def test_the_e2e_tests_use_only_code_whose_change_runs_everything() -> None:
    """Their imports from this repo, followed: a rule that skips them can't cover their code."""
    seen: set[Path] = set()
    queue = [TEMPLATE / E2E, TEMPLATE / "tests" / "conftest.py"]
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            for name in names:
                file = TEMPLATE / f"{name.replace('.', '/')}.py"
                queue += [file] if file.is_file() else []
    assert len(seen) > 2
    for path in seen:
        rule = classify(str(path.relative_to(TEMPLATE)))
        assert rule is not None
        assert rule.runs == "everything", path


def test_everything_on_is_a_tier() -> None:
    assert ALL_ON in TIERS
    assert COMBINATIONS[ALL_ON] == set(LAYERS)


@pytest.mark.parametrize("name", ["default", "db", "web", "core"])  # one per set of stacks
def test_a_skipped_combination_never_has_the_changed_file(tmp_path: Path, name: str) -> None:
    """The claim behind every skip, on real renders: a template file the script says a combination
    doesn't have is not in it."""
    out = render(tmp_path / "p", PR_SET[name])
    gated = select_tests.gates()
    skipped = [
        path.removeprefix("template/").removesuffix(".jinja").replace(PACKAGE, "demo_proj")
        for path in repo_files()
        if path.startswith("template/")
        and not select_tests.needs(path, gated) <= COMBINATIONS[name]
    ]
    assert skipped
    assert [path for path in skipped if (out / path).exists()] == []


def test_no_template_file_reads_another() -> None:
    """A Jinja include would let a file change repos it isn't rendered in."""
    reads = re.compile(r"\{%-?\s*(include|import|from|extends)\b")
    found = [
        path
        for path in repo_files()
        if path.startswith("template/")
        and path.endswith(".jinja")
        and (TEMPLATE / path).is_file()
        and reads.search((TEMPLATE / path).read_text())
    ]
    assert not found, "teach tools/select_tests.py about these first"


def test_the_make_target_prints_the_plan() -> None:
    argv = ["make", "test-plan", "BASE=HEAD", "ARGS=--json"]
    out = subprocess.run(argv, cwd=TEMPLATE, check=True, capture_output=True, text=True).stdout
    assert json.loads(out).keys() >= {"everything", "combinations", "e2e", "skipped"}
