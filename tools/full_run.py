"""The full run: every combination and every end-to-end test on one commit (D156).

.github/workflows/ci.yml is one when it was started by its nightly schedule or by hand. Usage, on
the host, through make (it reads and starts runs with `gh`, as you):

- `make full-run`: start one on main's newest commit, unless that commit has one. Every failed run
  on the commit is run again in place, older ones too: `dk release tag` wants them all green, so a
  newer run that passed would not help.
- `make release` first asks `require`: it refuses unless the newest full run on HEAD passed.

CI's last job reads `latest` too, to say on every PR when the last full run on main failed, and
tools/nightly.py, to open an issue. GitHub itself refuses a `v*` tag on a commit without the
`full run` status that ci.yml gives one here (D178).
"""

import json
import subprocess
import sys

from tools.select_tests import FULL_RUNS, ROOT

REPO = "Richard-Lynch/template-core"
WORKFLOW = "ci.yml"
DK_READS = "databaseId,conclusion,url"  # of the runs `dk release tag` lists for a commit

type Run = dict[str, object]


class GhError(Exception):
    """`gh` failed: its message."""


def gh(*args: str) -> str:
    """Gh's stdout.

    Raises:
        GhError: it failed, or isn't there.
    """
    try:
        done = subprocess.run(["gh", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        msg = "gh is not installed"
        raise GhError(msg) from None
    if done.returncode != 0:
        msg = f"gh {' '.join(args)}: {done.stderr.strip()}"
        raise GhError(msg)
    return done.stdout


def latest(query: str, events: tuple[str, ...] = FULL_RUNS) -> Run | None:
    """The newest full run that matches ``query`` (GitHub's filters, `head_sha=` say)."""
    found: list[Run] = []
    for event in events:
        path = f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?per_page=1&event={event}&{query}"
        found += json.loads(gh("api", path))["workflow_runs"]
    return max(found, key=lambda run: str(run["created_at"]), default=None)


def refusal(commit: str) -> str | None:
    """Why ``commit`` may not be released; None if its newest full run passed."""
    run = latest(f"head_sha={commit}")
    if run is None:
        return f"no full run on {commit[:12]}: start one with `make full-run`, then retry"
    if run["status"] != "completed":
        return f"the full run on {commit[:12]} has not finished: {run['html_url']}"
    if run["conclusion"] != "success":
        return (
            f"the full run on {commit[:12]} ended in {run['conclusion']}: {run['html_url']} "
            "(fix it on main, or `make full-run` to run what failed again)"
        )
    return None


def require() -> str | None:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    why = refusal(commit)
    if why is None:
        print(f"the full run on {commit[:12]} passed")
    return why


def start() -> None:
    commit = gh("api", f"repos/{REPO}/commits/main", "--jq", ".sha").strip()
    listed = gh("run", "list", "-R", REPO, "--commit", commit, "--json", DK_READS)
    red = [r for r in json.loads(listed) if r["conclusion"] not in {"", "success"}]
    for one in red:
        gh("run", "rerun", str(one["databaseId"]), "-R", REPO, "--failed")
        print(f"running what failed on main ({commit[:12]}) again: {one['url']}")
    run = latest(f"head_sha={commit}")
    if run is None:
        gh("workflow", "run", WORKFLOW, "-R", REPO, "--ref", "main")
        print(f"started a full run on main ({commit[:12]}):")
        print(f"https://github.com/{REPO}/actions/workflows/{WORKFLOW}")
    elif not red and run["status"] != "completed":
        print(f"main ({commit[:12]}) has one running: {run['html_url']}")
    elif not red:
        print(f"main ({commit[:12]}) has one that passed: {run['html_url']}")


def main(argv: list[str]) -> int:
    if argv not in (["require"], ["start"]):
        print("usage: python3 -m tools.full_run require|start", file=sys.stderr)
        return 2
    try:
        why = require() if argv == ["require"] else start()
    except GhError as error:
        why = str(error)  # what can't be read hasn't passed
    if why is not None:
        print(f"full run: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
