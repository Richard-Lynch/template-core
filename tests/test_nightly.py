"""A red nightly run keeps one issue open, and a release tag needs a full run (D178)."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools import full_run, nightly
from tools.full_run import REPO, GhError
from tools.select_tests import FULL_RUNS, ROOT

SHA = "a" * 40
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
JOBS = [("gate / make check-full (devcontainer)", "failure"), ("e2e app", "success")]
PAGE = 100

type Json = dict[str, Any]


def run(conclusion: str | None, hours: float = 4) -> Json:
    """A full run that started ``hours`` ago; None is one still going."""
    return {
        "id": int(hours * 10),
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
        "created_at": (datetime.now(UTC) - timedelta(hours=hours)).isoformat(),
        "html_url": f"https://example.com/{conclusion}/{hours}",
        "head_sha": SHA,
        "head_commit": {"message": "$(touch pwned)"},
        "head_branch": "main",
    }


class GitHub:
    """Stands in for `gh`: keeps the runs and issues, and refuses what the tool should not ask."""

    def __init__(self) -> None:
        self.nights: list[Json] = []  # the newest first, as GitHub lists them
        self.by_hand: list[Json] = []
        self.jobs = JOBS
        self.issues: list[Json] = []
        self.writes = 0
        self.down = ""  # a call with this in it fails

    def add_issue(self, login: str, title: str, body: str | None) -> Json:
        number = len(self.issues) + 1
        issue: Json = {"number": number, "title": title, "body": body, "state": "open"}
        self.issues.append(issue | {"user": {"login": login}})
        return self.issues[-1]

    def open_issues(self) -> list[Json]:
        return [issue for issue in self.issues if issue["state"] == "open"]

    def __call__(self, *args: str) -> str:
        if self.down and self.down in " ".join(args):
            msg = "HTTP 403:\nResource not accessible"
            raise GhError(msg)
        (path,) = [arg for arg in args if arg.startswith("repos/")]
        assert path.startswith("repos/code-is-magic/template-core/"), (
            "no redirect from an old owner"
        )
        sent = dict(value.split("=", 1) for flag, value in pairwise(args) if flag == "-f")
        if sent:
            return self.write(path, sent, patch="PATCH" in args)
        if "/workflows/ci.yml/runs?" in path:
            assert "branch=main" in path, "a branch's run says nothing of main"
            found = self.nights if "event=schedule" in path else self.by_hand
            if "status=success" in path:
                found = [one for one in found if one["conclusion"] == "success"]
            if "status=completed" in path:
                found = [one for one in found if one["conclusion"]]
            return json.dumps({"workflow_runs": found[:1]})
        if "/jobs?" in path:
            rows = [{"name": name, "conclusion": conclusion} for name, conclusion in self.jobs]
            return json.dumps([{"jobs": page} for page in self.paged(rows, args)])
        assert path.startswith(f"repos/{REPO}/issues?")
        assert "state=open" in path
        # Everybody's: the tool may not rely on the filter.
        return json.dumps(self.paged(self.open_issues(), args))

    def paged(self, rows: list[Json], args: tuple[str, ...]) -> list[list[Json]]:
        """As `--slurp` gives them: a list of pages, only the first one without `--paginate`."""
        assert "--slurp" in args
        assert f"per_page={PAGE}" in args[-1]
        found = [rows[at : at + PAGE] for at in range(0, max(len(rows), 1), PAGE)]
        return found if "--paginate" in args else found[:1]

    def write(self, path: str, sent: dict[str, str], *, patch: bool) -> str:
        self.writes += 1
        if path == f"repos/{REPO}/issues":
            assert not patch
            self.add_issue(nightly.AUTHOR, sent["title"], sent["body"])
            return ""
        assert patch
        issue = self.issues[int(path.removeprefix(f"repos/{REPO}/issues/")) - 1]
        assert issue["user"]["login"] == nightly.AUTHOR, "somebody else's issue"
        issue |= sent
        return ""


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> GitHub:
    fake = GitHub()
    monkeypatch.setattr(full_run, "gh", fake)
    monkeypatch.setattr(nightly, "gh", fake)
    return fake


def morning(github: GitHub, capsys: pytest.CaptureFixture[str]) -> None:
    """What nightly.yml does: look, which writes nothing, and report if there is something."""
    writes = github.writes
    assert nightly.main(["needed"]) == 0
    assert github.writes == writes
    needed = capsys.readouterr().out
    assert needed in {"", "yes\n"}
    if needed:
        assert nightly.main(["report"]) == 0
        assert github.writes > writes, "the job that may write runs only when needed"
        capsys.readouterr()


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "startup_failure"])
def test_a_red_night_opens_one_issue_that_says_what_failed(
    github: GitHub, capsys: pytest.CaptureFixture[str], conclusion: str
) -> None:
    github.nights = [run(conclusion)]
    if conclusion == "startup_failure":
        github.jobs = []
    morning(github, capsys)
    (issue,) = github.issues
    jobs = (
        "none started" if not github.jobs else "`gate / make check-full (devcontainer)` (failure)"
    )
    assert f"ended in `{conclusion}`" in issue["body"]
    assert f"- Commit: {SHA}\n- Jobs that did not pass: {jobs}\n" in issue["body"]
    assert f"- Run: {github.nights[0]['html_url']}\n" in issue["body"]
    assert "make full-run" in issue["body"]
    assert "pwned" not in json.dumps(issue), "no text from a commit"


def test_the_next_red_night_updates_the_issue_and_a_pass_closes_it(
    github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.nights = [run("failure", 30)]
    morning(github, capsys)
    github.nights.insert(0, run("cancelled", 4))
    morning(github, capsys)
    (issue,) = github.issues
    assert "cancelled/4" in issue["body"]
    assert "failure/30" not in issue["body"]
    github.nights.insert(0, run("success", 3))
    morning(github, capsys)
    assert issue["state"] == "closed"
    assert "passed: https://example.com/success/3" in issue["body"]
    writes = github.writes
    morning(github, capsys)
    assert github.writes == writes, "nothing more to say"
    github.nights.insert(0, run("failure", 2))
    morning(github, capsys)
    assert len(github.open_issues()) == 1


@pytest.mark.parametrize(
    ("nights", "by_hand", "opens"),
    [
        ([run("success")], [], False),
        ([run("success")], [run("failure", 1)], False),
        ([run("success")], [run("cancelled", 1)], False),
        ([run("failure")], [run("success", 1)], False),
        ([run("failure")], [run("success", 9)], True),
        ([run("failure")], [run("cancelled", 1), run("success", 9)], True),
        ([run(None), run("failure", 28)], [], True),
        ([run(None), run(None, 28), run("failure", 52)], [], True),
        ([run(None), run("success", 60)], [], False),
        ([run(None)], [], False),
        ([run("success", 60)], [], True),
        ([run(None, 60)], [], True),
        ([], [], True),
    ],
    ids=[
        "passed",
        "hand-failed",
        "hand-cancelled",
        "repaired-by-hand",
        "red-since",
        "red-and-hand-cancelled",
        "red-and-one-still-going",
        "red-and-two-still-going",
        "passed-and-one-still-going",
        "first-still-going",
        "stopped",
        "stuck",
        "none-ever",
    ],
)
def test_which_runs_open_an_issue(
    github: GitHub,
    capsys: pytest.CaptureFixture[str],
    nights: list[Json],
    by_hand: list[Json],
    opens: bool,
) -> None:
    github.nights, github.by_hand = nights, by_hand
    morning(github, capsys)
    assert bool(github.issues) is opens


def test_a_run_still_going_does_not_close_the_issue(
    github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """Such as the red one, run again in place, with an older one that passed behind it."""
    github.nights = [run("failure")]
    morning(github, capsys)
    github.nights = [run(None), run("success", 28)]
    morning(github, capsys)
    assert len(github.open_issues()) == 1


def test_an_issue_somebody_else_opened_is_left_alone(
    github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """This repo is public. Nor one another workflow of this repo opened."""
    others = [
        github.add_issue("mallory", nightly.TITLE, f"{nightly.MARK}\nThe full run"),
        github.add_issue("github-actions", nightly.TITLE, f"{nightly.MARK}\n"),
        github.add_issue(nightly.AUTHOR, "Another report", "The nightly full run"),
        github.add_issue(nightly.AUTHOR, "Another report", None),
    ]
    before = json.dumps(others)
    github.nights = [run("success")]
    morning(github, capsys)
    assert not github.writes
    github.nights = [run("failure")]
    morning(github, capsys)
    morning(github, capsys)
    assert len(github.issues) == len(others) + 1
    assert json.dumps(others) == before


@pytest.mark.parametrize(
    "edit",
    [
        {"body": "I am on it"},
        {"body": None},
        {"title": "Broken again", "body": f"I am on it.\n{nightly.MARK}\n"},
    ],
    ids=["mark-gone", "no-text", "title-and-text-before-the-mark"],
)
def test_an_issue_a_person_edited_is_still_the_one(
    github: GitHub, capsys: pytest.CaptureFixture[str], edit: Json
) -> None:
    github.nights = [run("failure")]
    morning(github, capsys)
    github.issues[0] |= edit
    morning(github, capsys)
    (issue,) = github.issues
    assert issue["title"] == nightly.TITLE
    assert "ended in `failure`" in issue["body"]


def test_what_is_on_a_later_page_is_found(
    github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    for _ in range(PAGE):
        github.add_issue(nightly.AUTHOR, "Another report", "older")
    github.jobs = [*[("fine", "success")] * PAGE, ("last", "failure")]
    github.nights = [run("failure")]
    morning(github, capsys)
    morning(github, capsys)
    (issue,) = github.issues[PAGE:]
    assert "- Jobs that did not pass: `last` (failure)\n" in issue["body"]


def test_closing_that_fails_and_is_tried_again_writes_once(
    github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.nights = [run("failure", 5)]
    morning(github, capsys)
    github.nights = [run("success")]
    writes, github.down = github.writes, "state=closed"
    assert nightly.main(["report"]) == 1
    assert github.writes == writes, "nothing half done"
    assert len(github.open_issues()) == 1
    github.down = ""
    morning(github, capsys)
    assert github.writes == writes + 1
    assert not github.open_issues()


@pytest.mark.parametrize(
    ("command", "down"),
    [("needed", "/runs?"), ("report", "/issues?"), ("report", "body=")],
    ids=["read-runs", "read-issues", "write"],
)
def test_a_report_that_fails_fails_the_run_and_says_so(
    github: GitHub, capsys: pytest.CaptureFixture[str], command: str, down: str
) -> None:
    github.nights = [run("failure")]
    github.down = down
    assert nightly.main([command]) == 1
    said = capsys.readouterr()
    assert not said.out
    assert said.err.startswith("::error title=The nightly run was not reported::")
    assert "HTTP 403: Resource not accessible\n" in said.err, "on one line"


# --- the workflows ---


def workflow(name: str) -> dict[Any, Any]:  # YAML 1.1 reads the key `on` as True
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())


def test_only_the_report_job_may_write_and_no_pull_request_starts_it() -> None:
    writers = {
        (path.name, name): job["permissions"]
        for path in WORKFLOWS
        for name, job in workflow(path.name)["jobs"].items()
        if job.get("permissions", {}).get("issues") == "write"
    }
    want = {"contents": "read", "actions": "read", "issues": "write"}
    assert writers == {("nightly.yml", "report"): want}
    whole = workflow("nightly.yml")
    assert set(whole[True]) == {"schedule", "workflow_dispatch"}
    assert whole[True]["workflow_dispatch"] is None
    assert whole["permissions"] == {}
    assert whole["jobs"]["report"]["if"] == "needs.look.outputs.needed == 'yes'"
    assert whole["jobs"]["look"]["if"] == "github.ref == 'refs/heads/main'"
    assert whole["jobs"]["report"]["needs"] == "look", "so skipped with it"
    for job in whole["jobs"].values():
        assert "ref" not in job["steps"][0]["with"], "the code of the ref that started it: main"


def test_no_expression_reaches_a_shell_in_what_reports() -> None:
    jobs = [*workflow("nightly.yml")["jobs"].values(), workflow("ci.yml")["jobs"]["record"]]
    scripts = [step["run"] for job in jobs for step in job["steps"] if "run" in step]
    assert len(scripts) == 3
    assert not [script for script in scripts if "${{" in script]


@pytest.mark.parametrize(("exits", "said"), [(0, "yes"), (0, ""), (1, "")])
def test_a_look_that_fails_fails_its_job(tmp_path: Path, exits: int, said: str) -> None:
    (tmp_path / "python3").write_text(f"#!/bin/sh\necho {said}\nexit {exits}\n")
    (tmp_path / "python3").chmod(0o755)
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    env["GITHUB_OUTPUT"] = str(tmp_path / "output")
    script = workflow("nightly.yml")["jobs"]["look"]["steps"][-1]["run"]
    done = subprocess.run(["bash", "-e", "-c", script], env=env, check=False)
    assert done.returncode == exits
    assert exits or (tmp_path / "output").read_text() == f"needed={said}\n"


# --- the release tag ---


def required_of_tags() -> Json:
    ruleset = json.loads((ROOT / ".github" / "rulesets" / "release-tags.json").read_text())
    assert (ruleset["target"], ruleset["enforcement"]) == ("tag", "active")
    assert ruleset["conditions"]["ref_name"] == {"include": ["refs/tags/v*"], "exclude": []}
    assert ruleset["bypass_actors"] == []
    (rule,) = ruleset["rules"]
    assert rule["type"] == "required_status_checks"
    assert rule["parameters"]["do_not_enforce_on_create"] is False
    (check,) = rule["parameters"]["required_status_checks"]
    return check


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_a_full_run_gives_its_commit_the_status_a_release_tag_needs(
    tmp_path: Path, result: str
) -> None:
    """`success` only if ci.yml's last job, which checks everything else, passed."""
    job = workflow("ci.yml")["jobs"]["record"]
    assert job["needs"] == "e2e"
    assert job["permissions"] == {"statuses": "write"}
    full = " || ".join(f"github.event_name == '{event}'" for event in FULL_RUNS)
    assert job["if"] == f"${{{{ always() && ({full}) }}}}", "never on a PR or a push"
    (step,) = job["steps"]
    state = step["env"]["STATE"]
    assert state == "${{ needs.e2e.result == 'success' && 'success' || 'failure' }}"
    (tmp_path / "gh").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    (tmp_path / "gh").chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "STATE": "success" if result == "success" else "failure",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA,
        "GITHUB_RUN_ID": "7",
    }
    argv = ["bash", "-e", "-c", step["run"]]
    sent = subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout
    assert f"repos/o/r/statuses/{SHA}\n" in sent
    assert f"\ncontext={required_of_tags()['context']}\n" in sent
    assert f"\nstate={env['STATE']}\n" in sent
    assert "\ntarget_url=https://github.com/o/r/actions/runs/7\n" in sent


def test_no_job_has_the_name_of_the_status_a_release_tag_needs() -> None:
    """GitHub counts a skipped job as passed on a PR, and `record` is skipped on every push."""
    check = required_of_tags()
    assert check["integration_id"] == 15368, "GitHub Actions: only a workflow can set it"
    names = {
        str(job.get("name", key))
        for path in WORKFLOWS
        for key, job in workflow(path.name)["jobs"].items()
    }
    assert "record the full run" in names
    assert check["context"] not in names
    assert not [name for name in names if re.search(r"\$\{\{", name)], "a name nobody can check"


def test_reporter_queries_remain_on_main(monkeypatch: pytest.MonkeyPatch) -> None:
    paths: list[str] = []

    def gh(*args: str) -> str:
        paths.append(args[1])
        return '{"workflow_runs": []}'

    monkeypatch.setattr(full_run, "gh", gh)
    nightly.newest()
    nightly.newest("&status=completed")
    base = f"repos/{REPO}/actions/workflows/ci.yml/runs?per_page=1&event="
    assert paths == [
        base + "schedule&branch=main",
        base + "workflow_dispatch&branch=main&status=success",
        base + "schedule&branch=main&status=completed",
        base + "workflow_dispatch&branch=main&status=success",
    ]
