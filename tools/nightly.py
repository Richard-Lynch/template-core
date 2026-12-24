"""One GitHub issue that is open while the nightly full run is red (D178).

.github/workflows/nightly.yml runs this every morning, on the runner itself:

    python3 -m tools.nightly needed   `yes` if there is something to write: only reads
    python3 -m tools.nightly report   open the issue, rewrite it, or close it once a full run passed

What counts is the newest nightly run on main, or a later full run by hand if that passed. One by
hand that failed or was cancelled opens nothing: who started it is looking at it, `make release`
refuses, and the next night tests the same again. Standard library only, and `gh`.
"""

import json
import sys
from datetime import UTC, datetime

from tools.ci_ran import NIGHTLY
from tools.full_run import REPO, GhError, Run, gh, latest

TITLE = "The nightly full run is red or did not run"
# Anyone can open an issue with this title or this text. Only a workflow of this repo can open one
# as this user, and the mark tells it from another workflow's.
AUTHOR = "github-actions[bot]"
MARK = "<!-- template-core: nightly full run -->"
TO_DO = """\
What to do: fix it on main before anything else. If the code was not at fault, `make full-run` runs
what failed again. If only the full run could find the bug, add its combination to the PR set
(`PR_SET` in `tools/select_tests.py`).

This text is rewritten after each red night. The issue is closed when a full run on main passes."""


def newest() -> Run | None:
    """The run that says how main is, finished or not."""
    runs = [
        latest("branch=main", ("schedule",)),
        latest("branch=main&status=success", ("workflow_dispatch",)),
    ]
    return max(filter(None, runs), key=lambda run: str(run["created_at"]), default=None)


def failed_jobs(run: Run) -> str:
    path = f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100"  # of the newest attempt
    rows = json.loads(gh("api", path))["jobs"]
    if not rows:
        return "none started"
    bad = [
        f"`{row['name']}` ({row['conclusion']})"
        for row in rows
        if row["conclusion"] not in {"success", "skipped"}
    ]
    return ", ".join(bad) or "none by name; see the run"


def trouble(run: Run | None) -> str | None:
    """The issue's text; None if the run passed, and also while it is still going."""
    if run is None:
        return f"{MARK}\nNo full run has started on main yet.\n\n{TO_DO}\n"
    old = datetime.now(UTC) - datetime.fromisoformat(str(run["created_at"])) > NIGHTLY
    if old:
        what = f"No nightly full run has started on main since {run['created_at']}. The last one:"
    elif run["status"] == "completed" and run["conclusion"] != "success":
        what = f"The full run on main ended in `{run['conclusion']}`."
    else:
        return None
    facts = [
        f"- Commit: {run['head_sha']}",
        f"- Jobs that did not pass: {failed_jobs(run)}",
        f"- Run: {run['html_url']}",
    ]
    return "\n".join([MARK, what, "", *facts, "", TO_DO, ""])


def own_issue() -> str | None:
    """The API path of the open issue this opened before, if there is one."""
    query = "creator=github-actions%5Bbot%5D&state=open&sort=created&direction=asc&per_page=100"
    for issue in json.loads(gh("api", f"repos/{REPO}/issues?{query}")):
        if issue["user"]["login"] == AUTHOR and str(issue["body"]).startswith(MARK):
            return f"repos/{REPO}/issues/{issue['number']}"
    return None


def passed(run: Run | None) -> bool:
    return run is not None and run["conclusion"] == "success"


def needed() -> bool:
    run = newest()
    return trouble(run) is not None or (passed(run) and own_issue() is not None)


def report() -> None:
    run = newest()
    text, issue = trouble(run), own_issue()
    if text and issue:
        gh("api", "-X", "PATCH", issue, "-f", f"title={TITLE}", "-f", f"body={text}")
        print(f"rewrote {issue}")
    elif text:
        gh("api", f"repos/{REPO}/issues", "-f", f"title={TITLE}", "-f", f"body={text}")
        print("opened an issue")
    elif run and issue and passed(run):
        said = f"A full run on main passed: {run['html_url']} (commit {run['head_sha']})."
        gh("api", f"{issue}/comments", "-f", f"body={said}")
        gh("api", "-X", "PATCH", issue, "-f", "state=closed", "-f", "state_reason=completed")
        print(f"closed {issue}")
    else:
        print("nothing to write any more")


def main(argv: list[str]) -> int:
    if argv not in (["needed"], ["report"]):
        print("usage: python3 -m tools.nightly needed|report", file=sys.stderr)
        return 2
    try:
        if argv == ["report"]:
            report()
        elif needed():
            print("yes")
    except GhError as error:
        # On stderr, since the workflow captures stdout; GitHub reads annotations from both.
        why = " ".join(str(error).split())
        print(f"::error title=The nightly run was not reported::{why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
