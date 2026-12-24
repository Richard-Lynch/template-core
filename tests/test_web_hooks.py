"""web/run_hook.py: a web hook that fails says with what status or signal.

https://github.com/Richard-Lynch/template-core/issues/290: prek reports a hook killed by a signal as
`exit code: 1`, with no output. A rendered project's own `make web-lint` runs its real hooks here,
through prek, with a stand-in for `pnpm` that does what each test needs of ESLint; the real ESLint's
report through the same hooks is tests/test_web_module.py's.
"""

import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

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
    assert "If there is no report above, the tool ended without printing one" in output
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


def start(web: Path, *command: str) -> subprocess.Popen[str]:
    """The helper itself, with each of its streams apart."""
    return subprocess.Popen(
        [sys.executable, "run_hook.py", *command],
        cwd=web / "web",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_the_command_has_the_helpers_own_streams(web: Path) -> None:
    helper = start(web, "sh", "-c", "cat; echo problem >&2; exit 3")
    out, err = helper.communicate("typed")
    assert out == "typed"
    assert err.startswith("problem\nrun_hook.py: exit status 3: sh -c ")
    assert helper.returncode == 3


def test_a_status_over_128_is_not_called_a_signal(web: Path) -> None:
    helper = start(web, "sh", "-c", "exit 137")
    _, err = helper.communicate()
    assert "exit status 137, which usually means SIGKILL: " in err
    assert "ended by" not in err
    assert "did not finish" not in err
    assert helper.returncode == 137


def test_a_command_that_cannot_start_says_so(web: Path) -> None:
    helper = start(web, "no-such-tool")
    _, err = helper.communicate()
    assert err.startswith("run_hook.py: could not start the command: ")
    assert "no-such-tool" in err
    assert "Traceback" not in err
    assert helper.returncode == 127


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("polite", [True, False])
def test_a_cancelled_command_is_not_left_running(
    web: Path, number: signal.Signals, *, polite: bool
) -> None:
    """Also one that ends with status 0 when told to stop: the check did not pass."""
    code = "import os, signal, sys, time; "
    action = "lambda *_: sys.exit(0)" if polite else "signal.SIG_DFL"
    code += f"signal.signal({int(number)}, {action}); print(os.getpid(), flush=True); "
    helper = start(web, sys.executable, "-c", code + "time.sleep(120)")
    assert helper.stdout
    pid = int(helper.stdout.readline())
    helper.send_signal(number)  # to the helper alone
    _, err = helper.communicate(timeout=60)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert err == ""
    assert helper.returncode == 128 + number
