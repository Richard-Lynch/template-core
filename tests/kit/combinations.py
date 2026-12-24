"""Which option combinations a test run executed, and whether CI's gate executed them all (D153).

tests/conftest.py puts each test's combination on it as data (`user_properties`), which its reports
carry to the controller unchanged. The test id is no source for it: some xdist versions rewrite ids.
A test whose fixture rendered its combination says so too, so the run ends with the number of
renders: more than one per combination means its tests did not stay on one worker (D155).

In a GitHub job (tests/kit/github_job.py) a run that leaves a combination out fails, unless its
command says it is not the gate (`--not-the-gate`). That catches coverage lost by accident: a bumped
workflow, another target, a filter left in. It is no defence against someone removing it on purpose.
"""

from collections import Counter
from collections.abc import Sequence

import pytest

from tests.kit.tiers import Combo

COMBINATION = "combination"
LINTED = "linted"
RENDERED = "rendered"


class Combinations:
    """A pytest plugin for the controller: records, reports and, for CI's gate, enforces."""

    def __init__(self, combos: Sequence[Combo], *, gate: bool) -> None:
        self.ids = [combo.id for combo in combos]
        self.full_lint = [combo.id for combo in combos if combo.full_lint]
        self.gate = gate
        self.ran: set[str] = set()
        self.linted: set[str] = set()
        self.skipped: set[str] = set()
        self.renders: Counter[str] = Counter()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        data = dict(report.user_properties)
        combination = str(data.get(COMBINATION, ""))
        if not combination:
            return
        if report.when == "setup" and RENDERED in data:
            self.renders[combination] += 1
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
        if self.renders:
            count = f"{self.renders.total()} renders of {len(self.renders)} combinations"
            again = [f"  rendered {n} times: {i}" for i, n in self.renders.items() if n > 1]
            lines += [f"  {count}", *again]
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
                "what it was given: `make check`, no ARGS (tests/kit/combinations.py)",
                red=True,
            )
            for line in missing:
                terminalreporter.write_line(f"  {line}", red=True)
