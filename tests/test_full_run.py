"""`make release` needs a full run that passed on its commit, `make full-run` starts one (D156)."""

import json
from collections.abc import Callable

import pytest

from tools import fleet_discovery, full_run
from tools.full_run import GhError

HEAD = "a" * 40
OLD, NEW = "2026-12-24T02:00:00Z", "2026-12-25T02:00:00Z"


def run(conclusion: str | None, created: str = NEW) -> dict[str, object]:
    status = "completed" if conclusion else "in_progress"
    return {
        "id": 7,
        "status": status,
        "conclusion": conclusion,
        "created_at": created,
        "html_url": f"https://example.com/{conclusion}",
    }


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[tuple[str, ...]]]:
    """GitHub with these runs by event; what else `gh` was asked is in the list returned."""

    def having(
        older: tuple[dict[str, object], ...] = (), **events: dict[str, object]
    ) -> list[tuple[str, ...]]:
        asked: list[tuple[str, ...]] = []

        def gh(*args: str) -> str:
            path = args[1]
            if args[0] == "api":
                assert path.startswith("repos/code-is-magic/template-core/")
            else:
                assert args[args.index("-R") + 1] == "code-is-magic/template-core"
            if args[0] == "api" and "/runs?" in path:
                assert f"head_sha={HEAD}" in path, "only runs of this very commit count"
                found = [one for event, one in events.items() if f"event={event}&" in path]
                return json.dumps({"workflow_runs": found})
            if args[0] == "api":
                return f"{HEAD}\n"
            if args[:2] == ("run", "list"):
                assert args[args.index("--commit") + 1] == HEAD
                every = [*older, *events.values()]
                listed = [
                    {"databaseId": r["id"], "conclusion": r["conclusion"] or "", "url": "x"}
                    for r in every
                ]
                return json.dumps(listed)
            asked.append(args)
            return ""

        monkeypatch.setattr(full_run, "gh", gh)
        return asked

    return having


def test_full_runs_and_the_fleet_name_the_same_repository() -> None:
    assert full_run.REPO == fleet_discovery.TEMPLATE


@pytest.mark.parametrize("event", full_run.FULL_RUNS)
def test_a_commit_whose_full_run_passed_may_be_released(
    github: Callable[..., object], event: str
) -> None:
    github(**{event: run("success")})
    assert full_run.refusal(HEAD) is None


@pytest.mark.parametrize(
    ("runs", "why"),
    [
        ({}, "no full run on"),
        ({"schedule": run(None)}, "has not finished"),
        ({"schedule": run("failure")}, "ended in failure"),
        ({"workflow_dispatch": run("cancelled")}, "ended in cancelled"),
        ({"schedule": run("success", OLD), "workflow_dispatch": run("failure")}, "failure"),
    ],
    ids=["none", "running", "failed", "cancelled", "failed-since"],
)
def test_a_release_is_refused_without_a_full_run_that_passed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: Callable[..., object],
    runs: dict[str, dict[str, object]],
    why: str,
) -> None:
    """A run of a PR or a push to main is none: only the two events are asked for."""
    github(**runs)
    refusal = full_run.refusal
    monkeypatch.setattr(full_run, "refusal", lambda _: refusal(HEAD))
    assert full_run.main(["require"]) == 1
    assert why in capsys.readouterr().err


def test_a_release_is_refused_when_github_does_not_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def gh(*args: str) -> str:
        msg = "HTTP 502"
        raise GhError(msg)

    monkeypatch.setattr(full_run, "gh", gh)
    assert full_run.main(["require"]) == 1
    assert "HTTP 502" in capsys.readouterr().err


def test_make_full_run_repairs_an_older_failure_that_dk_rejects(
    github: Callable[..., list[tuple[str, ...]]], capsys: pytest.CaptureFixture[str]
) -> None:
    """The newest run passed, which is enough for `require` but not for `dk release tag`."""
    failed = run("failure", OLD) | {"id": 3}
    commands = github((failed,), schedule=run("success"))
    assert full_run.refusal(HEAD) is None
    assert full_run.main(["start"]) == 0
    assert [" ".join(args) for args in commands] == [
        "run rerun 3 -R code-is-magic/template-core --failed"
    ]
    assert "passed" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("runs", "asked"),
    [
        ({}, ["workflow run ci.yml -R code-is-magic/template-core --ref main"]),
        ({"schedule": run("failure")}, ["run rerun 7 -R code-is-magic/template-core --failed"]),
        ({"schedule": run(None)}, []),
        ({"schedule": run("success")}, []),
    ],
    ids=["none", "failed", "running", "passed"],
)
def test_make_full_run_starts_only_what_the_commit_lacks(
    github: Callable[..., list[tuple[str, ...]]],
    runs: dict[str, dict[str, object]],
    asked: list[str],
) -> None:
    commands = github(**runs)
    assert full_run.main(["start"]) == 0
    assert [" ".join(args) for args in commands] == asked
