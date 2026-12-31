"""What a PR has to run (tools/select_tests.py, D152): right, never silent, never stale."""

import ast
import inspect
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests import test_e2e
from tests.kit.gate import clean_env
from tests.kit.render import TEMPLATE, commit, git, render
from tests.kit.tiers import Model, combos
from tools import select_tests
from tools.select_tests import ALL_ON, E2E, PR_SET, RULES, classify, select

LAYERS = sorted(path.parent.name for path in (TEMPLATE / "template").glob("*/layer.toml"))
SIX = ["default", "all", "library", "db", "web", "core"]
# The stacks each end-to-end test depends on, written by hand on purpose: the script reads them from
# tests/test_e2e.py, and only a second source can show it reading them wrong. Add new tests here.
EXPECTED = {
    "test_app": {"python", "db"},
    "test_an_app_runs": {"python", "db"},
    "test_app_modules": {"python", "db"},
    "test_app_integration_and_cli_modules": {"python", "db"},
    "test_web": {"python", "web"},
    "test_a_changed_config_rebuilds_the_dev_container": {"python", "db"},
    "test_a_command_keeps_an_idle_stack_up": {"python", "db"},
    "test_a_dev_server_keeps_an_idle_stack_up": {"python", "db"},
    "test_an_idle_stack_stops_itself": {"python", "db"},
    "test_host_commits_and_worktrees_run_their_own_checkouts_hooks": {"python", "db"},
    "test_an_existing_checkout_moves_to_the_shared_environment": {"python"},
    "test_library": {"python"},
    "test_db_alone": {"db"},
    "test_ansible": {"ansible"},
    "test_ansible_gates_refuse": {"ansible"},
    "test_editor": set(),
    "test_ansible_project": {"ansible-project"},
    "test_deploy": {"deploy"},
}
PACKAGE = "{{ package_name }}"


def repo_files() -> list[str]:
    listed = git(TEMPLATE, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [path for path in listed.split("\0") if path and (TEMPLATE / path).exists()]


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[dict[str, object], str]:
    """The script's --json answer and the explanation beside it."""
    select_tests.main([*argv, "--json"])
    printed = capsys.readouterr()
    return json.loads(printed.out), printed.err


# Goes between a test's decorator and its name: one more test with the same project.
NEW_TEST = """def test_new(workspace): ...


@pytest.mark.parametrize("workspace", ["library"], indirect=True)
"""


def e2e(*needs: str) -> list[str]:
    """The end-to-end tests expected to cover a file that needs these stacks."""
    return [f"{E2E}::{name}" for name, stacks in EXPECTED.items() if set(needs) <= stacks]


def check_dependencies() -> None:
    """The script's reading of tests/test_e2e.py is EXPECTED: no test and no stack missing."""
    assert select_tests.e2e_stacks() == {f"{E2E}::{n}": [s] for n, s in EXPECTED.items()}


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
    assert plan.e2e == e2e()
    assert path in [changed for changed, _ in plan.reasons]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        ".pre-commit-config.yaml",
        "tools/fleet.py",
        "tests/test_template.py",
        "template/web/package.json",
        "template/Makefile",
        "copier.yml",
    ],
)
def test_every_pr_runs_the_same_six_combinations(
    capsys: pytest.CaptureFixture[str], path: str
) -> None:
    """The PR set is fixed (D152): what changed never narrows it, a docs-only PR included."""
    answer, explained = run(capsys, path)
    assert answer["combinations"] == SIX
    assert answer["everything"] is (path in {"copier.yml", "template/Makefile"})
    assert answer["everything"] or f"Run combinations: {', '.join(SIX)}" in explained


@pytest.mark.parametrize(
    "paths",
    [
        ["README.md", "DECISIONS.md", "docs/design/x.md", "changelog.d/x.fixed.md"],
        ["tools/fleet.py", "tests/test_template.py", ".pre-commit-config.yaml"],
    ],
    ids=["docs", "code-and-config"],
)
def test_a_change_the_e2e_tests_never_use_runs_none(paths: list[str]) -> None:
    plan = select(paths)
    assert not plan.everything
    assert plan.e2e == []
    assert plan.skipped_e2e == e2e()


@pytest.mark.parametrize("layer", LAYERS)
def test_a_layers_file_runs_the_e2e_tests_with_that_layer(layer: str) -> None:
    plan = select([f"template/{layer}/some/file.txt"])
    assert not plan.everything
    assert plan.e2e == e2e(layer)
    assert sorted(plan.e2e + plan.skipped_e2e) == sorted(e2e())


def test_a_python_app_change_runs_the_web_test() -> None:
    """test_web's project is a python app behind the web stack."""
    plan = select(["template/python/src/{{ package_name }}/main.py.jinja"])
    assert f"{E2E}::test_web" in plan.e2e
    skipped = (
        "test_ansible",
        "test_ansible_project",
        "test_db_alone",
        "test_deploy",
        "test_editor",
    )
    assert sorted(plan.skipped_e2e) == [f"{E2E}::{name}" for name in skipped]


def test_the_web_layers_files_outside_its_directory_count_as_web() -> None:
    web = select(["template/web/package.json", "template/.github/workflows/web.yml.jinja"])
    assert web.e2e == [f"{E2E}::test_web"]


def test_a_file_that_needs_two_stacks_runs_only_what_has_both() -> None:
    plan = select(["template/python/src/{{ package_name }}/migrations/env.py.jinja"])
    assert plan.e2e == e2e("python", "db")
    assert f"{E2E}::test_library" in plan.skipped_e2e


@pytest.mark.parametrize(
    "path",
    [
        "template/compose.yaml.jinja",
        "template/.devcontainer/devcontainer.json.jinja",
        "template/.devcontainer/Dockerfile",
        "template/Makefile",
        "template/tools/dev.py",
        "template/a-new-file",
    ],
)
def test_a_file_rendered_in_every_repo_runs_everything(path: str) -> None:
    plan = select([path, "template/web/package.json"])
    assert plan.everything
    assert plan.e2e == e2e()


def test_an_e2e_file_this_python_cannot_read_still_names_its_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By name, since CI's last job looks for each test's own record (tools/ci_ran.py)."""
    (tmp_path / "tests").mkdir()
    (tmp_path / E2E).write_text((TEMPLATE / E2E).read_text() + "\nnewer syntax\n")
    monkeypatch.setattr(select_tests, "ROOT", tmp_path)
    plan = select_tests.worked_out(lambda: ["README.md"])
    assert plan.everything
    assert sorted(plan.e2e) == sorted(e2e())


def test_changes_add_up() -> None:
    both = select(["template/web/package.json", "template/db/services.yaml", "README.md"])
    assert set(both.e2e) == {*e2e("web"), *e2e("db")}


def test_a_layer_no_e2e_test_renders_runs_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select_tests, "e2e_stacks", lambda: {f"{E2E}::test_app": [{"python"}]})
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


@pytest.mark.parametrize("branches", ["--no-single-branch", "--single-branch"])
def test_a_shallow_clone_runs_everything(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    branches: str,
) -> None:
    """Its history has no merge base with main, or no main at all."""
    git(repo, "switch", "--quiet", "-c", "feature")
    (repo / "docs" / "edited.md").write_text("mine\n")
    commit(repo)
    shallow = repo.parent / f"{repo.name}-shallow"
    git(repo.parent, "clone", "--quiet", "--depth=1", branches, repo.as_uri(), str(shallow))
    assert git(shallow, "rev-parse", "--is-shallow-repository").strip() == "true"
    monkeypatch.setattr(select_tests, "ROOT", shallow)
    answer, explained = run(capsys, "--base=origin/main")
    assert answer["everything"] is True
    assert "could not be worked out" in explained


# --- the commit CI tests ---


@pytest.fixture
def ci(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The repo as CI checks a PR out: GitHub's merge commit, with main moved on since."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    for path in ("copier.yml", "template/copier.core.yml", E2E):
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text((TEMPLATE / path).read_text())
    commit(repo)
    git(repo, "switch", "--quiet", "-c", "feature")
    for text in ("one\n", "two\n"):  # two commits: both count
        (repo / "docs" / f"{text.strip()}.md").write_text(text)
        commit(repo)
    git(repo, "switch", "--quiet", "main")
    (repo / "uv.lock").write_text("main's own change\n")
    commit(repo)
    git(repo, *IDENTITY, "merge", "--quiet", "--no-ff", "-m", "merge", "feature")
    return repo


IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def test_ci_reads_a_prs_changes_from_the_merge_commit(ci: Path) -> None:
    (ci / "untracked.lock").write_text("not part of the PR\n")
    assert select_tests.changed_by_head() == ["docs/one.md", "docs/two.md"]
    plan = select_tests.ci_plan()
    assert not plan.everything
    assert plan.e2e == []


def test_ci_reads_a_merge_to_main_from_its_one_commit(
    ci: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    (ci / "docs" / "edited.md").write_text("squashed\n")
    commit(ci)
    assert select_tests.changed_by_head() == ["docs/edited.md"]
    rules = json.loads((TEMPLATE / ".github" / "rulesets" / "main.json").read_text())["rules"]
    (merges,) = [rule["parameters"] for rule in rules if rule["type"] == "pull_request"]
    assert merges["allowed_merge_methods"] == ["squash"], "else a push can hold several commits"


@pytest.mark.parametrize("event", select_tests.FULL_RUNS)
def test_a_full_run_runs_everything_whatever_changed(
    ci: Path, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    assert select_tests.ci_plan().everything


def test_ci_without_the_parent_commit_runs_everything(
    ci: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shallow = ci.parent / f"{ci.name}-shallow"
    git(ci.parent, "clone", "--quiet", "--depth=1", ci.as_uri(), str(shallow))
    for path in ("copier.yml", "template/copier.core.yml", E2E):
        assert (shallow / path).is_file()
    monkeypatch.setattr(select_tests, "ROOT", shallow)
    answer, explained = run(capsys, "--ci")
    assert answer["everything"] is True
    assert answer["e2e"] == e2e()
    assert "could not be worked out" in explained


def test_a_job_is_told_which_of_its_tests_to_run(
    ci: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One the selection doesn't know is never left out."""

    def told(*tests: str) -> str:
        select_tests.main(["--ci", "--among", "\n".join(tests)])
        printed = capsys.readouterr()
        assert "Skipped end-to-end tests: " in printed.err or "Run everything" in printed.err
        return printed.out

    group = [f"{E2E}::test_library", f"{E2E}::test_unheard_of"]
    assert told(f"{E2E}::test_app") == "none\n"
    assert told(*group) == f"{E2E}::test_unheard_of\n"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert told(*group) == f"{' '.join(group)}\n"


def test_no_paths_at_all_runs_everything(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys)[0]["everything"] is True


# --- the output ---


def test_the_output_says_what_is_skipped_and_why(capsys: pytest.CaptureFixture[str]) -> None:
    answer, explained = run(capsys, "template/web/package.json")
    skipped = answer["skipped"]
    assert isinstance(skipped, dict)
    assert skipped["combinations"] == "every one outside the PR set"
    assert "Skipped combinations: every one outside the PR set" in explained
    assert skipped["e2e"] == [test for test in e2e() if test not in e2e("web")]
    assert f"Skipped end-to-end tests: {', '.join(skipped['e2e'])}" in explained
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
    """EXPECTED names every test of the module, and no other file has any."""
    names = {name for name, _ in inspect.getmembers(test_e2e, inspect.isfunction)}
    defined = {name for name in names if name.startswith("test_")}
    assert defined == set(EXPECTED), "say in EXPECTED which stacks a new test depends on"
    assert not [n for n, _ in inspect.getmembers(test_e2e, inspect.isclass) if n[:4] == "Test"]
    marked = {
        str(path.relative_to(TEMPLATE))
        for path in (TEMPLATE / "tests").rglob("*.py")
        if re.search(r"\bmark\.e2e\b", path.read_text()) and path != Path(__file__)
    }
    assert marked == {E2E}


def test_the_e2e_dependencies_are_the_expected_ones() -> None:
    check_dependencies()


def test_a_dependency_read_wrong_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fault of a reader that loses test_web's python: a python change would skip it."""
    read = select_tests.e2e_stacks() | {f"{E2E}::test_web": [{"web"}]}
    monkeypatch.setattr(select_tests, "e2e_stacks", lambda: read)
    with pytest.raises(AssertionError):
        check_dependencies()
    with pytest.raises(AssertionError):
        test_a_python_app_change_runs_the_web_test()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('{"stacks": ["python", "web"],', '{"stacks": ["web"],'),
        ("def test_library(", "def test_renamed("),
        ("def test_library(", f"{NEW_TEST}def test_library("),
    ],
    ids=["a-stack-dropped", "a-test-renamed", "a-new-test"],
)
def test_an_edit_to_the_e2e_file_without_an_expectation_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str
) -> None:
    """The same guard on the real file, edited."""
    text = (TEMPLATE / E2E).read_text()
    assert text.count(old) == 1
    for path in ("template/copier.core.yml", E2E):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text((TEMPLATE / path).read_text())
    monkeypatch.setattr(select_tests, "ROOT", tmp_path)
    check_dependencies()
    (tmp_path / E2E).write_text(text.replace(old, new))
    with pytest.raises(AssertionError):
        check_dependencies()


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
    file = tmp_path / "test_e2e.py"
    file.write_text(source)
    monkeypatch.setattr(select_tests, "E2E", str(file))
    answer, _ = run(capsys, "README.md")
    assert answer["everything"] is True
    assert answer["e2e"] == [f"{file}::test_new" if "test_new" in source else str(file)]


@pytest.mark.parametrize("layer", LAYERS)
def test_every_layer_is_covered(layer: str) -> None:
    """copier.yml drops the layer's directory with its stack, and an end-to-end test has it."""
    files = [path for path in repo_files() if path.startswith(f"template/{layer}/")]
    gated = select_tests.gates()
    assert files
    assert all(layer in select_tests.needs(path, gated) for path in files)
    assert e2e(layer)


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


def test_the_pr_set_is_a_tier_of_the_combinations() -> None:
    """Each entry is one rendered, fully linted combination with exactly its answers."""
    model = Model()
    tier = [combo for combo in combos() if "pr" in combo.tiers]
    assert all(combo.full_lint for combo in tier)
    assert len(tier) == len(PR_SET)
    for (name, answers), assignment in zip(PR_SET.items(), model.pr_set(), strict=True):
        wanted = model.effective(assignment)
        (found,) = [combo for combo in tier if model.effective_of(combo.answers) == wanted]
        assert (name == ALL_ON) == ("all" in found.tiers)
        assert answers.items() <= found.answers.items()


@pytest.mark.parametrize("kind", test_e2e.ANSWERS)
def test_a_skipped_e2e_project_never_has_the_changed_file(tmp_path: Path, kind: str) -> None:
    """The claim behind every skip, on real renders: a template file the script says an end-to-end
    project doesn't have is not in it."""
    out = render(tmp_path / "p", test_e2e.ANSWERS[kind])
    stacks = set(yaml.safe_load((out / ".copier-answers.yml").read_text())["stacks"])
    gated = select_tests.gates()
    absent = [
        path.removeprefix("template/").removesuffix(".jinja").replace(PACKAGE, "demo_proj")
        for path in repo_files()
        if path.startswith("template/") and not select_tests.needs(path, gated) <= stacks
    ]
    assert absent
    assert [path for path in absent if (out / path).exists()] == []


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
    out = subprocess.run(
        argv, cwd=TEMPLATE, env=clean_env(), check=True, capture_output=True, text=True
    ).stdout
    assert json.loads(out).keys() >= {"everything", "combinations", "e2e", "skipped"}
