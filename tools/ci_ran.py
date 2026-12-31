"""Whether a CI run did what tools/select_tests.py chose for it, judged from outside the container.

Everything CI tests runs in the devcontainer, through one shared action. A version of that action
that ran nothing would leave every job green. So what runs in the container leaves a record in its
job's log, one line of JSON after RECORD, and the last job of ci.yml, which uses no container, reads
those logs and compares (D156). It fails when a part that was chosen left no record.

    python3 -m tools.ci_ran done <target> <start>   at the end of `make check` and `make audit`:
                                                    a record in CI; elsewhere the time it took
    python3 -m tools.ci_ran relied                  ci.yml's first job on a merge to main: the id of
                                                    the run that already tested this very content,
                                                    if there is one (D158)
    python3 -m tools.ci_ran verify                  ci.yml's last job; with RELIED_ON set, it asks
                                                    again whether there is such a run

`verify` also reads the dates of the accepted audit advisories (D169): it warns once one has passed,
and a full run fails when that was over a week ago.

pytest's own record is written by tests/kit/combinations.py. Standard library only, and `gh`.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from tests.kit.github_job import in_github_job
from tools import full_run
from tools.full_run import GhError, gh
from tools.select_tests import E2E, FULL_RUNS, PARTS, PR_SET, ROOT, Plan, changed_by_head, ci_plan

RECORD = "template-core ran: "
# A line of its own, after the time GitHub puts before each: not one quoted in other output.
FOUND = re.compile(r"^(?:\S+Z )?" + re.escape(RECORD) + r"(\{.*\})\s*$", re.MULTILINE)
COMBOS_FILE = ROOT / "tests" / "kit" / "combos.json"
LOCAL_TARGET = 120  # seconds, `make check` on a person's machine (D152)
PR_TARGET = 300  # seconds, a PR's whole run (D152)
RULESET = ROOT / ".github" / "rulesets" / "main.json"
RELY = timedelta(days=1)  # what isn't in the repo changes too: vulnerabilities, registries
IMAGE = (".devcontainer/", "compose.yaml")  # a merge that changes these has to cache a new image
NIGHTLY = timedelta(days=2)  # one night may be missed or late
TRIES, WAIT = 8, 8  # a finished job's log can take a moment to appear
# An advisory's id before any `#`, so not in a comment, and what a line that accepts one ends in.
ADVISORY = "^[^#]*(GHSA|CVE|PYSEC|OSV|MAL)-[0-9a-z]"
NOT_CONFIG = (":!*.md*", ":!docs", ":!tests")  # these only write about advisories
REVISIT = re.compile(r"# revisit (\d{4}-\d\d-\d\d): \S")
GRACE = timedelta(days=7)  # of warnings only, before a full run fails

type Json = dict[str, object]


def tree() -> str:
    """The id of the content under test: the same after a squash merge as in the PR's own run."""
    argv = ["git", "rev-parse", "HEAD^{tree}"]
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def record(**ran: object) -> str:
    """The line that says what ran on this content."""
    return RECORD + json.dumps({"tree": tree(), **ran})


def records(text: str) -> list[Json]:
    """The records in a log. Anything else that looks like one, such as an example, is no record."""
    found: list[Json] = []
    for line in FOUND.findall(text):
        try:
            one = json.loads(line)
        except ValueError:
            continue
        values = [value if isinstance(value, list) else [value] for value in one.values()]
        if "tree" in one and all(isinstance(name, str) for value in values for name in value):
            found.append(one)
    return found


def produced(job: str, one: Json) -> Json:
    """The part of a record that this job, by its name in ci.yml, is there to produce."""
    kinds: tuple[str, ...] = ()
    if job.startswith(("gate / make check", "tests ")):  # or check-full; the other parts
        kinds = ("combinations", "linted", "modules", "parts", "collected")
    elif job.startswith("e2e "):
        kinds = ("tests",)
    if job.startswith(f"gate / {one.get('finished')}"):
        kinds += ("finished",)
    return {kind: one[kind] for kind in kinds if kind in one}


def names(ran: list[Json], key: str) -> set[str]:
    """Everything the records list under ``key``."""
    found: set[str] = set()
    for one in ran:
        value = one.get(key, [])
        found |= set(value) if isinstance(value, list) else {str(value)}
    return found


def combinations(*, everything: bool) -> tuple[set[str], set[str]]:
    """The ids of the combinations to run, and of those to lint in full."""
    rows = json.loads(COMBOS_FILE.read_text())
    chosen = [row for row in rows if everything or "pr" in row["tiers"]]
    return {row["id"] for row in chosen}, {
        row["id"] for row in chosen if set(row["tiers"]) - {"pairwise"}
    }


def gate_checks() -> set[str]:
    """The gate's checks that main's ruleset requires.

    Under other names they would leave every PR waiting. Nothing else waits for them.
    """
    if os.environ.get("GITHUB_EVENT_NAME") != "pull_request":
        return set()
    names = re.findall(r'"context": "(gate / [^"]+)"', RULESET.read_text())
    return set(names) or {f"none in {RULESET.name}"}


def missing(plan: Plan, ran: list[Json]) -> list[str]:
    """What the plan chose that no record shows."""
    chosen, linted = combinations(everything=plan.everything)
    modules = {
        f"tests/{path.name}"
        for path in (ROOT / "tests").glob("test_*.py")
        if f"tests/{path.name}" != E2E
    }
    wanted = {
        "finished": {"make check", "make audit"},
        "checks": gate_checks(),
        "combinations": chosen,
        "linted": linted,
        "modules": modules,
        "parts": {f"{part} of {PARTS}" for part in range(1, PARTS + 1)},
        "tests": set(plan.e2e),
    }
    found = [
        f"{kind}: {name}"
        for kind, want in wanted.items()
        for name in sorted(want - names(ran, kind))
    ]
    # Each part takes its share of the tests it collected: of other tests, some would be in none. So
    # each has to say which, and they have to agree.
    silent = [one for one in ran if one.get("parts") and not one.get("collected")]
    if silent or len(names(ran, "collected")) > 1:
        found.append("collected: the parts did not show that they shared out the same tests")
    if len(chosen) < len(PR_SET):
        found.append(f"tests/kit/combos.json has {len(chosen)} of the PR set's {len(PR_SET)}")
    return found


def not_chosen(plan: Plan, ran: list[Json]) -> list[str]:
    """What ran though the plan left it out: no fault, but it costs time."""
    chosen, _ = combinations(everything=plan.everything)
    e2e = {test for test in names(ran, "tests") if test.startswith(E2E)}
    return sorted((names(ran, "combinations") - chosen) | (e2e - {*plan.e2e}))


def jobs(repo: str, run: str) -> list[Json]:
    """The run's jobs, those of earlier attempts too: a re-run repeats only what failed."""
    path = f"repos/{repo}/actions/runs/{run}/jobs?filter=all&per_page=100"
    pages = json.loads(gh("api", "--paginate", "--slurp", path))
    return [job for page in pages for job in page["jobs"]]


def log(repo: str, job: object) -> str:
    """A finished job's log.

    Not through `gh api`: some versions refuse to print a log, for its terminal colours. GitHub
    redirects to a storage host, which must not get the token (hence `unredirected`).
    """
    url = f"https://api.github.com/repos/{repo}/actions/jobs/{job}/logs"
    request = urllib.request.Request(url)
    request.add_unredirected_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    with urllib.request.urlopen(request, timeout=30) as answer:  # ruff: ignore[suspicious-url-open-usage] a fixed https host
        return answer.read().decode(errors="replace")


def collect(repo: str, run: str, head: str) -> list[Json]:
    """What the run's green jobs recorded for this content, each only what it should produce."""
    ran: list[Json] = []
    for job in jobs(repo, run):
        if job["conclusion"] != "success":
            continue
        ran.append({"checks": str(job["name"])})
        try:
            text = log(repo, job["id"])
        except OSError as error:  # urllib's errors are these
            print(f"no log of {job['name']} yet: {error}", file=sys.stderr)
            continue
        ran += [produced(str(job["name"]), one) for one in records(text) if one["tree"] == head]
    return ran


def relied_on(repo: str) -> str:
    """The id of the run that a merge to main may rely on instead of testing the same content again.

    The newest other run on this content, if it is recent, passed, and has records that show all
    this commit needs. "" if not: then everything chosen runs.
    """
    if any(path.startswith(IMAGE) for path in changed_by_head()):
        return ""
    content, this = tree(), os.environ["GITHUB_RUN_ID"]
    path = f"repos/{repo}/actions/workflows/ci.yml/runs?per_page=100"  # the newest first
    for run in json.loads(gh("api", path))["workflow_runs"]:
        # A PR's run has its branch's tree, not the merge it tested. They differ when the branch is
        # behind main: that runs again.
        if str(run["id"]) == this or run["head_commit"]["tree_id"] != content:
            continue
        age = datetime.now(UTC) - datetime.fromisoformat(run["created_at"])
        good = run["conclusion"] == "success" and age < RELY
        lost = not good or missing(ci_plan(), collect(repo, str(run["id"]), content))
        return "" if lost else str(run["id"])
    return ""


def warn(title: str, text: str) -> None:
    """An annotation on the run: seen on the PR's checks, and nothing fails."""
    print(f"::warning title={title}::{text}")


def slow(repo: str, run: str) -> None:
    """Say how long the run took, and flag it over the target."""
    started = json.loads(gh("api", f"repos/{repo}/actions/runs/{run}"))["run_started_at"]
    took = (datetime.now(UTC) - datetime.fromisoformat(started)).total_seconds()
    print(f"this run has taken {took:.0f}s; the target for a PR is {PR_TARGET}s")
    if took > PR_TARGET:
        warn("Slow CI", f"This run took {took:.0f}s; the target is {PR_TARGET}s (D152).")


def nightly() -> None:
    """Flag a full run on main that failed, or that stopped happening."""
    run = full_run.latest("branch=main&status=completed")
    if run is None:
        warn("No nightly run", "No full run has finished on main yet (D156).")
        return
    age = datetime.now(UTC) - datetime.fromisoformat(str(run["created_at"]))
    print(f"the last full run on main: {run['conclusion']}, {run['html_url']}")
    if run["conclusion"] != "success":
        warn("The nightly run is red", f"{run['conclusion']} on main: {run['html_url']}")
    elif age > NIGHTLY:
        warn("No nightly run", f"The last full run on main is {age.days} days old (D156).")


def exceptions() -> dict[str, date | None]:
    """Every line of config, here or in template/, that accepts an advisory, with its revisit date.

    None if it has no valid one.

    Raises:
        RuntimeError: git could not search.
    """
    argv = ["git", "grep", "-niE", ADVISORY, "--", ".", *NOT_CONFIG]
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    if done.returncode > 1:  # 1 is no match
        raise RuntimeError(done.stderr)
    found: dict[str, date | None] = {}
    for line in done.stdout.splitlines():
        dated = REVISIT.search(line)
        try:
            found[line] = date.fromisoformat(dated[1]) if dated else None
        except ValueError:  # no such day
            found[line] = None
    return found


def overdue(*, full: bool) -> bool:
    """Name the accepted advisories whose date has passed; whether that fails this run."""
    today = datetime.now(UTC).date()
    late = {line: day for line, day in exceptions().items() if day and day < today}
    for line in late:
        warn("Accepted advisory to revisit", f"{line} (drop it, or give it a new date: D169)")
    return full and any(today - day > GRACE for day in late.values())


def tell(*about: Callable[[], None]) -> None:
    """Advice only: if GitHub doesn't answer, say so and go on."""
    for one in about:
        try:
            one()
        except GhError as error:
            print(f"not checked: {error}")


def verify() -> int:
    """Compare what ran with what was chosen; 1 if something chosen did not run."""
    repo, run = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"]
    if os.environ.get("RELIED_ON"):
        # The first job chose it, maybe long before a re-run of this job alone: ask again.
        earlier = relied_on(repo)
        if not earlier:
            print("::error title=Not tested::No earlier run counts any more: re-run all jobs")
            return 1
        url = f"https://github.com/{repo}/actions/runs/{earlier}"
        print(f"::notice title=Already tested::Nothing ran again: {url} tested this very content")
        tell(lambda: slow(repo, run), nightly)
        return 0
    plan, head = ci_plan(), tree()
    print(plan.text())
    ran: list[Json] = []
    lost = ["nothing was read"]
    for left in reversed(range(TRIES)):
        ran = collect(repo, run, head)
        lost = missing(plan, ran)
        if not lost or not left:
            break
        time.sleep(WAIT)
    if extra := not_chosen(plan, ran):
        warn("More ran than was chosen", ", ".join(extra))
    if os.environ.get("GITHUB_EVENT_NAME") in {"pull_request", "push"}:
        tell(lambda: slow(repo, run), nightly)
    expired = overdue(full=os.environ.get("GITHUB_EVENT_NAME") in FULL_RUNS)
    if lost:
        print(
            "::error title=Not everything chosen ran::A green job left no record of it; see below"
        )
        print("Chosen, but no job's log shows it ran:")
        print("\n".join(f"- {one}" for one in lost))
        return 1
    if expired:
        print(f"::error title=Accepted advisory expired::Over {GRACE.days} days ago; see above")
        return 1
    count = len(names(ran, "combinations"))
    print(f"ran what was chosen: {count} combinations and {len(names(ran, 'tests'))} tests")
    return 0


def done(target: str, start: str) -> None:
    """A make target finished: every part of it passed, or make would have stopped before."""
    if in_github_job():
        print(record(finished=f"make {target}"))
        return
    took = int(time.time()) - int(start)
    print(f"make {target} took {took}s")
    if target == "check" and took > LOCAL_TARGET:
        print(f"NOTE: over the {LOCAL_TARGET}s target (D152); a busy machine is one cause")


def main(argv: list[str]) -> int:
    if argv == ["verify"]:
        return verify()
    if argv == ["relied"]:
        print(relied_on(os.environ["GITHUB_REPOSITORY"]))
        return 0
    _, target, start = argv
    done(target, start)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
