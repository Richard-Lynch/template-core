"""A refused push says on stderr, where git's own error goes, which steps failed and why.

https://github.com/Richard-Lynch/template-core/issues/275: prek's report went to stdout, so a client
that shows only stderr had git's `failed to push some refs` and nothing else. Real pushes of a
rendered project to a bare repository, through its own .githooks and real prek; a stand-in for
`pnpm` answers for web/'s tools. The push from the host through a real devcontainer is
tests/test_e2e.py's.
"""

import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.kit.gate import devcontainer_env, make
from tests.kit.render import commit, git, render

TYPE_ERROR = '"""Bad."""\n\nCOUNT: int = "three"\n'
TSC = "src/bad.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'."
PNPM = f"""\
#!/bin/sh
[ "$2" = tsc ] && [ -f src/bad.ts ] || exit 0
echo "{TSC}"
exit 2
"""
END = re.compile(
    r"\npre-push: refused: see what failed above; `make check` runs the same checks"
    r"\nerror: failed to push some refs to .*\n\Z"
)
FAILED = re.compile(r"\.Failed\n *- hook id: (.+)\n")
DEADLINE_S = 120
BAD_PYTHON = {"python/src/demo_proj/bad.py": TYPE_ERROR}
GOOD_PYTHON = {"python/src/demo_proj/good.py": '"""Good."""\n'}


def bounded(
    argv: list[str], cwd: Path, env: dict[str, str], stdin: str = ""
) -> tuple[int, str, str]:
    """Run it, and kill it with everything it started if it isn't done, output closed, in time."""
    with subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(stdin, timeout=DEADLINE_S)
        except BaseException:
            os.killpg(process.pid, signal.SIGKILL)
            raise
    return process.returncode, stdout, stderr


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

    def branch(self, name: str, files: dict[str, str]) -> str:
        """Commit ``files`` on a new branch from main; the commit."""
        git(self.path, "switch", "--quiet", "--create", name, "main")
        for path, text in files.items():
            (self.path / path).write_text(text)
        return commit(self.path, name)

    def push(self, name: str, files: dict[str, str], **env: str) -> tuple[int, str, str]:
        """Push such a branch: it reaches the remote if, and only if, git says so."""
        self.branch(name, files)
        argv = ["git", "push", "--quiet", "origin", name]
        code, stdout, stderr = bounded(argv, self.path, self.env | env)
        assert (name in git(self.remote, "branch").split()) is (code == 0)
        return code, stdout, stderr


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


def test_a_refused_push_names_every_failed_step(project: Pushed) -> None:
    bad = BAD_PYTHON | {"web/src/bad.ts": "export const x = 1;\n", "docs/bad.yaml": "a: [1\n"}
    code, stdout, stderr = project.push("all", bad)
    assert (code, stdout) == (1, "")
    assert END.search(stderr), stderr
    assert FAILED.findall(stderr) == ["pyrefly", "tsc", "check-yaml"]
    assert "`Literal['three']` is not assignable to `int`" in stderr
    assert TSC in stderr
    assert "docs/bad.yaml: Failed to yaml decode" in stderr


def test_a_push_that_passes_prints_the_report_alone(project: Pushed) -> None:
    code, stdout, stderr = project.push("clean", GOOD_PYTHON)
    assert (code, stdout) == (0, ""), stderr
    assert re.search(r"pyrefly\.+Passed", stderr)
    assert "pre-push:" not in stderr


def test_a_type_error_passes_the_commit_and_not_the_push(project: Pushed) -> None:
    """What the docs say (https://github.com/Richard-Lynch/template-core/issues/299)."""
    git(project.path, "switch", "--quiet", "--create", "typed", "main")
    (project.path / "python" / "src" / "demo_proj" / "bad.py").write_text(TYPE_ERROR)
    git(project.path, "add", "--all")
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    code, *streams = bounded(["git", *identity, "commit", "-m", "typed"], project.path, project.env)
    said = "".join(streams)
    assert code == 0, said
    assert "ruff check" in said  # the hooks ran
    assert "pyrefly" not in said
    code, _, stderr = project.push("typed-push", BAD_PYTHON)
    assert code == 1
    assert FAILED.findall(stderr) == ["pyrefly"]


@pytest.mark.parametrize("closed", [">&-", "2>&-", ">&- 2>&-"])
def test_a_closed_stream_changes_no_verdict(project: Pushed, closed: str) -> None:
    """git gives a hook open streams; another caller may not."""
    name = f"closed-{closed.count('-')}-{closed[0]}"
    for kind, files, want in (("good", GOOD_PYTHON, 0), ("bad", BAD_PYTHON, 1)):
        sha = project.branch(f"{name}-{kind}", files)
        refs = f"refs/heads/x {sha} refs/heads/x {'0' * 40}\n"
        hook = [sys.executable, ".githooks/pre-push", "origin", str(project.remote)]
        argv = ["sh", "-c", f'"$@" {closed}', "sh", *hook]
        code, stdout, stderr = bounded(argv, project.path, project.env, refs)
        assert code == want, stdout + stderr
        if closed != ">&- 2>&-":  # on the stream that is left
            assert FAILED.findall(stdout + stderr) == ["pyrefly"] * want


def test_make_check_runs_what_only_a_push_runs(project: Pushed) -> None:
    """The closing line says so. Every other step is `make lint`'s too."""
    gate = make(project.path, "--dry-run", "check")
    only = []
    for config in project.path.glob("*/.pre-commit-config.yaml"):
        for repo in yaml.safe_load(config.read_text())["repos"]:
            only += [h["entry"] for h in repo["hooks"] if h.get("stages") == ["pre-push"]]
    assert len(only) == 2
    for entry in only:
        assert " ".join(entry.split()[-2:]) in gate


CONFIG = ".pre-commit-config.yaml"
# Two hooks that prek runs at once: it can't tell which one changed the file, so it names both.
SAME_PRIORITY = """\
repos:
  - repo: local
    hooks:
      - {id: looks, name: only looks, entry: "true", language: system, priority: 5}
      - id: rewrites
        name: rewrites a note
        entry: sh -c 'echo more >> docs/note.md'
        language: system
        pass_filenames: false
        priority: 5
"""


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({"docs/bad.yaml": "a: [1\n"}, [r"- hook id: check-yaml", r"bad\.yaml: Failed to yaml"]),
        (
            {CONFIG: SAME_PRIORITY, "docs/note.md": "# Note\n"},
            [r"Files were modified by following hooks\.+Failed", "only looks", "rewrites a note"],
        ),
        ({CONFIG: "repos: []\n"}, ["No hooks found"]),
    ],
    ids=["a step", "same priority", "no hooks"],
)
def test_a_repo_with_only_the_cores_hooks(
    tmp_path: Path, files: dict[str, str], said: list[str]
) -> None:
    core = Pushed(render(tmp_path / "demo-proj", stacks=["db"]), tmp_path)
    code, stdout, stderr = core.push("bad", files)
    assert (code, stdout) == (1, "")
    for reason in said:
        assert re.search(reason, stderr), stderr
    assert END.search(stderr), stderr
