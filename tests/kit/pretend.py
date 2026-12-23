"""A pytest plugin (`-p tests.kit.pretend`): real selection, pretended execution.

Every selected test reports what it would after passing, without rendering anything, so
tests/test_gate.py can run the gate's real command lines. PRETEND_SKIP names a combination whose
tests report as skipped.
"""

import os

import pytest

from tests.kit.combinations import COMBINATION, LINTED
from tests.kit.tiers import Combo

LINT_TEST = "test_rendered_project_passes_its_own_lint"


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> bool:
    callspec = getattr(item, "callspec", None)
    combo = callspec.params.get("project") if callspec else None
    data: list[tuple[str, object]] = []
    skipped = False
    if isinstance(combo, Combo):
        data.append((COMBINATION, combo.id))
        skipped = combo.id == os.environ.get("PRETEND_SKIP")
        if item.name.startswith(LINT_TEST) and not skipped:
            data.append((LINTED, True))
    report = pytest.TestReport(
        nodeid=item.nodeid,
        location=item.location,
        keywords={},
        outcome="skipped" if skipped else "passed",
        longrepr=(str(item.path), 1, "Skipped: pretended") if skipped else None,
        when="call",
        user_properties=data,
    )
    item.ihook.pytest_runtest_logreport(report=report)
    return True
