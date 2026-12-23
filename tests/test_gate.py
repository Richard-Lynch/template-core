"""What `make check` renders, locally and in CI (D153): one combination here, every tier there.

CI's gate job runs the same `make check` as a person does (its name is a required check), so the
`CI=true` workflows-python sets in the devcontainer is what picks the full run. Two guards keep CI
from losing combinations unnoticed:

- the run itself: in a GitHub job, one that did not execute every combination fails
  (tests/kit/combinations.py);
- the wiring at the pinned refs, which `make e2e`'s job checks too, since a gate that never starts
  pytest can't fail itself.
"""

import copy
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from xdist.remote import WorkerInteractor

from tests.conftest import COMBOS, params
from tests.kit.combinations import COMBINATION, E2E_RUN, LINTED, Combinations, github_signals
from tests.kit.gate import SHARED_DIR
from tests.kit.render import TEMPLATE

CI_YML = TEMPLATE / ".github" / "workflows" / "ci.yml"
RULESET = TEMPLATE / ".github" / "rulesets" / "main.json"
ACTION = "Richard-Lynch/workflows-python/.github/actions/devcontainer-run"
LOCAL = "not e2e and not matrix"
(EVERYTHING_ON,) = [combo.id for combo in COMBOS if "all" in combo.tiers]


def environment(**env: str) -> dict[str, str]:
    """This process's, without what says it is a CI or a test run, plus ``env``."""
    drop = {"CI", "MAKEFLAGS", "MFLAGS", "MAKELEVEL", "ARGS", "PYTEST_ADDOPTS", SHARED_DIR}
    kept = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith("GITHUB_")}
    return kept | {"IN_DEVCONTAINER": "1"} | env


def command(target: str = "check", **env: str) -> str:
    """The pytest command line ``make <target>`` runs with ``env``."""
    printed = subprocess.run(
        ["make", "--dry-run", target],
        cwd=TEMPLATE,
        env=environment(**env),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (line,) = re.findall(r"^uv run (pytest .*)$", printed, re.MULTILINE)
    return line.strip()


def in_github(line: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Run that command line in what looks like a GitHub job but has no CI=true: the selection is
    real, the tests only pretend to run. test_template.py alone has every combination."""
    pretend = f"{sys.executable} -m {line} -n 0 -p tests.kit.pretend tests/test_template.py"
    return subprocess.run(
        ["bash", "-c", pretend],
        cwd=TEMPLATE,
        env=environment(GITHUB_STEP_SUMMARY="/dev/null", **env),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("env", [{}, {"CI": ""}, {"CI": "false"}, {"CI": "1"}], ids=str)
def test_only_ci_true_picks_the_full_run(env: dict[str, str]) -> None:
    assert command(**env) == command("test") == f"pytest -m '{LOCAL}'"
    assert command(CI="true") == command("test-full") == "pytest -m 'not e2e'"


def test_a_gate_that_runs_every_combination_passes() -> None:
    done = in_github(command(CI="true"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran all {len(COMBOS)}\n" in done.stdout
    assert all(f"\n  {combo.id}\n" in done.stdout for combo in COMBOS)


def test_a_gate_that_lost_ci_true_fails() -> None:
    """However it lost it: the variable unset or changed, or `make test` run instead. They are all
    the local command (above). What that runs is one combination, everything on and linted."""
    done = in_github(command())
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" in done.stdout
    assert f"ran 1 of {len(COMBOS)} ({EVERYTHING_ON});" in done.stdout
    assert done.stdout.count("\n  not run: ") == len(COMBOS) - 1
    assert done.stdout.count("\n  not linted: ") == len(params(full_lint=True)) - 1


@pytest.mark.parametrize(
    "args", [f'-m "{LOCAL}"', "-k test_renders_cleanly", "--collect-only"], ids=str
)
def test_a_gate_given_narrower_arguments_fails(args: str) -> None:
    """Through ARGS, as a workflow could. The second runs every combination but lints none."""
    done = in_github(command(CI="true", ARGS=args))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" in done.stdout


def test_a_gate_that_skips_a_combination_fails() -> None:
    done = in_github(command(CI="true"), PRETEND_SKIP="stacks=[]")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "  skipped, not run: stacks=[]\n" in done.stdout
    assert "  not run: stacks=[]\n" in done.stdout


def test_a_github_job_is_known_without_ci(tmp_path: Path) -> None:
    """devcontainers/ci's mount alone is enough; a local devcontainer has none of the signals."""
    nowhere = tmp_path / "none"
    for env in ({}, {"CI": ""}, {"CI": "false"}):
        assert github_signals(env, nowhere) == []
        assert github_signals(env, tmp_path) == [str(tmp_path)]
    assert github_signals({"CI": "1"}, nowhere) == ["CI"]
    assert github_signals({"GITHUB_STEP_SUMMARY": "x"}, nowhere) == ["GITHUB_STEP_SUMMARY"]


@pytest.mark.skipif(os.environ.get("CI") != "true", reason="only in CI's devcontainer")
def test_ci_still_has_a_signal_besides_ci() -> None:
    """So a devcontainers/ci that stops mounting its files is noticed while CI=true still works."""
    assert set(github_signals(os.environ)) - {"CI"}


# --- the record of what ran ---


def report(nodeid: str, data: dict[str, object], outcome: Any = "passed") -> pytest.TestReport:
    return pytest.TestReport(
        nodeid, ("x.py", 1, "x"), {}, outcome, None, "call", user_properties=list(data.items())
    )


def test_combinations_are_recognised_under_xdists_rewritten_ids() -> None:
    """xdist's own hook appends `@<group>` to a grouped test's id, here full of brackets."""
    items: list[Any] = []
    for combo, param in zip(COMBOS, params(), strict=True):
        found = [mark for mark in param.marks if getattr(mark, "name", "") == "xdist_group"]
        marks = [getattr(mark, "mark", mark) for mark in found]
        items.append(
            SimpleNamespace(
                nodeid=f"test_x[{combo.id}]", iter_markers=lambda _, marks=marks: marks, combo=combo
            )
        )
    config: Any = SimpleNamespace(getvalue=lambda _: True)
    hook: Any = WorkerInteractor.pytest_collection_modifyitems
    hook(None, config, items)
    record = Combinations(COMBOS, gate=True)
    for item in items:
        assert item._nodeid == f"test_x[{item.combo.id}]@{item.combo.id}"
        record.pytest_runtest_logreport(
            report(item._nodeid, {COMBINATION: item.combo.id, LINTED: True})
        )
    assert record.missing() == []
    assert record.lines()[0] == f"option combinations: ran all {len(COMBOS)}"


def test_a_partial_run_names_what_ran_and_what_was_skipped() -> None:
    total, record = len(COMBOS), Combinations(COMBOS, gate=False)
    more = "; `make test-full` runs them all"
    record.pytest_runtest_logreport(report("test_unit[default]", {}))
    assert record.lines() == [f"option combinations: ran 0 of {total}{more}"]
    record.pytest_runtest_logreport(report("a", {COMBINATION: "stacks=[]"}, "skipped"))
    skipped = "  skipped, not run: stacks=[]"
    assert record.lines() == [f"option combinations: ran 0 of {total}{more}", skipped]
    record.pytest_runtest_logreport(report("b", {COMBINATION: "default"}))
    assert record.lines() == [f"option combinations: ran 1 of {total} (default){more}", skipped]
    record.pytest_runtest_logreport(report("c", {COMBINATION: "stacks=[]"}, "failed"))
    assert record.lines() == [
        f"option combinations: ran 2 of {total}{more}",
        "  default",
        "  stacks=[]",
    ]


# --- the wiring at the pinned refs ---


def fetch(path: str) -> Any:
    url = f"https://raw.githubusercontent.com/{path}"
    with urllib.request.urlopen(url, timeout=30) as response:
        return yaml.safe_load(response.read())


def wiring() -> dict[str, Any]:
    """ci.yml's gate, the reusable workflow it calls and the action that one calls, as pinned."""
    caller = yaml.safe_load(CI_YML.read_text())["jobs"]["gate"]
    path, ref = caller["uses"].split("@")
    owner, repo, file = path.split("/", 2)
    called = fetch(f"{owner}/{repo}/{ref}/{file}")
    uses = [step["uses"] for step in called["jobs"]["gate"]["steps"]]
    (pinned,) = [use.split("@")[1] for use in uses if use.startswith(ACTION)]
    action = fetch(f"{owner}/{repo}/{pinned}/.github/actions/devcontainer-run/action.yml")
    return {"caller": caller, "called": called, "action": action}


def wired(caller: dict[str, Any], called: dict[Any, Any], action: dict[str, Any]) -> None:
    """The gate job runs `make check`, with CI=true and nothing else that could change it.

    Exact on purpose: whatever a bump adds here gets looked at.
    """
    assert caller["with"] == {"fetch-depth": 0}
    job = called["jobs"]["gate"]
    default = called[True]["workflow_call"]["inputs"]["target"]["default"]  # YAML 1.1: `on` is True
    rules = json.loads(RULESET.read_text())["rules"]
    (checks,) = [rule for rule in rules if rule["type"] == "required_status_checks"]
    required = {c["context"] for c in checks["parameters"]["required_status_checks"]}
    assert f"gate / {job['name']}".replace("${{ inputs.target }}", default) in required
    assert default == "check"

    (step,) = [s for s in job["steps"] if s["uses"].startswith(ACTION)]
    assert step["with"]["run"] == 'make "$TARGET"'
    assert step["with"]["env"].splitlines() == [
        "GH_TOKEN=${{ github.token }}",
        "TARGET=${{ inputs.target }}",
    ]
    (container,) = [s for s in action["runs"]["steps"] if "runCmd" in s.get("with", {})]
    assert container["with"]["runCmd"] == "${{ inputs.run }}"
    assert container["with"]["env"].splitlines() == ["CI=true", "UV_LOCKED=1", "${{ inputs.env }}"]
    for part in (job, step, container):
        assert not {"if", "continue-on-error"} & part.keys(), "it could be skipped, or fail unseen"


@pytest.mark.ci_contract
def test_cis_gate_is_wired_to_run_make_check_with_ci_true() -> None:
    """Read at the tag ci.yml pins, so the PR that bumps it to a changed one fails."""
    wired(**wiring())


def gate_step(parts: dict[str, Any]) -> dict[str, Any]:
    return next(s for s in parts["called"]["jobs"]["gate"]["steps"] if s["uses"].startswith(ACTION))


def container_step(parts: dict[str, Any]) -> dict[str, Any]:
    return next(s for s in parts["action"]["runs"]["steps"] if "runCmd" in s.get("with", {}))


def with_args(parts: dict[str, Any]) -> None:
    gate_step(parts)["with"]["env"] += f'ARGS=-m "{LOCAL}"\n'


def with_target(parts: dict[str, Any]) -> None:
    gate_step(parts)["with"]["env"] = "GH_TOKEN=${{ github.token }}\nTARGET=test\n"


def without_ci(parts: dict[str, Any]) -> None:
    container_step(parts)["with"]["runCmd"] = "unset CI; ${{ inputs.run }}"


def ci_false(parts: dict[str, Any]) -> None:
    container_step(parts)["with"]["env"] = "CI=false\nUV_LOCKED=1\n${{ inputs.env }}\n"


def test_a_changed_wiring_is_noticed() -> None:
    changes: list[Callable[[dict[str, Any]], None]] = [with_args, with_target, without_ci, ci_false]
    pinned = wiring()
    for change in changes:
        parts = copy.deepcopy(pinned)
        change(parts)
        with pytest.raises(AssertionError):
            wired(**parts)


def test_the_e2e_job_checks_the_wiring_and_is_not_taken_for_the_gate() -> None:
    assert command("e2e").startswith(f"pytest -m '{E2E_RUN}' ")
