"""A pytest plugin (`-p tests.kit.pretend`): real selection, pretended execution.

The run counts as one in a GitHub job, so it is enforced (tests/conftest.py asks after this is
loaded). Every selected test reports what it would after passing, without rendering anything, so
tests/test_gate.py can run the gate's real command lines. PRETEND_SKIP names a combination whose
tests report as skipped; PRETEND_PLAN=pr makes the commit one that needs only the PR set.
"""

import os

import pytest

from tests.kit import github_job
from tests.kit.combinations import COMBINATION, LINTED
from tools import select_tests

LINT_TEST = "test_rendered_project_passes_its_own_lint"

github_job.in_github_job = lambda command_file=github_job.COMMAND_FILE: True
select_tests.ci_plan = lambda: select_tests.Plan(everything=os.environ.get("PRETEND_PLAN") != "pr")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> bool:
    skipped = (COMBINATION, os.environ.get("PRETEND_SKIP")) in item.user_properties
    if item.name.startswith(LINT_TEST):
        item.user_properties.append((LINTED, True))
    report = pytest.TestReport(
        nodeid=item.nodeid,
        location=item.location,
        keywords={},
        outcome="skipped" if skipped else "passed",
        longrepr=(str(item.path), 1, "Skipped: pretended") if skipped else None,
        when="call",
        user_properties=item.user_properties,
    )
    item.ihook.pytest_runtest_logreport(report=report)
    return True
