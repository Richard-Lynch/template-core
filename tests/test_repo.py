"""This repo dogfoods what it generates: shared files never drift from the rendered ones (D38)."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
import yaml

from tests.conftest import shared_or_unusable_names
from tests.kit.render import TEMPLATE, render
from tools import docs_index
from tools.dogfood import (
    HELLO,
    HELLO_DIRS,
    SHARED,
    WEB_HELLO_DIR,
    hello_sources,
    render_scaffold,
    web_hello_sources,
)
from tools.select_tests import FULL_RUNS, PARTS, e2e_stacks

E2E_CHECK = "make e2e (devcontainer)"  # the required check


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return render(
        tmp_path_factory.mktemp("lib") / "p", project_name="template-core", kind="library"
    )


@pytest.mark.parametrize("path", SHARED)
def test_shared_file_is_the_rendered_one(library: Path, path: str) -> None:
    """Same image, entrypoint, hooks and tools as every generated repo: `make dogfood`."""
    assert (TEMPLATE / path).read_text() == (library / path).read_text(), path


def test_image_tool_pins_match_the_lock() -> None:
    """The dev image's prek/copier ARGs and this repo's uv.lock name the same versions."""
    dockerfile = (TEMPLATE / ".devcontainer" / "Dockerfile").read_text()
    lock = tomllib.loads((TEMPLATE / "uv.lock").read_text())
    locked = {p["name"]: p["version"] for p in lock["package"]}
    for arg, package in (("PREK_VERSION", "prek"), ("COPIER_VERSION", "copier")):
        (pinned,) = re.findall(rf"^ARG {arg}=(\S+)$", dockerfile, flags=re.MULTILINE)
        assert pinned == locked[package], f"{arg}={pinned} but uv.lock has {locked[package]}"


def test_actionlint_checks_the_scripts_in_workflows(tmp_path: Path) -> None:
    """D194: actionlint says nothing when it has no shellcheck, so the image has to have it."""
    workflow = tmp_path / "x.yml"
    workflow.write_text(
        "on: push\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - run: ls $HOME\n"
    )
    argv = ["actionlint", str(workflow)]
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    assert "SC2086" in done.stdout, done.stdout + done.stderr


def test_the_hooks_typos_and_ruff_skip_the_same_archive() -> None:
    """None can read another's list. https://github.com/Richard-Lynch/template-core/issues/335"""
    hooks = yaml.safe_load((TEMPLATE / ".pre-commit-config.yaml").read_text())
    archive = {hooks["exclude"].removeprefix("^")}
    typos = tomllib.loads((TEMPLATE / "_typos.toml").read_text())
    ruff = tomllib.loads((TEMPLATE / "pyproject.toml").read_text())["tool"]["ruff"]
    assert set(typos["files"]["extend-exclude"]) - {"uv.lock"} == archive
    assert set(ruff["extend-exclude"]) - {"template"} == archive


# pytest where two stats of one file never agree on its inode number. Run with `-P`, so only the
# config's `pythonpath` puts the root on sys.path, as when `pytest` itself is run.
UNSTABLE_INODES = """
import os, sys
import pytest

os.path.samefile = lambda *paths: False
sys.exit(pytest.main(["-n", "0", "--collect-only", "-q"]))
"""


def test_collection_does_not_need_stable_inode_numbers(tmp_path: Path) -> None:
    """D161, https://github.com/Richard-Lynch/template-core/issues/295: no mismatch error with
    this repo's pytest config, and the tests still import from the root and from `tests`."""
    shutil.copy(TEMPLATE / "pyproject.toml", tmp_path)
    (tmp_path / "at_root.py").touch()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "__init__.py").touch()
    (tmp_path / "tests" / "conftest.py").write_text("NOW = 1\n")
    (tmp_path / "tests" / "test_one.py").write_text(
        "import at_root\nfrom tests.conftest import NOW\n\ndef test_one(): pass\n"
    )
    argv = [sys.executable, "-P", "-c", UNSTABLE_INODES]
    done = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "tests/test_one.py::test_one" in done.stdout


HYPHENS = "a-b/__init__.py a-b/pkg/__init__.py a-b/pkg/test_x.py "
HYPHENS += "c-d/__init__.py c-d/pkg/__init__.py c-d/pkg/test_x.py"


@pytest.mark.parametrize(
    ("files", "refused"),
    [
        ("a/__init__.py a/test_x.py b/__init__.py b/test_x.py", ""),
        (HYPHENS, HYPHENS),
        ("test_a.test_b.py test_a/__init__.py test_a/test_b.py", "test_a.test_b.py"),
        ("a/test_x.py", "a/test_x.py"),
        ("test_repo.py test_repo/__init__.py test_repo/test_more.py", "test_repo.py"),
    ],
    ids=["packages", "directory-name", "dotted-file", "no-package", "module-and-package"],
)
def test_a_layout_that_shares_module_names_is_refused(files: str, refused: str) -> None:
    layout = {PurePosixPath("tests", name) for name in ["__init__.py", *files.split()]}
    assert shared_or_unusable_names(layout) == [f"tests/{name}" for name in refused.split()]


def test_a_package_that_would_hide_this_file_stops_the_run(tmp_path: Path) -> None:
    """tests/conftest.py checks before it collects, so no layout can hide the check."""
    for path in TEMPLATE.iterdir():
        if path.name not in {"tests", ".git"}:
            (tmp_path / path.name).symlink_to(path)
    shutil.copytree(TEMPLATE / "tests", tmp_path / "tests")
    (tmp_path / "tests" / "test_repo").mkdir()
    (tmp_path / "tests" / "test_repo" / "__init__.py").touch()
    argv = [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/test_gate.py"]
    done = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == pytest.ExitCode.USAGE_ERROR, done.stdout + done.stderr
    assert "tests/test_repo.py" in done.stderr


def test_uv_floor_is_the_generated_repos(library: Path) -> None:
    """This repo needs the same uv as the repos it generates."""
    ours, theirs = (
        tomllib.loads(path.read_text())["tool"]["uv"]["required-version"]
        for path in (TEMPLATE / "pyproject.toml", library / "python" / "pyproject.toml")
    )
    assert ours == theirs


def test_makefile_has_the_targets_ci_runs() -> None:
    """What the reusable workflow's jobs run (the gate, of either size, and audit), `make e2e`."""
    targets = set(re.findall(r"^([\w-]+):", (TEMPLATE / "Makefile").read_text(), re.MULTILINE))
    assert {"check", "check-full", "audit", "e2e"} <= targets


type Job = dict[str, Any]
SOME_CHOSEN = "steps.choose.outputs.tests != 'none'"
UNLESS_TESTED = "${{ !cancelled() && !needs.already.outputs.run }}"
RESULT = re.compile(r"\$\{\{ needs\.([\w-]+)\.result \}\}")


@pytest.fixture
def ci_jobs() -> dict[str, Job]:
    """ci.yml's jobs, each with its own copy of the anchored parts, so a test may edit one."""
    text = (TEMPLATE / ".github" / "workflows" / "ci.yml").read_text()
    return json.loads(json.dumps(yaml.safe_load(text)["jobs"]))


def bash(script: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Run ``script`` as GitHub runs a `run:` step."""
    argv = ["bash", "-e", "-c", script]
    env |= {"PATH": os.environ["PATH"]}
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)


def output_of(step: Job, tmp_path: Path, python3: str, **env: str) -> str:
    """What the step writes to GITHUB_OUTPUT when python3 is this script."""
    (tmp_path / "python3").write_text(f"#!/bin/sh\n{python3}\n")
    (tmp_path / "python3").chmod(0o755)
    env |= {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    env |= {"GITHUB_OUTPUT": str(tmp_path / "output")}
    subprocess.run(["bash", "-e", "-c", step["run"]], env=env, check=True)
    return (tmp_path / "output").read_text()


def e2e_jobs(jobs: dict[str, Job]) -> dict[str, Job]:
    """The jobs that run end-to-end tests: every one with `make e2e` in a step."""
    return {name: job for name, job in jobs.items() if "make e2e" in json.dumps(job.get("steps"))}


def part_jobs(jobs: dict[str, Job]) -> dict[str, Job]:
    """The jobs that run a part of the gate's tests, beside the gate itself."""
    return {name: job for name, job in jobs.items() if "PART" in job.get("env", {})}


def assert_only_an_earlier_run_skips(name: str, job: Job) -> None:
    assert job.get("needs") == "already", f"{name} has needs: {job.get('needs')}"
    assert job.get("if") == UNLESS_TESTED, f"{name} has if: {job.get('if')}"


def assert_e2e_tests_run_once(jobs: dict[str, Job]) -> None:
    """Each test of `make e2e` runs in exactly one job, and nothing can skip or excuse that job."""
    found = e2e_jobs(jobs)
    listed: list[str] = []
    for name, job in found.items():
        assert_only_an_earlier_run_skips(name, job)
        # Only these keys: no other `needs`, no `continue-on-error`, and no `strategy`, whose matrix
        # has one result for all its jobs.
        keys = {"name", "needs", "if", "runs-on", "timeout-minutes", "permissions", "env", "steps"}
        extra = set(job) - keys
        assert not extra, f"{name} has {sorted(extra)}"
        *steps, warning = job["steps"]
        (container,) = [step for step in steps if "run" in step.get("with", {})]
        for step in steps:
            allowed = {"uses", "with", "run", "id"} | ({"if"} if step is container else set())
            assert set(step) <= allowed, f"{name} has a step with {sorted(step)}"
        # The tests are left out only when the selection says that none of them is needed.
        assert container.get("if") == SOME_CHOSEN, f"{name} has a step with {sorted(container)}"
        (choose,) = [step for step in steps if step.get("id") == "choose"]
        assert steps.index(choose) < steps.index(container)
        # The last step, which only warns of a slow job, always runs.
        assert set(warning) == {"if", "run"}, f"{name} ends with {sorted(warning)}"
        assert warning["if"] == "always()", f"{name} ends with if: {warning['if']}"
        runs = container["with"]["run"]
        assert runs == 'make e2e ARGS="${{ steps.choose.outputs.tests }}"', f"{name} runs {runs}"
        assert set(job["env"]) == {"TESTS"}, name
        listed += job["env"]["TESTS"].split()
    assert sorted(listed) == sorted(e2e_stacks()), "each test in exactly one job"
    same = [{k: v for k, v in job.items() if k not in {"name", "env"}} for job in found.values()]
    assert all(job == same[0] for job in same), "the jobs differ in more than name and tests"


def assert_e2e_check_reads_every_job(jobs: dict[str, Job]) -> None:
    """GitHub counts a skipped required check as passed, so the job with its name always runs, and
    fails on any other result than success of any one job: failed, cancelled, never started."""
    (check,) = [job for job in jobs.values() if job.get("name") == E2E_CHECK]
    names = {"gate", *part_jobs(jobs), *e2e_jobs(jobs)}
    assert set(check["needs"]) == {"already", *names}, (
        "the required check needs every end-to-end job"
    )
    assert check["if"] == "always()"
    assert "continue-on-error" not in check
    step, _, verify = check["steps"]
    assert all(not {"if", "continue-on-error"} & set(s) for s in check["steps"])
    assert set(step) == {"env", "run"}
    assert verify["run"] == "python3 -m tools.ci_ran verify"  # on the runner: no container
    relied = "${{ needs.already.outputs.run }}"
    assert step["env"].pop("RELIED_ON") == verify["env"]["RELIED_ON"] == relied
    reads = {}
    for variable, value in step["env"].items():
        found = RESULT.fullmatch(value)
        assert found, f"{variable} is {value}"
        reads[variable] = found[1]

    def passes(results: dict[str, str], earlier: str = "") -> bool:
        env = {"RELIED_ON": earlier} | {
            variable: results.get(job, "") for variable, job in reads.items()
        }
        return bash(step["run"], **env).returncode == 0

    green = dict.fromkeys(names, "success")
    assert passes(green)
    for name in names:
        for result in ("failure", "cancelled", "skipped", ""):
            assert not passes(green | {name: result}), f"passes with {name} {result or 'unknown'}"
    skipped = dict.fromkeys(names, "skipped")
    assert passes(skipped, "5")
    assert not passes(skipped)
    assert not passes(skipped | {"gate": "failure"}, "5")


def test_the_gate_and_the_other_parts_run_every_test_once(ci_jobs: dict[str, Job]) -> None:
    """tools/ci_ran.py checks that each part ran; here, that nothing can skip or excuse one."""
    found = part_jobs(ci_jobs)
    assert [job["env"] for job in found.values()] == [
        {"PART": str(part)} for part in range(2, PARTS + 1)
    ]
    keys = {"name", "needs", "if", "runs-on", "timeout-minutes", "permissions", "env", "steps"}
    for name, job in found.items():
        assert_only_an_earlier_run_skips(name, job)
        assert set(job) == keys, name
        assert job["name"].startswith("tests "), "as tools/ci_ran.py knows them"
        assert all(set(step) == {"uses", "with"} for step in job["steps"]), name
        full = " || ".join(f"github.event_name == '{event}'" for event in FULL_RUNS)
        target = f"${{{{ ({full}) && 'test-full' || 'test-selected' }}}}"
        assert job["steps"][-1]["with"]["run"] == f"make {target} PART=${{{{ env.PART }}}}"


def test_every_e2e_test_is_in_exactly_one_ci_job(ci_jobs: dict[str, Job]) -> None:
    assert_e2e_tests_run_once(ci_jobs)


def test_the_required_e2e_check_passes_only_when_every_job_did(ci_jobs: dict[str, Job]) -> None:
    ruleset = json.loads((TEMPLATE / ".github" / "rulesets" / "main.json").read_text())
    (rule,) = [r for r in ruleset["rules"] if r["type"] == "required_status_checks"]
    assert E2E_CHECK in {c["context"] for c in rule["parameters"]["required_status_checks"]}
    assert_e2e_check_reads_every_job(ci_jobs)


def test_only_a_merge_may_rely_on_an_earlier_run(ci_jobs: dict[str, Job]) -> None:
    """Never a PR, whose checks have to report, nor a full run."""
    assert_only_an_earlier_run_skips("gate", ci_jobs["gate"])
    assert ci_jobs["already"]["if"] == "github.event_name == 'push'"


@pytest.mark.parametrize(
    ("script", "run"), [("echo 5", "5"), ("echo 5; exit 1", ""), ("exit 0", "")]
)
def test_without_an_answer_no_earlier_run_is_relied_on(
    ci_jobs: dict[str, Job], tmp_path: Path, script: str, run: str
) -> None:
    step = ci_jobs["already"]["steps"][-1]
    assert output_of(step, tmp_path, script) == f"run={run}\n"


def test_the_e2e_guard_sees_a_test_in_no_job_or_two(ci_jobs: dict[str, Job]) -> None:
    app, web = ci_jobs["e2e-app"], ci_jobs["e2e-web"]
    test, others = app["env"]["TESTS"].split()[0], web["env"]["TESTS"]
    web["env"]["TESTS"] = f"{others} {test}"
    with pytest.raises(AssertionError, match="exactly one job"):
        assert_e2e_tests_run_once(ci_jobs)
    web["env"]["TESTS"] = others.split()[0]
    with pytest.raises(AssertionError, match="exactly one job"):
        assert_e2e_tests_run_once(ci_jobs)


@pytest.mark.parametrize(
    "extra",
    [
        {"if": "github.event_name == 'push'"},
        {"continue-on-error": True},
        {"strategy": {"matrix": {"os": ["ubuntu-latest"]}}},
    ],
    ids=lambda extra: next(iter(extra)),
)
def test_the_e2e_guard_sees_a_job_that_may_not_count(ci_jobs: dict[str, Job], extra: Job) -> None:
    ci_jobs["e2e-web"] |= extra
    with pytest.raises(AssertionError, match="e2e-web has"):
        assert_e2e_tests_run_once(ci_jobs)


@pytest.mark.parametrize(
    "extra", [{"if": "failure()"}, {"if": "always()"}, {"continue-on-error": True}], ids=str
)
def test_the_e2e_guard_sees_a_step_that_may_not_count(ci_jobs: dict[str, Job], extra: Job) -> None:
    ci_jobs["e2e-web"]["steps"][3] |= extra
    with pytest.raises(AssertionError, match="e2e-web has a step with"):
        assert_e2e_tests_run_once(ci_jobs)


@pytest.mark.parametrize("extra", [{"if": "success()"}, {"continue-on-error": True}], ids=str)
def test_the_e2e_guard_allows_the_slow_warning_only_always(
    ci_jobs: dict[str, Job], extra: Job
) -> None:
    ci_jobs["e2e-web"]["steps"][-1] |= extra
    with pytest.raises(AssertionError, match="e2e-web ends with"):
        assert_e2e_tests_run_once(ci_jobs)


def test_the_e2e_guard_sees_a_job_the_required_check_misses(ci_jobs: dict[str, Job]) -> None:
    check = ci_jobs["e2e"]
    check["needs"].remove("e2e-web")
    with pytest.raises(AssertionError, match="needs every end-to-end job"):
        assert_e2e_check_reads_every_job(ci_jobs)
    check["needs"].append("e2e-web")  # needed again, but its result no longer decides
    step = check["steps"][0]
    script, step["run"] = step["run"], step["run"].replace('[ "$WEB" = "$want" ] && ', "")
    assert step["run"] != script
    with pytest.raises(AssertionError, match="passes with e2e-web failure"):
        assert_e2e_check_reads_every_job(ci_jobs)


@pytest.mark.parametrize(
    ("script", "tests"),
    [
        ("echo a", "a"),
        ("echo none", "none"),
        ("echo a; exit 1", "a b"),
        ("exit 0", "a b"),
        ("exit 127", "a b"),
    ],
)
def test_without_an_answer_an_e2e_job_runs_all_its_tests(
    ci_jobs: dict[str, Job], tmp_path: Path, script: str, tests: str
) -> None:
    (step,) = [s for s in ci_jobs["e2e-web"]["steps"] if s.get("id") == "choose"]
    assert output_of(step, tmp_path, script, TESTS="a b") == f"tests={tests}\n"


def test_a_full_run_is_one_the_schedule_or_a_person_starts() -> None:
    """ci.yml's events and conditions, and the script's list of them."""
    workflow = yaml.safe_load((TEMPLATE / ".github" / "workflows" / "ci.yml").read_text())
    events = workflow[True]  # YAML 1.1: `on` is True
    assert set(events) == {"pull_request", "push", *FULL_RUNS}
    assert events["workflow_dispatch"] is None, "an input could narrow a full run"
    full = " || ".join(f"github.event_name == '{event}'" for event in FULL_RUNS)
    target = workflow["jobs"]["gate"]["with"]["target"]
    assert target == f"${{{{ ({full}) && 'check-full' || 'check' }}}}"
    assert f"({full}) && github.run_id" in workflow["concurrency"]["group"]


def test_a_slow_e2e_job_warns(ci_jobs: dict[str, Job]) -> None:
    """Ten minutes or more shows as a warning on the run; the job still passes."""
    script = ci_jobs["e2e-app"]["steps"][-1]["run"]
    now = int(time.time())
    slow, quick = bash(script, STARTED=str(now - 600)), bash(script, STARTED=str(now - 300))
    assert slow.returncode == quick.returncode == 0
    assert "::warning " in slow.stdout
    assert "::warning " not in quick.stdout
    unknown = bash(script)  # cancelled before the first step
    assert unknown.returncode == 0
    assert "::warning " not in unknown.stdout


def test_the_hello_example_is_the_module_template_rendered() -> None:
    """hello is `make module NAME=hello` (D64): one source, exercised by every render and gate."""
    want = hello_sources()
    have = {
        path.relative_to(TEMPLATE): path.read_text()
        for target in HELLO_DIRS.values()
        for path in (TEMPLATE / target).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    assert have.keys() == want.keys(), "run `make dogfood`"
    stale = [str(path) for path in want if have[path] != want[path]]
    assert not stale, f"run `make dogfood`: {stale}"


def test_the_web_hello_example_is_the_web_module_template_rendered() -> None:
    """web's hello is web/scaffold/feature rendered as `make module NAME=hello` renders it."""
    want = web_hello_sources()
    have = {
        p.relative_to(TEMPLATE): p.read_text()
        for p in (TEMPLATE / WEB_HELLO_DIR).rglob("*")
        if p.is_file()
    }
    assert have == want, "run `make dogfood`"


def test_the_layer_docs_index_is_fresh() -> None:
    """docs/template/README.md lists every layer from its PURPOSE.md (D150): `make dogfood`."""
    assert docs_index.GENERATED_DOC.read_text() == docs_index.generated_doc(), "run `make dogfood`"


@pytest.mark.parametrize(
    ("interfaces", "db"),
    [
        (["rest", "mcp"], False),
        (["rest"], False),
        (["mcp"], False),
        (["mcp", "cli"], False),
        (["rest", "mcp"], True),
        (["mcp"], True),
        (["rest", "mcp", "worker"], True),
        (["mcp", "worker"], True),
        (["rest", "mcp", "cli"], True),
        (["rest", "mcp", "cli", "worker"], True),
    ],
    ids=lambda value: "-".join(value) if isinstance(value, list) else f"db={value}",
)
def test_hello_follows_interfaces_as_make_module_would(
    tmp_path: Path, interfaces: list[str], db: bool
) -> None:
    """The repo template's hello equals the module template rendered for the same answers: the
    app's interfaces, and `db` / `worker` as `make module DB=1 WORKER=1` passes them."""
    stacks = ["python", "db"] if db else ["python"]
    app = render(tmp_path / "app", interfaces=interfaces, stacks=stacks)
    worker = "worker" in interfaces
    data: dict[str, object] = {**HELLO, "package_name": "demo_proj", "db": db, "worker": worker}
    module = render_scaffold(tmp_path / "module", data, interfaces, keep_interfaces=False)

    def tree(root: Path) -> dict[str, str]:
        return {
            str(p.relative_to(root)): p.read_text()
            for target in ("src/demo_proj/modules/hello", "tests/modules/hello")
            for p in (root / target).rglob("*")
            if p.is_file()
        }

    assert tree(app / "python") == tree(module)
