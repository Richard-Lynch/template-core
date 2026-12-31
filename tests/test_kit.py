"""The test kit's own tests: each assertion fails on a bad case and passes a near miss."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit import answers as copier_kit
from tests.kit import docs, files, gate
from tests.kit.render import TemplateRepo, commit, git, render, update
from tests.kit.tiers import combos
from tests.kit.timing import Steps


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "a.toml").write_text('[tool]\nname = "x"\nlist = [1, 2]\n')
    (tmp_path / "b.txt").write_text("alpha beta\ngamma\n")
    (tmp_path / "c.json").write_text('{"k": {"v": 1, "w": 2}}')
    return tmp_path


def test_exists_and_absent(tree: Path) -> None:
    files.assert_exists(tree, "a.toml", "b.txt")
    files.assert_absent(tree, "nope")
    with pytest.raises(AssertionError, match="missing"):
        files.assert_exists(tree, "a.toml", "nope")
    with pytest.raises(AssertionError, match="unexpected"):
        files.assert_absent(tree, "b.txt")


def test_text_and_line(tree: Path) -> None:
    files.assert_text(tree / "b.txt", "alpha", "amm")
    files.assert_line(tree / "b.txt", "gamma")
    with pytest.raises(AssertionError, match="lacks"):
        files.assert_text(tree / "b.txt", "delta")
    with pytest.raises(AssertionError, match="no line"):
        files.assert_line(tree / "b.txt", "alpha")  # a substring of a line is a near miss


def test_structured_subsets(tree: Path) -> None:
    files.assert_toml(tree / "a.toml", {"tool": {"name": "x"}})  # extra keys allowed
    files.assert_json(tree / "c.json", {"k": {"v": 1}})
    with pytest.raises(AssertionError, match=r"\.tool\.name"):
        files.assert_toml(tree / "a.toml", {"tool": {"name": "y"}})
    with pytest.raises(AssertionError, match="missing"):
        files.assert_json(tree / "c.json", {"k": {"z": 1}})


def test_changed_only(tree: Path) -> None:
    commit(tree, "base")
    (tree / "b.txt").write_text("changed\n")
    (tree / "new" / "x.py").parent.mkdir()
    (tree / "new" / "x.py").write_text("")
    files.assert_changed_only(tree, ["b.txt", "new/*"])
    with pytest.raises(AssertionError, match=r"new/x\.py"):
        files.assert_changed_only(tree, ["b.txt"])


def test_steps_report_what_was_timed_once() -> None:
    steps = Steps()
    with steps.step("make check"):
        pass
    with pytest.raises(KeyError), steps.step("make smoke"):
        raise KeyError
    first = steps.report("test_app")
    assert first.startswith("test_app: 0s in 2 steps\n")
    assert "make check" in first
    assert "make smoke" in first  # a step that failed is timed too
    assert steps.report("test_web") == "test_web: 0s in 0 steps"


def test_warning_free() -> None:
    gate.assert_warning_free("all good\nno issues\n")
    gate.assert_warning_free("forewarned is forearmed")  # a near miss: not the word on its own
    with pytest.raises(AssertionError, match="DeprecationWarning"):
        gate.assert_warning_free("x\nDeprecationWarning: old\n")


def test_each_web_tree_is_linted_once_and_any_change_is_a_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "shared").mkdir()
    monkeypatch.setenv(gate.SHARED_DIR, str(tmp_path / "shared"))

    def project(name: str, files: dict[str, str]) -> Path:
        out = tmp_path / name
        for path, text in (
            {"web/a.ts": "1", ".editorconfig": "x", "README.md": name} | files
        ).items():
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_text(text)
        commit(out)
        return out

    assert gate.claim_web_lint(project("first", {}))
    assert not gate.claim_web_lint(project("same-web", {"python/b.py": "2"}))
    assert gate.claim_web_lint(project("changed", {"web/a.ts": "2"}))
    assert gate.claim_web_lint(project("added", {"web/b.ts": ""}))
    assert gate.claim_web_lint(project("prettier-config", {".editorconfig": "y"}))


def test_only_a_web_tree_already_linted_skips_web_lint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rest of `make lint` always runs, and a web-lint that fails fails the first project."""
    (tmp_path / "shared").mkdir()
    monkeypatch.setenv(gate.SHARED_DIR, str(tmp_path / "shared"))
    monkeypatch.setattr(gate, "web_setup", lambda _: None)
    makefile = (
        ".PHONY: lint web-lint core-lint\nlint: core-lint web-lint\n"
        "core-lint:\n\t@echo core\nweb-lint:\n\t@echo web; test ! -e web/broken\n"
    )

    def project(name: str, page: str) -> Path:
        out = tmp_path / name
        (out / "web").mkdir(parents=True)
        (out / "web" / page).write_text("")
        (out / "Makefile").write_text(makefile)
        return out

    assert gate.assert_lint_clean(project("first", "page")) == "core\nweb\n"
    assert gate.assert_lint_clean(project("second", "page")) == "core\n"
    with pytest.raises(AssertionError, match="make lint failed"):
        gate.assert_lint_clean(project("third", "broken"))


def test_git_clean_and_no_diff(tree: Path) -> None:
    commit(tree, "base")
    gate.assert_git_clean(tree)
    (tree / "untracked").write_text("")
    gate.assert_no_diff(tree)  # untracked files are no diff
    with pytest.raises(AssertionError, match="not clean"):
        gate.assert_git_clean(tree)
    (tree / "b.txt").write_text("edited\n")
    with pytest.raises(AssertionError, match="tracked files changed"):
        gate.assert_no_diff(tree)


def test_make_and_targets(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text(
        "help:\n\t@printf 'usage\\n\\n  one  first\\n  two  second\\n'\nfail:\n\t@exit 3\n"
    )
    gate.assert_targets(tmp_path, {"one", "two"})
    with pytest.raises(AssertionError, match=r"missing \['three'\]"):
        gate.assert_targets(tmp_path, {"one", "two", "three"})
    assert "Error 3" in gate.make(tmp_path, "fail", check=False)
    with pytest.raises(AssertionError, match="make fail failed"):
        gate.make(tmp_path, "fail")


def test_answers_files_and_conflicts(tmp_path: Path) -> None:
    (tmp_path / ".copier-answers.yml").write_text("_commit: v1\nstacks:\n- python\n")
    copier_kit.assert_answers(tmp_path, _commit="v1", stacks=["python"])
    copier_kit.assert_one_answers_file(tmp_path)
    copier_kit.assert_no_conflicts(tmp_path)
    with pytest.raises(AssertionError, match="differ"):
        copier_kit.assert_answers(tmp_path, _commit="v2")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / ".copier-answers.module.yml").write_text("x: 1\n")
    with pytest.raises(AssertionError, match="answers files"):
        copier_kit.assert_one_answers_file(tmp_path)
    (tmp_path / "f.py").write_text("a\n<<<<<<< before updating\nb\n")
    with pytest.raises(AssertionError, match="conflict markers"):
        copier_kit.assert_no_conflicts(tmp_path)
    (tmp_path / "f.py").write_text("x = '<<<<<<<'\n")  # a near miss: not at a line start
    (tmp_path / "f.py.rej").write_text("")
    with pytest.raises(AssertionError, match=r"\.rej files"):
        copier_kit.assert_no_conflicts(tmp_path)


MODULE = """---
name: notes
summary: Notes.
owner: project
status: active
depends_on: []
interfaces: [rest]
---
"""


@pytest.mark.parametrize(
    ("edit", "finding"),
    [
        (("status: active", "status: alive"), "not one of"),
        (("name: notes", "name: Notes"), "does not match"),
        (("interfaces: [rest]", "interfaces: [rest, rest]"), "repeated"),
        (("owner: project\n", ""), "missing 'owner'"),
        (("owner: project", "owner: project\nextra: 1"), "unknown 'extra'"),
        (("depends_on: []", "depends_on: notes"), "is not array"),
    ],
    ids=["enum", "pattern", "unique", "required", "additional", "type"],
)
def test_frontmatter_against_its_schema(
    tmp_path: Path, edit: tuple[str, str], finding: str
) -> None:
    path = tmp_path / "MODULE.md"
    path.write_text(MODULE)
    assert docs.assert_frontmatter(path, "module")["name"] == "notes"  # the near miss
    path.write_text(MODULE.replace(*edit))
    with pytest.raises(AssertionError, match=finding):
        docs.assert_frontmatter(path, "module")


AS_RELEASED = """
import json, sys
from copier import run_copy, run_update
dst, template, answers = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
if template:
    run_copy(template, dst, data=answers, vcs_ref="v1.0.0", defaults=True, quiet=True)
else:
    run_update(dst, defaults=True, overwrite=True, quiet=True)
"""


@pytest.mark.parametrize("file_mode", ["true", "false"])
def test_cheaper_copier_writes_what_copier_does(
    template_repo: TemplateRepo, tmp_path: Path, file_mode: str
) -> None:
    """tests/kit/cheaper_copier.py patches Jinja in this process; a process of its own runs it as
    released. Every option on: the same files and modes after a copy and after an update. Where git
    doesn't track modes, copier writes them to the index itself."""

    def released(dst: Path, template: Path | None = None, answers: object = None) -> None:
        argv = [sys.executable, "-c", AS_RELEASED, str(dst), str(template or "")]
        subprocess.run([*argv, json.dumps(answers)], check=True, capture_output=True)

    def written(out: Path) -> dict[str, tuple[int, bytes]]:
        kept = [p for p in out.rglob("*") if p.is_file() and ".git" not in p.relative_to(out).parts]
        return {str(p.relative_to(out)): (p.stat().st_mode, p.read_bytes()) for p in kept}

    (everything,) = (combo.answers for combo in combos() if "all" in combo.tiers)
    answers = {"project_name": "demo-proj", **everything}
    plain, cheap = tmp_path / "plain" / "demo-proj", tmp_path / "cheap" / "demo-proj"
    released(plain, template_repo.path, answers)
    render(cheap, answers, template=template_repo.path, vcs_ref="v1.0.0")
    assert written(cheap) == written(plain)

    bridge = "make/bridge.mk"
    template_repo.release("v1.1.0", {bridge: template_repo.read(bridge) + "# v1.1 marker\n"})
    (template_repo.path / "template" / bridge).chmod(0o755)
    commit(template_repo.path, "v1.2.0")
    git(template_repo.path, "tag", "v1.2.0")
    for out in (plain, cheap):
        commit(out)
        git(out, "config", "core.fileMode", file_mode)
    released(plain)
    update(cheap)
    assert written(cheap) == written(plain)
    files.assert_text(cheap / bridge, "# v1.1 marker")
    staged = git(cheap, "ls-files", "--stage")
    assert staged == git(plain, "ls-files", "--stage")
    assert staged.split(bridge)[0].splitlines()[-1].startswith("100755") == (file_mode == "false")
