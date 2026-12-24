"""web/run_hook.py: a web hook that is killed, or fails without a word, says so.

https://github.com/Richard-Lynch/template-core/issues/290: prek reports a hook killed by a signal as
`exit code: 1`, with no output. A rendered project's own `make web-lint` runs its real hooks here,
through prek, with a stand-in for `pnpm` that does what each test needs of ESLint; the real ESLint's
report through the same hooks is tests/test_web_module.py's.
"""

import importlib
import os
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
    assert "run_hook.py: the command failed and printed nothing (exit status 1)." in output
    assert "command (in web/): pnpm exec eslint --max-warnings 0 --no-warn-ignored " in output
    assert "try: run that command by itself" in output
    assert "- exit code: 1" in output
    assert "Error 1" in output  # make's: still a failure


@pytest.mark.parametrize("said", ["", "echo half a report; "])
def test_a_signal_is_named(lint: Lint, said: str) -> None:
    """As the kernel's out-of-memory killer does it, whether or not ESLint had printed anything."""
    output = lint(f"{said}kill -KILL $$")
    nothing = "" if said else " and printed nothing"
    assert f"run_hook.py: the command was killed by SIGKILL{nothing} (exit status 137)." in output
    assert "memory" in output
    assert "- exit code: 137" in output
    assert ("half a report" in output) is bool(said)
    assert "Error 1" in output


@pytest.mark.parametrize("color", ["never", "always"])
def test_a_lint_error_is_eslints_own_report(lint: Lint, tmp_path: Path, color: str) -> None:
    """Unchanged and alone, and on a terminal when prek gives the hook one (it does for colour)."""
    report = tmp_path / "report"
    report.write_text(REPORT)
    output = lint(f"[ -t 1 ] && echo on a terminal; cat {report}; exit 1", color)
    assert ("on a terminal" in output) is (color == "always")
    assert stripped(REPORT) in stripped(output)
    assert "run_hook.py" not in output
    assert "Error 1" in output


def test_success_is_quiet(lint: Lint) -> None:
    output = lint("echo nothing to see")
    assert "nothing to see" not in output
    assert "run_hook.py" not in output
    assert "Error" not in output


def test_out_of_memory_is_told_from_another_kill(
    web: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The container's count of processes the kernel killed for memory went up during the run."""
    monkeypatch.syspath_prepend(web / "web")
    run_hook = importlib.import_module("run_hook")
    events = web.parent / "memory.events"
    events.write_text("oom 1\noom_kill 2\n")
    monkeypatch.setattr(run_hook, "CGROUP_EVENTS", events)
    assert run_hook.oom_kills() == 2
    events.unlink()
    assert run_hook.oom_kills() == 0
    killed = run_hook.explain(["eslint"], 137, printed=False, out_of_memory=True)
    assert "cause: out of memory" in killed
    other = run_hook.explain(["eslint"], 137, printed=False, out_of_memory=False)
    assert "cause: not known" in other
