"""web/run_hook.py: a web hook that fails says with what status or signal.

https://github.com/Richard-Lynch/template-core/issues/290: prek reports a hook killed by a signal as
`exit code: 1`, with no output. A rendered project's own `make web-lint` runs its real hooks here,
through prek, with a stand-in for `pnpm` that does what each test needs of ESLint; the real ESLint's
report through the same hooks is tests/test_web_module.py's.
"""

import contextlib
import importlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from tests.kit.gate import devcontainer_env, make
from tests.kit.render import commit, render

REPORT = """
/repo/web/src/App.tsx
  3:7  error  'x' is assigned a value but never used  no-unused-vars

1 problem (1 error, 0 warnings)
"""
type Lint = Callable[..., str]


def stripped(text: str) -> str:
    """Without prek's indent; blank lines stay, so an added one shows."""
    return "\n".join(line.strip() for line in text.strip().splitlines())


@pytest.fixture(scope="module")
def web(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("hooks") / "demo-proj", stacks=["web"])
    commit(out, "rendered")
    return out


@pytest.fixture
def lint(web: Path, tmp_path: Path) -> Lint:
    """`make web-lint` with this shell script for ESLint; the output."""

    def run(eslint: str, color: str = "never") -> str:
        pnpm = tmp_path / "pnpm"
        pnpm.write_text(f'#!/bin/sh\n[ "$2" = eslint ] || exit 0\n{eslint}\n')
        pnpm.chmod(0o755)
        env = devcontainer_env(web)
        env |= {"PATH": f"{tmp_path}{os.pathsep}{env['PATH']}", "PREK_COLOR": color}
        return make(web, "web-lint", check=False, env=env)

    return run


def test_every_web_hook_runs_under_it(web: Path) -> None:
    config = yaml.safe_load((web / "web" / ".pre-commit-config.yaml").read_text())
    entries = [hook["entry"] for repo in config["repos"] for hook in repo["hooks"]]
    assert entries
    assert [e for e in entries if not e.startswith("python3 run_hook.py pnpm ")] == []


def test_a_silent_failure_is_explained(lint: Lint) -> None:
    output = lint("exit 1")
    want = "run_hook.py: exit status 1: pnpm exec eslint --max-warnings 0 --no-warn-ignored "
    assert want in output
    assert "If there is no report above, the tool ended without one" in output
    assert "- exit code: 1\n" in output
    assert "Error 1" in output  # make's: still a failure


def test_a_signal_is_named(lint: Lint) -> None:
    output = lint("kill -KILL $$")  # as the kernel does it when memory runs out
    assert "run_hook.py: ended by SIGKILL (exit status 137), so it did not finish: pnpm" in output
    assert "- exit code: 137\n" in output
    assert "Error 1" in output


@pytest.mark.parametrize("color", ["never", "always"])
def test_a_lint_error_is_eslints_own_report(lint: Lint, tmp_path: Path, color: str) -> None:
    """Unchanged, then two lines; on a terminal if prek gives the hook one (it does for colour)."""
    report = tmp_path / "report"
    report.write_text(REPORT)
    output = lint(f"[ -t 1 ] && echo on a terminal; cat {report}; exit 1", color)
    assert ("on a terminal" in output) is (color == "always")
    assert f"{stripped(REPORT)}\nrun_hook.py: exit status 1: pnpm" in stripped(output)
    assert "Error 1" in output


def test_success_is_quiet(lint: Lint) -> None:
    output = lint("echo nothing to see")
    assert "nothing to see" not in output
    assert "run_hook.py" not in output
    assert "Error" not in output


def helper(web: Path, *command: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    """The helper itself, with each of its streams apart."""
    return subprocess.run(
        [sys.executable, "run_hook.py", *command],
        cwd=web / "web",
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_the_command_has_the_helpers_own_streams(web: Path) -> None:
    done = helper(web, "sh", "-c", "cat; echo problem >&2; exit 3", stdin="typed")
    assert done.stdout == "typed"
    assert done.stderr.startswith("problem\nrun_hook.py: exit status 3: sh -c ")
    assert done.returncode == 3


def test_a_status_over_128_is_not_called_a_signal(web: Path) -> None:
    done = helper(web, "sh", "-c", "exit 137")
    assert "exit status 137, which usually means SIGKILL: " in done.stderr
    assert "ended by" not in done.stderr
    assert "did not finish" not in done.stderr
    assert done.returncode == 137


def test_a_command_that_cannot_start_says_so(web: Path) -> None:
    done = helper(web, "no-such-tool", "--flag")
    want = "run_hook.py: exit status 127, could not start: no-such-tool --flag\n"
    assert done.stderr.startswith(want)
    assert "No such file" in done.stderr
    assert "Traceback" not in done.stderr
    assert done.returncode == 127


@pytest.fixture
def run_hook(web: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(web / "web")
    return importlib.import_module("run_hook")


ROSE = ("10", "11")


@pytest.mark.parametrize("counts", [ROSE, ("10", "10"), ("10", "9"), ("10", ""), ("", "11")])
def test_a_memory_kill_is_mentioned_only_if_the_count_rose(
    run_hook: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    counts: tuple[str, str],
) -> None:
    events = tmp_path / "memory.events"
    events.write_text(f"oom 5\noom_kill {counts[0]}\n")
    monkeypatch.setattr(run_hook, "EVENTS", events)
    assert run_hook.main(["sh", "-c", f"echo 'oom_kill {counts[1]}' > {events}; exit 1"]) == 1
    assert ("the kernel killed a process" in capfd.readouterr().err) is (counts == ROSE)


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_a_cancel_from_the_terminal_ends_both(
    web: Path, tmp_path: Path, number: signal.Signals
) -> None:
    """A terminal's Ctrl-C goes to the whole process group. prek itself signals no hook."""
    ready = tmp_path / "ready"
    process = subprocess.Popen(
        [sys.executable, "run_hook.py", "sh", "-c", f"echo > {ready}; exec sleep 120"],
        cwd=web / "web",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 60
        while not ready.exists():
            assert time.monotonic() < deadline, "the command never started"
            time.sleep(0.05)
        os.killpg(process.pid, number)
        _, err = process.communicate(timeout=60)  # until neither holds the pipes
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=60)
    assert "Traceback" not in err
    assert process.returncode != 0
