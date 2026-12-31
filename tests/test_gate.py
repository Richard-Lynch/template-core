"""What `make check` renders, locally and in CI (D153, D156): one combination here, those chosen
for the commit there.

CI's gate job runs the same `make check` as a person does (its name is a required check), so being
in a GitHub job is what picks its tests. Two guards notice tests lost by accident:

- the run itself: in a GitHub job, one that did not execute every chosen combination, or that left
  out any other test of its own, fails (tests/kit/combinations.py);
- CI's last job, outside the container, which reads what ran from the logs (tests/test_ci_ran.py):
  a gate that never starts pytest can't fail itself.
"""

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import COMBOS, JOB, params, pytest_itemcollected
from tests.kit.combinations import COMBINATION, RENDERED, Combinations
from tests.kit.docker import host_env
from tests.kit.gate import clean_env, devcontainer_env
from tests.kit.github_job import in_github_job
from tests.kit.render import TEMPLATE
from tools import ci_ran
from tools.select_tests import PARTS

LOCAL = "not e2e and not matrix and not update"
IN_JOB, NOT_IN_JOB = "IN_GITHUB_JOB=yes", "IN_GITHUB_JOB="  # as the Makefile finds out itself
WHOLE = "PART="  # not one of the parts that CI's jobs share the tests out in
(EVERYTHING_ON,) = [combo.id for combo in COMBOS if "all" in combo.tiers]
PR = [combo for combo in COMBOS if "pr" in combo.tiers]


def environment(**env: str) -> dict[str, str]:
    """This process's, without what says it is a CI or a test run, plus ``env``."""
    drop = {"CI", "PYTEST_ADDOPTS", "PART"}
    kept = {k: v for k, v in clean_env().items() if k not in drop and not k.startswith("GITHUB_")}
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
        env=environment(**JOB | env),
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_github_job_picks_the_chosen_combinations_and_anything_else_one() -> None:
    selected = "pytest -m 'not e2e' --combinations=selected"
    assert command("check", IN_JOB, WHOLE) == command("test-selected", WHOLE) == selected
    assert command("check", IN_JOB).split() == [*selected.split(), "--part=1"]
    assert command("test-selected", "PART=2").split() == [*selected.split(), "--part=2"]
    assert command("check", NOT_IN_JOB) == command("test") == f"pytest -m '{LOCAL}'"
    everything = "pytest -m 'not e2e' --combinations=all"
    for where in (IN_JOB, NOT_IN_JOB):
        assert command("check-full", where, WHOLE) == command("test-full", WHOLE) == everything
    assert command("check-full", IN_JOB).split() == [*everything.split(), "--part=1"]


def test_the_template_update_tests_run_in_ci_but_not_in_a_local_check() -> None:
    def collected(line: str) -> str:
        argv = f"{sys.executable} -m {line} --collect-only -q -n 0 tests/test_update.py"
        argv += " --not-the-gate=nested"
        return subprocess.run(
            ["bash", "-c", argv],
            cwd=TEMPLATE,
            env=environment(**JOB),
            capture_output=True,
            text=True,
            check=False,
        ).stdout

    assert "tests/test_update.py::" not in collected(command("test"))
    for target in ("test-selected", "test-full"):
        assert "test_a_deleted_seed_stays_deleted" in collected(command(target, WHOLE)), target


def test_a_rendered_project_never_inherits_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Some targets do less outside CI: a test would pass on one machine and fail on another."""
    monkeypatch.setenv("CI", "true")
    for env in (clean_env(), devcontainer_env(tmp_path), host_env()):
        assert "CI" not in env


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
    done = in_github(command(target, IN_JOB, WHOLE), PRETEND_PLAN=plan)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran all {len(COMBOS)}\n" in done.stdout
    assert all(f"\n  {combo.id}\n" in done.stdout for combo in COMBOS)


def test_a_prs_gate_runs_exactly_the_pr_set() -> None:
    done = in_github(command("check", IN_JOB, WHOLE), PRETEND_PLAN="pr")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"option combinations: ran {len(PR)} of {len(COMBOS)};" in done.stdout
    (ran,) = ci_ran.records(done.stdout)
    assert ran["combinations"] == ran["linted"] == [combo.id for combo in PR]
    assert ran["modules"] == ["tests/test_template.py"]


@pytest.mark.parametrize("plan", ["pr", "everything"])
def test_the_parts_run_every_test_once(plan: str) -> None:
    """Each passes on its own, and between them they run what one run of everything does."""

    def passed(done: subprocess.CompletedProcess[str]) -> list[str]:
        assert done.returncode == 0, done.stdout + done.stderr
        return re.findall(r"^PASSED (\S.*)$", done.stdout, re.MULTILINE)

    whole = in_github(command("check", IN_JOB, WHOLE), "-n 0 -rA", PRETEND_PLAN=plan)
    parts = [
        in_github(command("check", IN_JOB, f"PART={part}"), "-n 2 -rA", PRETEND_PLAN=plan)
        for part in range(1, PARTS + 1)
    ]
    plain = [test.split("@")[0] for part in parts for test in passed(part)]
    assert sorted(plain) == sorted(test.split("@")[0] for test in passed(whole))
    records = [one for part in parts for one in ci_ran.records(part.stdout)]
    assert ci_ran.names(records, "parts") == {f"{n} of {PARTS}" for n in range(1, PARTS + 1)}
    assert len(ci_ran.names(records, "collected")) == 1


def test_a_prs_gate_that_leaves_one_of_the_pr_set_out_fails() -> None:
    done = in_github(command("check", IN_JOB, WHOLE), PRETEND_PLAN="pr", PRETEND_SKIP="stacks=[db]")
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
    [f'-m "{LOCAL}"', "-m e2e", "-k test_renders_cleanly", "--collect-only"],
)
def test_a_gate_given_narrower_arguments_fails(args: str) -> None:
    """Through ARGS, as a workflow could: `make e2e`'s own marker expression is no way out."""
    done = in_github(command("check", IN_JOB, WHOLE, ARGS=args))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" in done.stdout


def test_a_gate_that_skips_a_combination_fails() -> None:
    done = in_github(command("check", IN_JOB, WHOLE), PRETEND_SKIP="stacks=[]")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "  skipped, not run: stacks=[]\n" in done.stdout
    assert "  not run: stacks=[]\n" in done.stdout


@pytest.mark.parametrize("workers", ["-n 0", "-n 2"])
@pytest.mark.parametrize(
    "args",
    [
        "-k 'not test_pyproject'",
        "--deselect tests/test_template.py::test_pyproject",
        "-k 'not (test_pyproject and default)'",
    ],
)
def test_a_gate_that_drops_one_test_fails(args: str, workers: str) -> None:
    """Every combination ran, and every file: only the test itself is missing."""
    done = in_github(command("check", IN_JOB, WHOLE), f"{args} {workers}", PRETEND_PLAN="pr")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ERROR: this is CI's gate" not in done.stdout
    assert "\n  deselected: tests/test_template.py::test_pyproject[default" in done.stdout


def test_an_e2e_run_that_drops_one_of_its_tests_fails() -> None:
    line = command("e2e").replace("--basetemp=.e2e ", "")
    line = line.replace("--durations=0 --durations-min=1", "").strip()
    argv = f"{sys.executable} -m {line} -p tests.kit.pretend tests/test_e2e.py"
    for extra, code in (("", 0), ("-k 'not test_web'", 1)):
        done = subprocess.run(
            ["bash", "-c", f"{argv} {extra}"],
            cwd=TEMPLATE,
            env=environment(**JOB),
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == code, done.stdout + done.stderr
        assert ("\n  deselected: tests/test_e2e.py::test_web" in done.stdout) is bool(code)


def test_only_a_known_reason_may_skip_a_test_in_ci() -> None:
    ci, here = (Combinations(COMBOS, gate=False, record=record) for record in (True, False))
    for why in ("no python stack", "flaky"):
        skipped = report("x", {}, "skipped", "setup")
        skipped.longrepr = ("x.py", 1, f"Skipped: {why}")
        for plugin in (ci, here):
            plugin.pytest_runtest_logreport(skipped)
    assert ci.left_out() == ["skipped: x (Skipped: flaky)"]
    assert here.left_out() == []


@pytest.mark.parametrize("target", ["check", "e2e"])
@pytest.mark.parametrize("lost", [{"CI": ""}, {"CI": "false"}, {"UV_LOCKED": ""}], ids=str)
def test_a_job_without_the_actions_variables_fails(target: str, lost: dict[str, str]) -> None:
    line = command(target, IN_JOB, WHOLE).split(" --basetemp")[0]
    done = in_github(line, "-n 0 --collect-only", **lost)
    assert done.returncode == pytest.ExitCode.USAGE_ERROR, done.stdout + done.stderr
    assert "a GitHub job must set" in done.stderr


def test_the_e2e_run_says_it_is_not_the_gate() -> None:
    assert command("e2e").startswith("pytest --not-the-gate=e2e -m e2e ")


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
    done = in_github(command("check", IN_JOB, WHOLE), "tests/test_web_module.py -n 2 -v")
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
