"""CI's last job (tools/ci_ran.py, D156) fails when something chosen left no record of running."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Self
from urllib.error import URLError

import pytest

from tests.kit.render import git
from tools import ci_ran, full_run
from tools.select_tests import E2E, PARTS, Plan, select

HEAD = "b" * 40
CHECK, AUDIT = "gate / make check (devcontainer)", "gate / make audit (devcontainer)"
WEB = f"{E2E}::test_web"
PR_PLAN = select(["template/web/package.json"])  # the PR set and test_web
DOCS_PLAN = select(["README.md"])
FULL_PLAN = select(["copier.yml"])
# Not records, in any job's log: they neither count nor stop the check.
EXAMPLES = ("{}", "{example}", '{"tree": 1}', '{"tree": "x", "tests": [["a"]]}')


class Clock(datetime):
    """Stands still, a second before midnight UTC, so that no test depends on when it runs."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls.fromisoformat("2026-12-24T23:59:59+00:00").astimezone(tz)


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
            "parts": [f"1 of {PARTS}"],
            "collected": ["a"],
        },
        **{
            f"tests {part}": {"parts": [f"{part} of {PARTS}"], "collected": ["a"]}
            for part in range(2, PARTS + 1)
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
            "earlier": "success",
            "earlier_age": 0,
            "earlier_tree": HEAD,
            "changed": "README.md",
        }
        assert facts.keys() <= fact.keys()
        fact |= facts
        now = Clock.now(UTC)
        monkeypatch.setattr(ci_ran, "datetime", Clock)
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
            if "/runs?per_page=100" in path:  # this run, the one before it and an older green one
                created = (now - timedelta(days=int(fact["earlier_age"]))).isoformat()
                rows = [
                    {"id": i, "conclusion": conclusion, "created_at": created, "head_commit": on}
                    for i, conclusion, on in [
                        (1, None, {"tree_id": HEAD}),
                        (5, fact["earlier"] or None, {"tree_id": fact["earlier_tree"]}),
                        (4, "success", {"tree_id": HEAD if fact["earlier"] != "success" else "x"}),
                    ]
                ]
                return json.dumps({"workflow_runs": rows})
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
        monkeypatch.setattr(ci_ran, "exceptions", dict)  # not the repo's: a date must fail no test
        monkeypatch.setattr(ci_ran, "changed_by_head", lambda: [fact["changed"]])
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
    lost = {key: value for key, value in jobs[job].items() if key != "collected"}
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


def test_a_part_that_ran_nothing_or_shared_out_other_tests_is_noticed(
    github: Github, capsys: pytest.CaptureFixture[str]
) -> None:
    jobs = ran(PR_PLAN)
    jobs["tests 2"] = {}
    github(PR_PLAN, jobs)
    assert ci_ran.verify() == 1
    assert f"- parts: 2 of {PARTS}\n" in capsys.readouterr().out
    for collected in (["b"], []):  # other tests than the rest, or no word of which
        jobs["tests 2"] = {"parts": [f"2 of {PARTS}"], "collected": collected}
        github(PR_PLAN, jobs)
        assert ci_ran.verify() == 1
        assert "- collected: the parts did not show that" in capsys.readouterr().out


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


def test_a_merge_of_what_its_pr_tested_relies_on_that_run(
    github: Github, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    github(PR_PLAN, ran(PR_PLAN), event="push")
    assert ci_ran.relied_on("o/r") == "5"
    monkeypatch.setenv("RELIED_ON", "5")
    assert ci_ran.verify() == 0
    assert "https://github.com/o/r/actions/runs/5 tested this" in capsys.readouterr().out


@pytest.mark.parametrize(
    "facts",
    [
        {"earlier": "failure"},
        {"earlier": ""},
        {"earlier_age": 2},
        {"earlier_tree": "c" * 40},
        {"tree": "c" * 40},
        {"conclusion": "failure"},
        {"changed": ".devcontainer/Dockerfile"},
    ],
    ids=str,
)
def test_with_any_doubt_nothing_is_relied_on(
    github: Github,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    facts: dict[str, str | int],
) -> None:
    """Nor by the last job, re-run alone after the first one chose run 5.

    `earlier`: the newest run on this content failed or is running, whatever an older one did.
    `tree`: the PR's branch has this content, but what its run tested, the merge, had not.
    `changed`: the run on main has to cache the new image.
    """
    github(PR_PLAN, ran(PR_PLAN), event="push", **facts)
    assert ci_ran.relied_on("o/r") == ""
    monkeypatch.setenv("RELIED_ON", "5")
    assert ci_ran.verify() == 1
    assert "re-run all jobs" in capsys.readouterr().out


def test_a_run_that_did_less_than_this_commit_needs_is_not_relied_on(github: Github) -> None:
    github(PR_PLAN, ran(DOCS_PLAN), event="push")
    assert ci_ran.relied_on("o/r") == ""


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
    github: Github,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    facts: dict[str, int | str],
    title: str,
) -> None:
    github(PR_PLAN, ran(PR_PLAN), **facts)
    assert ci_ran.verify() == 0
    assert capsys.readouterr().out.count(f"::warning title={title}::") == 1
    github(PR_PLAN, ran(PR_PLAN), event="schedule", **facts)
    assert ci_ran.verify() == 0
    assert "::warning" not in capsys.readouterr().out, "a full run has no time limit"
    github(PR_PLAN, ran(PR_PLAN), event="push", **facts)
    monkeypatch.setenv("RELIED_ON", "5")
    assert ci_ran.verify() == 0
    said = capsys.readouterr().out
    assert "::notice title=Already tested::" in said
    assert said.count(f"::warning title={title}::") == 1, "also when it relied on an earlier run"


@pytest.mark.parametrize("event", ["pull_request", "push", *full_run.FULL_RUNS])
@pytest.mark.parametrize("days", [0, 1, 7, 8])
def test_an_accepted_advisory_past_its_date_warns_then_fails_the_full_run(
    github: Github,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    event: str,
    days: int,
) -> None:
    """D169: a date never fails a PR or a merge, and a full run only after a week of warnings."""
    github(PR_PLAN, ran(PR_PLAN), event=event)
    day = Clock.now(UTC).date() - timedelta(days=days)
    monkeypatch.setattr(ci_ran, "exceptions", lambda: {"web.yaml:3:GHSA-1": day})
    assert ci_ran.verify() == int(event in full_run.FULL_RUNS and days > 7)
    warned = "::warning title=Accepted advisory to revisit::web.yaml:3:GHSA-1"
    assert (warned in capsys.readouterr().out) is (days > 0)


def test_every_accepted_advisory_has_a_revisit_date() -> None:
    """Here and in the template, for pnpm and uv alike (D169). Not whether it has passed."""
    undated = [line for line, day in ci_ran.exceptions().items() if day is None]
    assert not undated, "end each line with `# revisit YYYY-MM-DD: why`:\n" + "\n".join(undated)


def test_accepted_advisories_are_found_wherever_they_are_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = {
        "template/web/pnpm-workspace.yaml.jinja": "    - GHSA-a # revisit 2026-12-08: no fix yet",
        "template/python/pyproject.toml.jinja": 'ignore = ["PYSEC-1"] # revisit 2027-01-31: why',
        "pyproject.toml": 'ignore-until-fixed = ["CVE-2026-1"]',
        "Makefile": "\tuv audit --ignore ghsa-b # revisit 2026-02-30: no such day",
        "a.yaml": "- GHSA-c # revisit 2026-12-08",
        "README.md": "GHSA-d",
        "off.yaml": "    # - GHSA-e # revisit 2026-01-01: commented out",
        "note.mk": "# CVE-2026-2 was fixed in 3.2.1",
        "after.yaml": "saveExact: true # not for GHSA-f",
    }
    for path, line in lines.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(f"{line}\n")
    git(tmp_path, "init", "--quiet")
    monkeypatch.setattr(ci_ran, "ROOT", tmp_path)
    assert ci_ran.exceptions() == {}, "nothing is tracked yet"
    git(tmp_path, "add", "-A")
    web, python, own, make, no_reason, *_ = (f"{path}:1:{line}" for path, line in lines.items())
    assert ci_ran.exceptions() == {
        web: date(2026, 12, 8),
        python: date(2027, 1, 31),
        own: None,
        make: None,
        no_reason: None,
    }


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
