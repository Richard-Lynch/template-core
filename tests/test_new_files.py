"""`make lint` covers files git has no record of yet, and only reads the index.

https://github.com/Richard-Lynch/template-core/issues/249: a new file with a lint error passed the
gate and failed at the commit hook. https://github.com/Richard-Lynch/template-core/issues/252: agent
worktrees inside the main checkout are not part of it. A rendered project's own `make lint` runs its
real hooks here; the web stack's are in tests/test_web_module.py, and a stack that was just added is
in tests/test_update.py.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.kit.gate import assert_git_clean, assert_warning_free, clean_env, devcontainer_env, make
from tests.kit.render import TEMPLATE, commit, git, render

UNUSED_IMPORT = '"""Probe."""\n\nimport os\n'
UNDEFINED_NAME = '"""Probe."""\n\nX = y\n'  # Ruff has no fix for it
UNFORMATTED = '"""Probe."""\n\nX  =  1\n'
CLEAN = '"""Probe."""\n\nX = 1\n'
# A directory of the project's own with hooks of its own: each prints the files it was given.
OWN_HOOKS = """\
repos:
  - repo: local
    hooks:
      - id: own
        name: own
        entry: sh -c 'printf "own:%s\\n" "$@"; exit 1' own
        language: system
"""


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("new-files") / "demo-proj", stacks=["python"])
    commit(out, "rendered")
    return out


@pytest.fixture
def project(rendered: Path, tmp_path: Path) -> Path:
    """The rendered project, committed: each test has a copy of its own."""
    return shutil.copytree(rendered, tmp_path / "demo-proj", symlinks=True)


def index(out: Path) -> tuple[str, str]:
    """What git has staged. Not the file's bytes: any `git status` renews the times it caches."""
    return git(out, "ls-files", "--stage"), git(out, "status", "--porcelain")


def test_new_files_are_linted_in_every_layer(project: Path) -> None:
    """The core's hooks, python's and a project's own, on names a shell or a line reader would
    split; the index, a partly staged file's two versions included, is left alone."""
    own = project / "own"
    own.mkdir()
    (own / ".pre-commit-config.yaml").write_text(OWN_HOOKS)
    (own / "new.txt").write_text("text\n")
    (project / "docs" / "ünï cödé 'q\".yaml").write_text("a: [\n")
    source = project / "python" / "src" / "demo_proj"
    (source / "ünï probe.py").write_text(UNDEFINED_NAME)
    partly = source / "partly.py"
    partly.write_text(CLEAN)
    git(project, "add", str(partly))
    partly.write_text(CLEAN + "Y = 2\n")
    before = index(project)

    core = make(project, "lint-core", check=False)
    python = make(project, "python-lint", check=False)

    assert "Error 1" in core
    assert "ünï cödé 'q\".yaml" in core
    assert "own:new.txt" in core
    assert "Error 1" in python
    assert re.search(r"undefined-name.*\n\s+--> src/demo_proj/ünï probe\.py:3:5", python), python
    assert index(project) == before
    assert git(project, "show", ":python/src/demo_proj/partly.py") == CLEAN
    assert partly.read_text() == CLEAN + "Y = 2\n"


def test_a_hook_that_rewrites_a_new_file_fails_naming_it(project: Path) -> None:
    """prek compares `git diff`, which leaves new files out: a formatter would fix one and pass."""
    probe = project / "python" / "src" / "demo_proj" / "probe.py"
    probe.write_text(UNFORMATTED)
    output = make(project, "python-lint", check=False)
    assert "Error 1" in output
    assert "\n  python/src/demo_proj/probe.py\n" in output
    assert probe.read_text() == CLEAN
    assert git(project, "status", "--porcelain") == "?? python/src/demo_proj/probe.py\n"
    assert_warning_free(make(project, "python-lint"))  # as fixed, it passes


def test_a_hook_that_rewrites_tracked_files_fails_naming_them(project: Path) -> None:
    """prek fails, without a name (https://github.com/Richard-Lynch/template-core/issues/276)."""
    source = project / "python" / "src" / "demo_proj"
    (source / "committed.py").write_text(UNFORMATTED)
    for name in ("restored", "edited", "fine"):
        (source / f"{name}.py").write_text(CLEAN)
    commit(project)
    (source / "restored.py").write_text(UNFORMATTED)  # fixed, it is as committed again
    (source / "edited.py").write_text(UNFORMATTED + "Y = 2\n")
    (source / "fine.py").write_text(CLEAN + "Y = 2\n")
    output = make(project, "python-lint", check=False)
    assert "Error 1" in output
    named = "".join(f"  python/src/demo_proj/{n}.py\n" for n in ("committed", "edited", "restored"))
    assert f"then run it again:\n{named}make: " in output, output
    assert_warning_free(make(project, "python-lint"))


# What git would record of a new file, changed by a hook that then reports success.
CHANGES = {
    "made executable": "chmod +x own/probe",
    "link retargeted to the same content": "ln -sfn same-b own/link",
    "link replaced by its content": "rm own/link && cp own/same-a own/link",
    "deleted": "rm own/probe",
    "made unreadable": "chmod 000 own/probe",
    "replaced by a FIFO": "rm own/probe && mkfifo own/probe",
}


def own_hook(project: Path, script: str, **keys: object) -> Path:
    """A directory of the project's own whose one hook runs ``script`` from the root."""
    own = project / "own"
    own.mkdir()
    argv = shlex.join(["sh", "-c", f"cd .. && {script}", "own"])
    hook = {"id": "own", "name": "own", "entry": argv, "language": "system", "verbose": True}
    config = {"repos": [{"repo": "local", "hooks": [{**hook, **keys}]}]}
    (own / ".pre-commit-config.yaml").write_text(json.dumps(config) + "\n")
    return own


def lint_own(project: Path) -> subprocess.CompletedProcess[str]:
    """The script on own/ alone; a run that blocks fails the test."""
    return subprocess.run(
        ["python3", "make/prek_lint.py", "own/"],
        cwd=project,
        env=devcontainer_env(project),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


@pytest.mark.parametrize("change", CHANGES)
def test_a_hook_that_changes_what_git_would_record_fails(project: Path, change: str) -> None:
    own = own_hook(project, CHANGES[change], pass_filenames=False)
    for name in ("probe", "same-a", "same-b"):
        (own / name).write_text("text\n")
    (own / "link").symlink_to("same-a")
    done = lint_own(project)
    touched = "link" if "link" in change else "probe"
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.endswith(f"then run it again:\n  own/{touched}\n"), done.stdout


# A FIFO put in the file's place after it was looked at, just before it is opened.
SWAP = """
import os, sys
sys.path.insert(0, "make")
import prek_lint
real = os.open
def swap(path, flags):
    os.unlink(path)
    os.mkfifo(path)
    return real(path, flags)
os.open = swap
print(prek_lint.snapshot(b"probe")[0])
"""


def test_a_fifo_swapped_in_does_not_block(project: Path) -> None:
    (project / "probe").write_text("text\n")
    argv = ["python3", "-c", SWAP]
    done = subprocess.run(
        argv, cwd=project, capture_output=True, text=True, check=False, timeout=30
    )
    assert done.stdout == "special\n", done.stderr


def test_symlinks_are_linted_without_being_followed(project: Path) -> None:
    """Followed, the first two never end. prek stops at a loop, so that one is named instead."""
    own = own_hook(project, 'printf "own:%s\\n" "$@"', types=["symlink"])
    os.mkfifo(own / "fifo")
    targets = {"to-fifo": "fifo", "to-zero": "/dev/zero", "to-directory": "../docs"}
    for name, target in (targets | {"loop": "loop", "nowhere": "gone"}).items():
        (own / name).symlink_to(target)
    done = lint_own(project)
    assert done.returncode == 0, done.stdout + done.stderr
    assert set(re.findall(r"own:(\S+)", done.stdout)) == set(targets)
    assert done.stdout.endswith("lead nowhere:\n  own/loop\n  own/nowhere\n"), done.stdout


def test_a_new_file_that_cannot_be_read_fails_naming_it(project: Path) -> None:
    own = own_hook(project, "true")
    (own / "shut").write_text("text\n")
    (own / "shut").chmod(0)
    done = lint_own(project)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.endswith("so no hook checked them:\n  own/shut\n"), done.stdout


# A layer of the project's own, as its owner wrote it before make/prek_lint.py existed.
OWN_LAYER = """\
ifeq ($(IN_DEVCONTAINER),1)
STACK_PREK += own/
STACK_LINT += own-lint
.PHONY: own-lint
own-lint:
\tprek run --all-files own/
endif
"""
OWN_PURPOSE = """\
---
name: own
purpose: A layer of the project's own.
owner: project
committed: true
contents: [stack.mk]
---

# own
"""


def test_a_layer_of_the_projects_own_that_leaves_new_files_out_is_named(project: Path) -> None:
    """Its recipe is the owner's: `make lint` warns, once, until it calls the script."""
    own = own_hook(project, 'printf "own:%s\\n" "$@"')
    (own / "stack.mk").write_text(OWN_LAYER)
    (own / "PURPOSE.md").write_text(OWN_PURPOSE)
    (own / ".gitignore").write_text("ignored\n")
    (own / "ignored").write_text("text\n")
    make(project, "docs-index")
    commit(project, "own layer")
    assert_warning_free(make(project, "lint"))  # nothing new

    for name in "abcde":
        (own / name).write_text("text\n")
    output = make(project, "lint")
    warning = "Warning: the lint of own/ leaves out its 5 new file(s): see own/a, own/b, own/c\n"
    assert output.count("Warning:") == output.count(warning) == 1, output
    assert "(own/stack.mk or project.mk), replace `prek run --all-files`" in output
    assert "own:PURPOSE.md" in output
    assert "own:a" not in output

    fixed = OWN_LAYER.replace("prek run --all-files", "python3 make/prek_lint.py")
    (own / "stack.mk").write_text(fixed)
    output = make(project, "lint")
    assert_warning_free(output)
    assert output.count("own:a\n") == 1


def test_a_new_hook_directory_is_found_at_once(project: Path) -> None:
    """prek remembers for an hour which directories have hooks; the gate looks again."""
    assert_warning_free(make(project, "lint-core"))
    own = project / "own"
    own.mkdir()
    (own / ".pre-commit-config.yaml").write_text(OWN_HOOKS)
    assert "own:.pre-commit-config.yaml" in make(project, "lint-core", check=False)


def test_other_checkouts_and_ignored_files_stay_out(project: Path) -> None:
    """An agent's worktree, a worktree and a repository elsewhere in the tree, ignored files: each
    holds errors, none is linted, and the main checkout is clean beside an agent's worktree."""
    git(project, "worktree", "add", "--quiet", ".claude/worktrees/agent")
    assert_git_clean(project)
    git(project, "worktree", "add", "--quiet", "python/elsewhere")
    git(project, "init", "--quiet", "docs/nested")
    ignored = project / "python" / "build"
    ignored.mkdir()
    for checkout in (project / ".claude/worktrees/agent", project / "python/elsewhere"):
        (checkout / "python" / "src" / "demo_proj" / "bad.py").write_text(UNUSED_IMPORT)
    for directory in (project / "docs" / "nested", ignored, project / "logs"):
        (directory / "bad.py").write_text(UNUSED_IMPORT)
        (directory / "bad.yaml").write_text("a: [\n")

    assert_warning_free(make(project, "lint-core"))
    assert_warning_free(make(project, "python-lint"))


def test_more_new_files_than_a_command_line_holds(project: Path) -> None:
    many = project / "docs" / ("many-" + "x" * 200)
    many.mkdir()
    for number in range(12_000):  # about 2.9 MB of names; Linux allows 2 MB of arguments
        (many / f"{number:05}.txt").write_text("text\n")
    (many / "last.yaml").write_text("a: [\n")
    output = make(project, "lint-core", check=False)
    assert "Argument list too long" not in output
    assert "last.yaml" in output


def test_a_failing_git_fails_the_lint(project: Path, tmp_path: Path) -> None:
    """Not an empty list of new files, which would pass."""
    real = shutil.which("git")
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\ncase "$*" in *--others*) exit 3 ;; esac\nexec {real} "$@"\n')
    fake.chmod(0o755)
    env = devcontainer_env(project)
    env["PATH"] = f"{fake.parent}{os.pathsep}{env['PATH']}"
    assert "Error 3" in make(project, "lint-core", check=False, env=env)


def test_the_commit_hook_takes_only_what_is_staged(project: Path) -> None:
    """prek as .githooks/pre-commit starts it: a new file lying around is not in the commit."""
    source = project / "python" / "src" / "demo_proj"
    loose = source / "loose.py"
    loose.write_text(UNUSED_IMPORT)
    (source / "staged.py").write_text(CLEAN)
    git(project, "add", str(source / "staged.py"))
    argv = ["prek", "hook-impl", "--hook-dir=.githooks", "--script-version=4"]
    argv += ["--hook-type=pre-commit", "--"]
    done = subprocess.run(
        argv,
        cwd=project,
        env=devcontainer_env(project),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert loose.read_text() == UNUSED_IMPORT


def test_a_release_starts_beside_an_agents_worktree(project: Path, tmp_path: Path) -> None:
    """`make release-pr` refuses a tree that is not clean; it stopped at the agent's worktree."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", str(origin))
    git(project, "remote", "add", "origin", str(origin))
    git(project, "push", "--quiet", "origin", "main")
    git(project, "worktree", "add", "--quiet", ".claude/worktrees/agent")

    def release() -> str:
        argv = ["dk", "release", "pr", "--dry-run"]
        done = subprocess.run(
            argv, cwd=project, env=clean_env(), capture_output=True, text=True, check=False
        )
        return done.stdout + done.stderr

    assert "the tree is not clean" not in release()
    (project / "loose.txt").write_text("text\n")
    assert "the tree is not clean" in release()  # the check does run


def test_this_repo_lints_new_files_the_same_way() -> None:
    """Its own Makefile and .gitignore are not rendered ones."""
    assert "\n\tpython3 make/prek_lint.py\n" in (TEMPLATE / "Makefile").read_text()
    for gitignore in (TEMPLATE / ".gitignore", TEMPLATE / "template" / ".gitignore"):
        assert "/.claude/worktrees/" in gitignore.read_text().splitlines()


@pytest.mark.parametrize(("script", "code"), [("exit 1", 1), ("exit 0", 0)])
def test_a_project_hook_at_the_push_stage_is_part_of_the_lint(
    project: Path, script: str, code: int
) -> None:
    """D228: no git hook runs the push stage, so `make lint` (the script, here on own/) does; a
    layer with no hook at that stage passes (the other tests here)."""
    own_hook(project, script, stages=["pre-push"], pass_filenames=False)
    (project / "own" / "probe").write_text("text\n")
    done = lint_own(project)
    assert done.returncode == code, done.stdout + done.stderr


def test_the_gate_forgives_only_the_kits_own_unmatched_selectors() -> None:
    own = "warning: selector `SKIP=uv-lock` did not match any hooks\n"
    several = (
        "warning: the following selectors did not match any hooks or projects:\n"
        "  - `SKIP=uv-lock`\n  - `SKIP=pyrefly`\n"
    )
    assert_warning_free(own + several)
    for output in (
        "warning: selector `SKIP=misspelled-hook` did not match any hooks\n",
        several.replace("pyrefly", "misspelled-hook"),
        several + "  - `SKIP=misspelled.hook`\n",  # beside the kit's own: the whole block counts
        several + "  - `misspelled`\n",
    ):
        with pytest.raises(AssertionError):
            assert_warning_free(output)


def test_an_explicit_stage_is_kept_and_no_push_run_is_added(project: Path) -> None:
    """D228: a recipe that asks for the push stage itself (`--stage pre-push`) is not given the
    script's own second run, which prek refuses (one `--stage`)."""
    own_hook(project, "exit 0", stages=["pre-push"], pass_filenames=False)
    (project / "own" / "probe").write_text("text\n")
    done = subprocess.run(
        ["python3", "make/prek_lint.py", "own/", "--stage", "pre-push"],
        cwd=project,
        env=devcontainer_env(project),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
