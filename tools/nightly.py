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
from collections.abc import Callable
from datetime import UTC, datetime

from tools.ci_ran import NIGHTLY
from tools.full_run import REPO, GhError, Run, gh, latest

# Anyone can open an issue with this title or this text. Only a workflow of this repo can open one
# as this user. The title or the mark tells it from another workflow's, so that a person who edits
# one of them doesn't cause a second issue.
AUTHOR = "github-actions[bot]"
TITLE = "The nightly full run is red or did not run"
MARK = "<!-- template-core: nightly full run -->"
TO_DO = """\
What to do: fix it on main before anything else. If the code was not at fault, `make full-run` runs
what failed again. If only the full run could find the bug, add its combination to the PR set
(`PR_SET` in `tools/select_tests.py`).

This text is rewritten after each red night. The issue is closed when a full run on main passes."""


def select_run(scheduled: Run | None, manual: Run | None) -> Run | None:
    """Choose the newest scheduled run or successful manual recovery."""
    return max(
        filter(None, (scheduled, manual)), key=lambda run: str(run["created_at"]), default=None
    )


def newest(
    state: str = "", read: Callable[[str], str] | None = None, branch: str = "main"
) -> Run | None:
    """The newest nightly run on main, or a later run by hand that passed."""

    def query(filters: str, events: tuple[str, ...]) -> Run | None:
        if read is None:
            return latest(filters, events)
        found: list[Run] = []
        for event in events:
            path = f"repos/{REPO}/actions/workflows/ci.yml/runs?per_page=1&event={event}&{filters}"
            found.extend(json.loads(read(path))["workflow_runs"])
        return max(found, key=lambda run: str(run["created_at"]), default=None)

    return select_run(
        query(f"branch={branch}{state}", ("schedule",)),
        query(f"branch={branch}&status=success", ("workflow_dispatch",)),
    )


def pages(path: str) -> list:
    """Every page of a list on GitHub."""
    return json.loads(gh("api", "--paginate", "--slurp", path))


def failed_jobs(run: Run) -> str:
    path = f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100"  # of the newest attempt
    rows = [row for page in pages(path) for row in page["jobs"]]
    if not rows:
        return "none started"
    bad = [
        f"`{row['name']}` ({row['conclusion']})"
        for row in rows
        if row["conclusion"] not in {"success", "skipped"}
    ]
    return ", ".join(bad) or "none by name; see the run"


def decision(started: Run | None, ended: Run | None, now: datetime) -> str:
    """The issue state for the latest started and completed full runs."""
    if started is None or now - datetime.fromisoformat(str(started["created_at"])) > NIGHTLY:
        return "open"
    if ended and ended["conclusion"] != "success":
        return "open"
    if ended and ended["id"] == started["id"]:
        return "closed"
    return ""


def judge() -> tuple[str, str]:
    """The state the issue should have, `open` or `closed`, and its text; "" to leave it alone."""
    started, ended = newest(), newest("&status=completed")
    now = datetime.now(UTC)
    state = decision(started, ended, now)
    if started is None:
        return "open", f"{MARK}\nNo full run has started on main yet.\n\n{TO_DO}\n"
    if state == "closed":
        assert ended is not None
        said = f"A full run on main passed: {ended['html_url']} (commit {ended['head_sha']})."
        return "closed", f"{MARK}\n{said}\n"
    if not state:
        return "", ""
    if now - datetime.fromisoformat(str(started["created_at"])) > NIGHTLY:
        run, since = started, started["created_at"]
        what = f"No nightly full run has started on main since {since}. The last one:"
    else:
        assert ended is not None
        run, what = ended, f"The full run on main ended in `{ended['conclusion']}`."
    facts = [
        f"- Commit: {run['head_sha']}",
        f"- Jobs that did not pass: {failed_jobs(run)}",
        f"- Run: {run['html_url']}",
    ]
    return "open", "\n".join([MARK, what, "", *facts, "", TO_DO, ""])


def own_issue() -> str | None:
    """The API path of the open issue this opened before, if there is one."""
    query = "creator=github-actions%5Bbot%5D&state=open&sort=created&direction=asc&per_page=100"
    for page in pages(f"repos/{REPO}/issues?{query}"):
        for issue in page:
            ours = issue["title"] == TITLE or MARK in (issue["body"] or "")
            if issue["user"]["login"] == AUTHOR and ours:
                return f"repos/{REPO}/issues/{issue['number']}"
    return None


def needed() -> bool:
    state, _ = judge()
    return state == "open" or (state == "closed" and own_issue() is not None)


def report() -> None:
    state, text = judge()
    issue = own_issue()
    says = ("-f", f"title={TITLE}", "-f", f"body={text}")
    if state and issue:
        gh("api", "-X", "PATCH", issue, *says, "-f", f"state={state}")
        print(f"{issue} is {state} and up to date")
    elif state == "open":
        gh("api", f"repos/{REPO}/issues", *says)
        print("opened an issue")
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
