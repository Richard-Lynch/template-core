"""Which option combinations a test run executed, and whether CI's gate executed them all (D153).

Each test says what it ran as data on its report (`user_properties`), which xdist carries to the
controller unchanged. The test id is no source for it: xdist rewrites ids.

In a GitHub job, a run that leaves a combination out fails, however that came about: a lost
`CI=true`, another target, narrower arguments, skipped tests. Whether this is such a job is read
from more than the `CI=true` that picks the full run: devcontainers/ci mounts GitHub's command files
into the container, whatever the command does to its environment.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from tests.kit.tiers import Combo

COMBINATION = "combination"
LINTED = "linted"
GITHUB_MOUNT = Path("/mnt/github")
# The one run in a GitHub job that is not the gate: `make e2e`'s marker expression.
E2E_RUN = "e2e or ci_contract"


def github_signals(environ: Mapping[str, str], mount: Path = GITHUB_MOUNT) -> list[str]:
    """What shows that this process runs in a GitHub job's devcontainer; empty anywhere else."""
    found = [name for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY") if environ.get(name)]
    if environ.get("CI", "").lower() not in {"", "0", "false"}:
        found.append("CI")
    return found + ([str(mount)] if mount.is_dir() else [])


class Combinations:
    """A pytest plugin for the controller: records, reports and, for CI's gate, enforces."""

    def __init__(self, combos: Sequence[Combo], *, gate: bool) -> None:
        self.ids = [combo.id for combo in combos]
        self.full_lint = [combo.id for combo in combos if combo.full_lint]
        self.gate = gate
        self.ran: set[str] = set()
        self.linted: set[str] = set()
        self.skipped: set[str] = set()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        data = dict(report.user_properties)
        combination = str(data.get(COMBINATION, ""))
        if not combination:
            return
        if report.skipped:
            self.skipped.add(combination)
        elif report.when == "call":
            self.ran.add(combination)
            if LINTED in data:
                self.linted.add(combination)

    def missing(self) -> list[str]:
        """What a full run would have executed and this one did not."""
        found = [f"not run: {i}" for i in self.ids if i not in self.ran]
        return found + [f"not linted: {i}" for i in self.full_lint if i not in self.linted]

    def lines(self) -> list[str]:
        """The end of a run: which combinations it executed, by name."""
        ran = [i for i in self.ids if i in self.ran]
        total = len(self.ids)
        more = "" if len(ran) == total else "; `make test-full` runs them all"
        if len(ran) == 1:
            lines = [f"option combinations: ran 1 of {total} ({ran[0]}){more}"]
        else:
            count = f"all {total}" if len(ran) == total else f"{len(ran)} of {total}"
            lines = [f"option combinations: ran {count}{more}", *(f"  {i}" for i in ran)]
        only_skipped = [i for i in self.ids if i in self.skipped - self.ran]
        return lines + [f"  skipped, not run: {i}" for i in only_skipped]

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if self.gate and self.missing():
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        for line in self.lines():
            terminalreporter.write_line(line)
        if self.gate and (missing := self.missing()):
            terminalreporter.write_line(
                "ERROR: this is CI's gate, which must run every combination, and it did not. Check "
                "what it was given: CI=true, `make check`, no ARGS (tests/kit/combinations.py)",
                red=True,
            )
            for line in missing:
                terminalreporter.write_line(f"  {line}", red=True)
