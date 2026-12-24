"""CI's last job (tools/ci_ran.py, D156) fails when something chosen left no record of running."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.error import URLError

import pytest

from tools import ci_ran, full_run
from tools.select_tests import E2E, Plan, select

HEAD = "b" * 40
CHECK, AUDIT = "gate / make check (devcontainer)", "gate / make audit (devcontainer)"
WEB = f"{E2E}::test_web"
PR_PLAN = select(["template/web/package.json"])  # the PR set and test_web
DOCS_PLAN = select(["README.md"])
FULL_PLAN = select(["copier.yml"])
# Not records, in any job's log: they neither count nor stop the check.
EXAMPLES = ("{}", "{example}", '{"tree": 1}', '{"tree": "x", "tests": [["a"]]}')


def ran(plan: Plan) -> dict[str, dict[str, object]]:
    """The jobs of a run that did all of ``plan``, by name, with what each recorded."""
    chosen, linted = ci_ran.combinations(everything=plan.everything)
    folder = ci_ran.ROOT / "tests"
    modules = [f"tests/{p.name}" for p in folder.glob("test_*.py") if p.name != "test_e2e.py"]
    return {
        CHECK: {
            "finished": "make check",
            "combinations": sorted(chosen),
            "linted": sorted(linted),
            "modules": modules,
        },
        AUDIT: {"finished": "make audit"},
        "e2e web": {"tests": plan.e2e},
    }


type Github = Callable[..., None]


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Github:
    """GitHub with a run whose jobs' logs hold these records."""

    def having(plan: Plan, jobs: dict[str, dict[str, object]], **facts: str | int) -> None:
        fact: dict[str, str | int] = {
            "tree": HEAD,
            "conclusion": "success",
            "minutes": 3,
            "nightly": "success",
            "nightly_age": 0,
            "event": "pull_request",
            "earlier": "pull_request",
            "earlier_age": 0,
            "earlier_tree": HEAD,
        }
        assert facts.keys() <= fact.keys()
        fact |= facts
        now = datetime.now(UTC)
        names = list(jobs)

        def log(_repo: str, job: object) -> str:
            record = {"tree": fact["tree"], **jobs[names[int(str(job))]]}
            examples = [f"{ci_ran.RECORD}{text}" for text in EXAMPLES]
            lines = [*examples, f"{ci_ran.RECORD}{json.dumps(record)}", "more \x1b[1moutput"]
            return "".join(f"2026-12-24T00:00:00.0000000Z {line}\r\n" for line in lines)

        def gh(*args: str) -> str:
            path = args[-1]
            if "/jobs?" in path:
                rows = [
                    {"id": i, "name": name, "conclusion": fact["conclusion"]}
                    for i, name in enumerate(names)
                ]
                return json.dumps([{"jobs": rows}])
            if "status=success" in path:  # the runs to rely on
                event = path.split("event=")[1].split("&")[0]
                age = timedelta(days=int(fact["earlier_age"]))
                row = {
                    "id": 5,
                    "created_at": (now - age).isoformat(),
                    "head_commit": {"tree_id": fact["earlier_tree"]},
                }
                return json.dumps({"workflow_runs": [row] if event == fact["earlier"] else []})
            if "/workflows/" in path:
                row = {
                    "conclusion": fact["nightly"],
                    "created_at": (now - timedelta(days=int(fact["nightly_age"]))).isoformat(),
                    "html_url": "https://example.com/nightly",
                }
                return json.dumps({"workflow_runs": [row] if fact["nightly"] else []})
            return json.dumps(
                {"run_started_at": (now - timedelta(minutes=int(fact["minutes"]))).isoformat()}
            )

        monkeypatch.setattr(ci_ran, "gh", gh)
        monkeypatch.setattr(ci_ran, "log", log)
        monkeypatch.setattr(full_run, "gh", gh)
        monkeypatch.setattr(ci_ran, "ci_plan", lambda: plan)
        monkeypatch.setattr(ci_ran, "tree", lambda: HEAD)
        monkeypatch.setattr(ci_ran.time, "sleep", lambda _: None)
        monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
        monkeypatch.setenv("GITHUB_RUN_ID", "1")
        monkeypatch.setenv("GITHUB_EVENT_NAME", str(fact["event"]))

    return having


@pytest.mark.parametrize("plan", [PR_PLAN, DOCS_PLAN, FULL_PLAN], ids=["web", "docs", "full"])
def test_a_run_that_did_what_was_chosen_passes(
    github: Github, capsys: pytest.CaptureFixture[str], plan: Plan
) -> None:
    github(plan, ran(plan))
    assert ci_ran.verify() == 0
    said = capsys.readouterr().out
    assert "ran what was chosen" in said
    assert "::" not in said.replace(f"{E2E}::", ""), "nothing to warn of"
    if plan is DOCS_PLAN:
        assert "Run end-to-end tests: none" in said


@pytest.mark.parametrize("job", [CHECK, AUDIT, "e2e web"])
def test_a_green_job_that_ran_nothing_is_noticed(
    github: Github, capsys: pytest.CaptureFixture[str], job: str
) -> None:
    """The shared action skipped its command, and the job passed."""
    jobs = ran(PR_PLAN)
    lost = jobs[job]
    jobs[job] = {}
    github(PR_PLAN, jobs)
    assert ci_ran.verify() == 1
    said = capsys.readouterr().out
    for value in lost.values():
        for name in value if isinstance(value, list) else [value]:
            assert f": {name}\n" in said


@pytest.mark.parametrize("key", ["combinations", "linted", "modules"])
def test_one_thing_left_out_is_noticed(
    github: Github, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    jobs = ran(PR_PLAN)
    listed = jobs[CHECK][key]
    assert isinstance(listed, list)
    gone = listed.pop()
    github(PR_PLAN, jobs)
    assert ci_ran.verify() == 1
    assert f"- {key}: {gone}\n" in capsys.readouterr().out


def test_a_full_run_that_ran_only_the_pr_set_fails(github: Github) -> None:
    github(FULL_PLAN, ran(PR_PLAN), event="schedule")
    assert ci_ran.verify() == 1


def test_only_green_jobs_of_this_commit_count(github: Github) -> None:
    github(PR_PLAN, ran(PR_PLAN), tree="c" * 40)
    assert ci_ran.verify() == 1
    github(PR_PLAN, ran(PR_PLAN), conclusion="failure")
    assert ci_ran.verify() == 1


def test_only_the_job_that_should_produce_a_record_may(github: Github) -> None:
    """Not another green job whose log shows it, for all it is well formed and of this commit."""
    for job in (CHECK, AUDIT, "e2e web"):
        jobs = ran(PR_PLAN)
        jobs["gate / devcontainer image (cache)"] = jobs.pop(job)
        github(PR_PLAN, jobs)
        assert ci_ran.verify() == 1, job
    jobs = ran(PR_PLAN)
    jobs[CHECK], jobs[AUDIT] = jobs[AUDIT], jobs[CHECK]
    github(PR_PLAN, jobs)
    assert ci_ran.verify() == 1


@pytest.mark.parametrize("name", [CHECK, AUDIT])
def test_a_required_check_under_another_name_is_noticed(
    github: Github, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Its record still counts, but every PR would wait for the old name for good."""
    jobs = ran(PR_PLAN)
    jobs[name.replace("(devcontainer)", "(renamed)")] = jobs.pop(name)
    github(PR_PLAN, jobs)
    assert ci_ran.verify() == 1
    assert capsys.readouterr().out.endswith(f"ran:\n- checks: {name}\n")


@pytest.fixture
def changed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    paths = ["README.md"]
    monkeypatch.setattr(ci_ran, "changed_by_head", lambda: paths)
    return paths


def test_a_merge_of_what_its_pr_tested_relies_on_that_run(
    github: Github,
    changed: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    github(PR_PLAN, ran(PR_PLAN), event="push")
    assert ci_ran.relied_on("o/r") == "5"
    monkeypatch.setenv("RELIED_ON", "5")
    assert ci_ran.verify() == 0
    assert "https://github.com/o/r/actions/runs/5 tested this" in capsys.readouterr().out
    changed.append(".devcontainer/Dockerfile")
    assert ci_ran.relied_on("o/r") == "", "the run on main has to cache the new image"


@pytest.mark.parametrize(
    "facts",
    [
        {"earlier_tree": "c" * 40},
        {"tree": "c" * 40},
        {"earlier_age": 8},
        {"earlier": "push"},
        {"event": "workflow_dispatch"},
        {"event": "pull_request"},
        {"conclusion": "failure"},
    ],
    ids=str,
)
def test_with_any_doubt_nothing_is_relied_on(
    github: Github, changed: list[str], facts: dict[str, str | int]
) -> None:
    """`tree`: the PR's head has this content, but what its run tested, the merge, had not."""
    github(PR_PLAN, ran(PR_PLAN), **{"event": "push"} | facts)
    assert ci_ran.relied_on("o/r") == ""


def test_a_run_that_did_less_than_this_commit_needs_is_not_relied_on(
    github: Github, changed: list[str]
) -> None:
    github(PR_PLAN, ran(DOCS_PLAN), event="push")
    assert ci_ran.relied_on("o/r") == ""


def test_a_night_with_nothing_new_relies_on_the_last_full_run(github: Github) -> None:
    jobs = ran(FULL_PLAN)
    jobs["gate / make check-full (devcontainer)"] = jobs.pop(CHECK)
    github(FULL_PLAN, jobs, event="schedule", earlier="workflow_dispatch")
    assert ci_ran.relied_on("o/r") == "5"
    github(FULL_PLAN, {"already tested": {}}, event="schedule", earlier="schedule")
    assert ci_ran.relied_on("o/r") == "", "a night that relied on another ran nothing itself"


def test_a_record_quoted_in_other_output_is_none() -> None:
    line = ci_ran.record(finished="make audit")
    assert ci_ran.records(f"2026-12-24T00:00:00.0000000Z {line}\r\n")
    assert not ci_ran.records(f"2026-12-24T00:00:00.0000000Z E   assert {line}\r\n")


def test_a_job_whose_log_cannot_be_read_does_not_count(
    github: Github, monkeypatch: pytest.MonkeyPatch
) -> None:
    github(PR_PLAN, ran(PR_PLAN))

    def log(_repo: str, _job: object) -> str:
        msg = "no answer"
        raise URLError(msg)

    monkeypatch.setattr(ci_ran, "log", log)
    assert ci_ran.verify() == 1


def test_more_than_was_chosen_is_flagged_but_passes(
    github: Github, capsys: pytest.CaptureFixture[str]
) -> None:
    """Such as a job whose selection failed, so it ran all its tests."""
    github(DOCS_PLAN, ran(PR_PLAN))
    assert ci_ran.verify() == 0
    assert f"::warning title=More ran than was chosen::{WEB}\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("facts", "title"),
    [
        ({"minutes": 6}, "Slow CI"),
        ({"nightly": "failure"}, "The nightly run is red"),
        ({"nightly": ""}, "No nightly run"),
        ({"nightly_age": 4}, "No nightly run"),
    ],
    ids=["slow", "nightly-red", "no-nightly", "nightly-stopped"],
)
def test_a_warning_shows_on_the_pr_and_fails_nothing(
    github: Github, capsys: pytest.CaptureFixture[str], facts: dict[str, int | str], title: str
) -> None:
    github(PR_PLAN, ran(PR_PLAN), **facts)
    assert ci_ran.verify() == 0
    assert capsys.readouterr().out.count(f"::warning title={title}::") == 1
    github(PR_PLAN, ran(PR_PLAN), event="schedule", **facts)
    assert ci_ran.verify() == 0
    assert "::warning" not in capsys.readouterr().out, "a full run has no time limit"


def test_a_local_check_over_its_target_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_ran, "in_github_job", lambda: False)
    now = int(ci_ran.time.time())
    ci_ran.done("check", str(now - 60))
    assert "target" not in capsys.readouterr().out
    ci_ran.done("check", str(now - 180))
    said = capsys.readouterr().out
    assert "over the 120s target" in said
    assert ci_ran.RECORD not in said


def test_in_ci_a_finished_target_leaves_its_record(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_ran, "in_github_job", lambda: True)
    ci_ran.done("audit", "0")
    (record,) = ci_ran.records(capsys.readouterr().out)
    assert record == {"tree": ci_ran.tree(), "finished": "make audit"}
