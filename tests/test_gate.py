"""What `make check` renders, locally and in CI (D153, D156): one combination here, those chosen
for the commit there.

CI's gate job runs the same `make check` as a person does (its name is a required check), so being
in a GitHub job is what picks its tests. Three guards notice combinations lost by accident:

- the run itself: in a GitHub job, one that did not execute every chosen combination fails
  (tests/kit/combinations.py);
- the wiring at the pinned refs, which `make e2e`'s job checks too, since a gate that never starts
  pytest can't fail itself;
- CI's last job, outside the container, which reads what ran from the logs (tests/test_ci_ran.py).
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

from tests.conftest import COMBOS, params, pytest_itemcollected
from tests.kit.combinations import COMBINATION, RENDERED, Combinations
from tests.kit.github_job import in_github_job
from tests.kit.render import TEMPLATE
from tools import ci_ran

CI_YML = TEMPLATE / ".github" / "workflows" / "ci.yml"
RULESET = TEMPLATE / ".github" / "rulesets" / "main.json"
ACTION = "Richard-Lynch/workflows-python/.github/actions/devcontainer-run"
LOCAL = "not e2e and not matrix and not update"
IN_JOB, NOT_IN_JOB = "IN_GITHUB_JOB=yes", "IN_GITHUB_JOB="  # as the Makefile finds out itself
TARGET = (
    "${{ (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') "
    "&& 'check-full' || 'check' }}"
)
(EVERYTHING_ON,) = [combo.id for combo in COMBOS if "all" in combo.tiers]
PR = [combo for combo in COMBOS if "pr" in combo.tiers]


def environment(**env: str) -> dict[str, str]:
    """This process's, without what says it is a CI or a test run, plus ``env``."""
    drop = {"CI", "MAKEFLAGS", "MFLAGS", "MAKELEVEL", "ARGS", "PYTEST_ADDOPTS"}
    kept = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith("GITHUB_")}
    return kept | {"IN_DEVCONTAINER": "1"} | env


def command(*make: str, **env: str) -> str:
    """The pytest command line ``make <make>`` runs with ``env``."""
    printed = subprocess.run(
        ["make", "--dry-run", *make],
        cwd=TEMPLATE,
        env=environment(**env),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (line,) = re.findall(r"^uv run (pytest .*)$", printed, re.MULTILINE)
    return line.strip()


def in_github(line: str, args: str = "-n 0", **env: str) -> subprocess.CompletedProcess[str]:
    """Run that command line as in a GitHub job: the selection is real, the tests only pretend to
    run. test_template.py alone has every combination."""
    pretend = f"{sys.executable} -m {line} -p tests.kit.pretend tests/test_template.py {args}"
    return subprocess.run(
        ["bash", "-c", pretend],
        cwd=TEMPLATE,
        env=environment(**env),
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_github_job_picks_the_chosen_combinations_and_anything_else_one() -> None:
    selected = "pytest -m 'not e2e' --combinations=selected"
    assert command("check", IN_JOB) == command("test-selected") == selected
    assert command("check", NOT_IN_JOB) == command("test") == f"pytest -m '{LOCAL}'"
    everything = "pytest -m 'not e2e' --combinations=all"
    for where in (IN_JOB, NOT_IN_JOB):
        assert command("check-full", where) == command("test-full") == everything


def test_the_template_update_tests_run_in_ci_but_not_in_a_local_check() -> None:
    def collected(line: str) -> str:
        argv = f"{sys.executable} -m {line} --collect-only -q -n 0 tests/test_update.py"
        argv += " --not-the-gate=nested"
        return subprocess.run(
            ["bash", "-c", argv],
            cwd=TEMPLATE,
            env=environment(),
            capture_output=True,
            text=True,
            check=False,
        ).stdout

    assert "tests/test_update.py::" not in collected(command("test"))
    for target in ("test-selected", "test-full"):
        assert "test_a_deleted_seed_stays_deleted" in collected(command(target)), target


def test_only_a_mounted_command_file_is_a_github_job(tmp_path: Path) -> None:
    """Not a path that is missing, or that is there but was left behind rather than mounted."""
    leftover = tmp_path / "step-summary"
    leftover.touch()
    for path in (tmp_path / "missing", tmp_path, leftover, Path("/dev/null")):
        assert not in_github_job(path), path
    assert in_github_job(Path("/dev"))  # a mount on Linux and macOS


@pytest.mark.skipif(in_github_job(), reason="the job's own mount decides, whatever is set")
@pytest.mark.parametrize(
    "env",
    [
        *({"CI": ci} for ci in ("", "false", "1", "true")),
        *({"GITHUB_STEP_SUMMARY": path} for path in ("/dev/null", "/no/such/file", __file__)),
    ],
    ids=str,
)
def test_variables_do_not_make_a_run_a_github_job(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> None:
    """Set in a person's devcontainer, they neither pick the full run nor enforce one."""
    assert command("check", **env) == command("test")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert not in_github_job()


@pytest.mark.parametrize("target", ["check", "check-full"])
def test_a_gate_that_runs_every_combination_passes(target: str) -> None:
    """A change that needs everything, and a full run whatever the commit changed."""
    plan = "everything" if target == "check" else "pr"
    done = in_github(command(target, IN_JOB), PRETEND_PLAN=plan)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran all {len(COMBOS)}\n" in done.stdout
    assert all(f"\n  {combo.id}\n" in done.stdout for combo in COMBOS)


def test_a_prs_gate_runs_exactly_the_pr_set() -> None:
    done = in_github(command("check", IN_JOB), PRETEND_PLAN="pr")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran {len(PR)} of {len(COMBOS)};" in done.stdout
    (ran,) = ci_ran.records(done.stdout)
    assert ran["combinations"] == ran["linted"] == [combo.id for combo in PR]
    assert ran["modules"] == ["tests/test_template.py"]


def test_a_prs_gate_that_leaves_one_of_the_pr_set_out_fails() -> None:
    done = in_github(command("check", IN_JOB), PRETEND_PLAN="pr", PRETEND_SKIP="stacks=[db]")
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"must run the {len(PR)} combinations chosen for this commit" in done.stdout
    assert done.stdout.count("\n  not run: ") == 1


def test_a_gate_that_ran_the_local_tests_fails() -> None:
    """Such as `make test`. That runs one combination, everything on and linted."""
    done = in_github(command("test"))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" in done.stdout
    assert f"ran 1 of {len(COMBOS)} ({EVERYTHING_ON});" in done.stdout
    assert done.stdout.count("\n  not run: ") == len(COMBOS) - 1
    assert done.stdout.count("\n  not linted: ") == len(params(full_lint=True)) - 1


@pytest.mark.parametrize(
    "args",
    [f'-m "{LOCAL}"', '-m "e2e or ci_contract"', "-k test_renders_cleanly", "--collect-only"],
)
def test_a_gate_given_narrower_arguments_fails(args: str) -> None:
    """Through ARGS, as a workflow could: `make e2e`'s own marker expression is no way out."""
    done = in_github(command("check", IN_JOB, ARGS=args))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" in done.stdout


def test_a_gate_that_skips_a_combination_fails() -> None:
    done = in_github(command("check", IN_JOB), PRETEND_SKIP="stacks=[]")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "  skipped, not run: stacks=[]\n" in done.stdout
    assert "  not run: stacks=[]\n" in done.stdout


def test_the_e2e_run_says_it_is_not_the_gate_and_checks_the_wiring() -> None:
    assert command("e2e").startswith("pytest --not-the-gate=e2e -m 'e2e or ci_contract' ")


# --- tests of one group run on one worker (D155) ---

RAN = re.compile(r"^\[(gw\d+)\] .*\bPASSED (\S+?)(?:\[(.*)\])?\s*$", re.MULTILINE)


def workers(done: subprocess.CompletedProcess[str]) -> dict[str, set[str]]:
    """From a `-v` run on several workers: which of them ran each combination (or plain test)."""
    found: dict[str, set[str]] = {}
    for worker, test, param in RAN.findall(done.stdout):
        found.setdefault(param or test, set()).add(worker)
    return found


def test_each_combinations_tests_run_on_one_worker() -> None:
    """The gate's real command, tests, groups and ids on 2 workers, which also have to report every
    combination to the controller for this run to pass."""
    done = in_github(command("check", IN_JOB), "tests/test_web_module.py -n 2 -v")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran all {len(COMBOS)}\n" in done.stdout
    ran = workers(done)
    combinations = {combo.id: ran[combo.id] for combo in COMBOS}
    assert [i for i, on in combinations.items() if len(on) > 1] == [], "each is rendered per worker"
    assert len(set().union(*combinations.values())) == 2, "both workers had some"
    web = [
        "tests/test_web_module.py::test_a_module_has_the_hex_layers_and_passes_the_gate",
        "tests/test_web_module.py::test_lint_holds_a_module_to_its_layers",
    ]
    assert len(ran[web[0]] | ran[web[1]]) == 1


def test_xdist_still_ignores_a_group_with_a_bracket_in_its_name(tmp_path: Path) -> None:
    """Why `group_name` rewrites the ids. Once this fails, xdist reads such a name: delete this test
    and `group_name`, and give `xdist_group` the combination's id."""
    tests = [f"@pytest.mark.xdist_group('a[b]')\ndef test_{n}(): pass\n" for n in range(6)]
    (tmp_path / "test_x.py").write_text("import pytest\n" + "".join(tests))
    args = f"-n 2 --dist loadgroup -v -p no:randomly -p no:cacheprovider --rootdir={tmp_path}"
    done = subprocess.run(
        [sys.executable, "-m", "pytest", *args.split(), "test_x.py"],
        cwd=tmp_path,
        env=environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    ran = workers(done)
    assert len(ran) == 6
    assert set().union(*ran.values()) == {"gw0", "gw1"}, "fixed upstream: see this test's docstring"


# --- the record of what ran ---


def report(
    nodeid: str, data: dict[str, object], outcome: Any = "passed", when: Any = "call"
) -> pytest.TestReport:
    return pytest.TestReport(
        nodeid, ("x.py", 1, "x"), {}, outcome, None, when, user_properties=list(data.items())
    )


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


def test_a_run_says_how_often_it_rendered_each_combination() -> None:
    """Once each is what the groups are for; counted when a test's setup rendered it."""
    record = Combinations(COMBOS, gate=False)
    for when, combination in [
        ("setup", "default"),
        ("call", "default"),
        ("setup", "stacks=[]"),
        ("setup", "stacks=[]"),
    ]:
        data: dict[str, object] = {COMBINATION: combination, RENDERED: True}
        record.pytest_runtest_logreport(report("x", data, when=when))
    assert record.lines()[-2:] == [
        "  3 renders of 2 combinations",
        "  rendered 2 times: stacks=[]",
    ]


def test_a_test_skipped_before_it_starts_still_names_its_combination() -> None:
    """The combination is on the test from its collection, not from a fixture a skip prevents."""
    item: Any = SimpleNamespace(
        callspec=SimpleNamespace(params={"project": COMBOS[0]}), user_properties=[]
    )
    pytest_itemcollected(item)
    assert item.user_properties == [(COMBINATION, COMBOS[0].id)]


# --- the wiring at the pinned refs ---


def fetch(path: str) -> Any:
    url = f"https://raw.githubusercontent.com/{path}"
    with urllib.request.urlopen(url, timeout=30) as response:
        return yaml.safe_load(response.read())


@pytest.fixture(scope="module")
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
    """The gate job runs `make check` through devcontainers/ci, with nothing that could change it.

    Exact on purpose: whatever a bump adds here gets looked at.
    """
    assert caller.keys() == {"uses", "permissions", "with"}, "an `if` could skip it"
    assert caller["with"] == {"fetch-depth": 0, "target": TARGET}  # `check` on a PR and on main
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
    assert container["uses"].startswith("devcontainers/ci@")  # its mount says it is a GitHub job
    assert container["with"]["runCmd"] == "${{ inputs.run }}"
    assert container["with"]["env"].splitlines() == ["CI=true", "UV_LOCKED=1", "${{ inputs.env }}"]
    for part in (job, step, container):
        assert not {"if", "continue-on-error"} & part.keys(), "it could be skipped, or fail unseen"


@pytest.mark.ci_contract
def test_cis_gate_is_wired_to_run_make_check(wiring: dict[str, Any]) -> None:
    """Read at the tag ci.yml pins, so the PR that bumps it to a changed one fails."""
    wired(**wiring)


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


def skipped(parts: dict[str, Any]) -> None:
    parts["caller"]["if"] = False


def red_is_green(parts: dict[str, Any]) -> None:
    parts["caller"]["continue-on-error"] = True


@pytest.mark.parametrize("change", [with_args, with_target, without_ci, skipped, red_is_green])
def test_a_changed_wiring_is_noticed(
    wiring: dict[str, Any], change: Callable[[dict[str, Any]], None]
) -> None:
    parts = copy.deepcopy(wiring)
    change(parts)
    with pytest.raises(AssertionError):
        wired(**parts)
