"""A failed push ends with the steps that failed, the end of their output, and how to repeat each.

https://github.com/Richard-Lynch/template-core/issues/275: prek's report goes to stdout and ends
with every step that passed, so a client that shows stderr, or only the end, had git's `failed to
push some refs` and nothing else. Real pushes of a rendered project to a bare repository, through
its own .githooks and real prek; a stand-in for `pnpm` answers for web/'s tools. The push from the
host through a real devcontainer is tests/test_e2e.py's.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.kit.gate import devcontainer_env, make
from tests.kit.render import commit, git, render

TYPE_ERROR = '"""Bad."""\n\nCOUNT: int = "three"\n'
TSC = "src/bad.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'."
PNPM = f"""\
#!/bin/sh
[ "$2" = tsc ] && [ -f src/bad.ts ] || exit 0
i=0; while [ $i -lt 40 ]; do echo "earlier error $i"; i=$((i + 1)); done
echo "{TSC}"
exit 2
"""
REFUSED = re.compile(r"error: failed to push some refs to .*\n\Z")


class Pushed:
    """A project with a remote, and what a push of its working tree said on each stream."""

    def __init__(self, path: Path, bin_dir: Path) -> None:
        self.path = path
        self.remote = path.parent / f"{path.name}.git"
        env = devcontainer_env(path)
        self.env = env | {"PATH": f"{bin_dir}{os.pathsep}{env['PATH']}"}
        commit(path, "rendered")
        git(path, "init", "--quiet", "--bare", str(self.remote))
        git(path, "remote", "add", "origin", str(self.remote))
        git(path, "push", "--quiet", "origin", "main")  # before the hooks are installed
        git(path, "config", "core.hooksPath", ".githooks")

    def push(self, branch: str, files: dict[str, str], **env: str) -> tuple[int, str, str]:
        """Commit ``files`` on a new ``branch`` from main and push it."""
        git(self.path, "switch", "--quiet", "--create", branch, "main")
        for name, text in files.items():
            (self.path / name).write_text(text)
        commit(self.path, branch)
        done = subprocess.run(
            ["git", "push", "--quiet", "origin", branch],
            cwd=self.path,
            env=self.env | env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (branch in git(self.remote, "branch")) is (done.returncode == 0)
        return done.returncode, done.stdout, done.stderr


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Pushed:
    root = tmp_path_factory.mktemp("push")
    (root / "bin").mkdir()
    (root / "bin" / "pnpm").write_text(PNPM)
    (root / "bin" / "pnpm").chmod(0o755)
    # A library: this repo's venv has every package it imports but hypothesis (its conftest.py's),
    # so its real Pyrefly passes offline.
    out = render(root / "demo-proj", stacks=["python", "web"], kind="library")
    (out / "python" / "tests" / "conftest.py").write_text('"""Nothing."""\n')
    return Pushed(out, root / "bin")


def commands(stderr: str) -> list[str]:
    """The commands at the end of a refused push, right above git's own line."""
    assert REFUSED.search(stderr), stderr
    head, _, tail = REFUSED.sub("", stderr).rpartition("to repeat a step alone:\n")
    assert head, stderr
    return tail.splitlines()


@pytest.mark.parametrize("color", ["never", "always"])
def test_a_failed_push_ends_with_each_failed_step(project: Pushed, color: str) -> None:
    bad = {
        "python/src/demo_proj/bad.py": TYPE_ERROR,
        "web/src/bad.ts": "export const count: number = 'three'\n",
        "docs/bad.yaml": "a: [1\n",
    }
    code, stdout, stderr = project.push(f"all-{color}", bad, PREK_COLOR=color)
    assert code == 1
    steps = ["python:pyrefly", "web:tsc", ".:check-yaml"]
    assert commands(stderr) == [f"  make hook NAME={step}" for step in steps]
    assert "\x1b" not in stderr
    # Each step's own output, its last lines only.
    pyrefly, tsc, yaml = re.split(r"^\S+ failed; its output ends:$", stderr, flags=re.MULTILINE)[1:]
    assert "`Literal['three']` is not assignable to `int`" in pyrefly
    assert TSC in tsc
    assert "earlier error 39" in tsc
    assert "earlier error 20" not in tsc
    assert "docs/bad.yaml: Failed to yaml decode" in yaml
    # prek's report is where it was, whole, with the steps after a failure still run.
    assert "earlier error 0" in stdout
    assert "no leftover copier .rej files" in stdout
    assert ("\x1b" in stdout) is (color == "always")

    # Each command as printed repeats its step, and only that one.
    for command, step, said in zip(
        commands(stderr), steps, ["Literal['three']", TSC, "docs/bad.yaml"], strict=True
    ):
        output = make(project.path, *command.split()[1:], check=False, env=project.env)
        assert said in output, step
        assert re.findall(r"- hook id: (.+)", output) == [step.partition(":")[2]]
        assert "Passed" not in output
        assert "Error 1" in output  # make's


def test_a_push_that_passes_says_what_prek_says(project: Pushed) -> None:
    code, stdout, stderr = project.push("clean", {"python/src/demo_proj/good.py": '"""Good."""\n'})
    assert (code, stderr) == (0, ""), stdout + stderr
    assert re.search(r"pyrefly\.+Passed", stdout)
    assert "make hook" not in stdout


def test_a_type_error_passes_the_commit_and_not_the_push(project: Pushed) -> None:
    """What the docs say (https://github.com/Richard-Lynch/template-core/issues/299)."""
    git(project.path, "switch", "--quiet", "--create", "typed", "main")
    (project.path / "python" / "src" / "demo_proj" / "bad.py").write_text(TYPE_ERROR)
    git(project.path, "add", "--all")
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "typed"],
        cwd=project.path,
        env=project.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ruff check" in done.stdout + done.stderr  # the hooks ran
    assert "pyrefly" not in done.stdout + done.stderr
    code, _, stderr = project.push("typed-push", {"python/src/demo_proj/bad.py": TYPE_ERROR})
    assert code == 1
    assert commands(stderr) == ["  make hook NAME=python:pyrefly"]


def test_a_repo_with_only_the_cores_hooks(tmp_path: Path) -> None:
    """prek prints no project headings there, and indents less."""
    out = render(tmp_path / "demo-proj", stacks=["db"])
    core = Pushed(out, tmp_path)
    code, _, stderr = core.push("bad", {"docs/bad.yaml": "a: [1\n"})
    assert code == 1
    assert "docs/bad.yaml: Failed to yaml decode" in stderr
    assert commands(stderr) == ["  make hook NAME=.:check-yaml"]
