"""What `make check` renders, locally and in CI (D153): one combination here, every tier there.

CI's gate job runs the same `make check` as a person does (its name is a required check), so the
`CI=true` workflows-python sets in the devcontainer is what picks the full run. These tests fail if
any link of that chain breaks: the local run would grow, or CI would lose combinations unnoticed.
"""

import json
import os
import re
import subprocess
import sys
import urllib.request
from typing import Any

import pytest
import yaml

from tests import conftest
from tests.kit.render import TEMPLATE

CI_YML = TEMPLATE / ".github" / "workflows" / "ci.yml"
RULESET = TEMPLATE / ".github" / "rulesets" / "main.json"
ACTION = "Richard-Lynch/workflows-python/.github/actions/devcontainer-run"


def marker(ci: str | None, target: str = "check") -> str:
    """The `-m` expression ``make <target>`` gives pytest, with ``CI`` set to ``ci``."""
    env = {k: v for k, v in os.environ.items() if k not in {"CI", "MAKEFLAGS", "MFLAGS", "ARGS"}}
    env |= {"IN_DEVCONTAINER": "1"} | ({} if ci is None else {"CI": ci})
    printed = subprocess.run(
        ["make", "--dry-run", target],
        cwd=TEMPLATE,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (expression,) = re.findall(r"^uv run pytest -m '([^']+)'", printed, re.MULTILINE)
    return expression


def collected(expression: str) -> list[str]:
    """The tests of test_template.py that ``expression`` selects."""
    argv = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-n", "0", "-m", expression]
    done = subprocess.run(
        [*argv, "tests/test_template.py"], cwd=TEMPLATE, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return [line for line in done.stdout.splitlines() if "::" in line]


def fetch(path: str) -> Any:
    url = f"https://raw.githubusercontent.com/{path}"
    with urllib.request.urlopen(url, timeout=30) as response:
        return yaml.safe_load(response.read())


@pytest.mark.parametrize("ci", [None, "", "false"])
def test_a_local_gate_runs_one_combination(ci: str | None) -> None:
    assert marker(ci) == marker(ci, "test") == "not e2e and not matrix"


def test_the_one_combination_has_every_option_on_and_is_linted() -> None:
    tests = collected(marker(None))
    (everything,) = [combo.id for combo in conftest.COMBOS if "all" in combo.tiers]
    assert conftest.combinations_run(tests) == [everything]
    lint = "tests/test_template.py::test_rendered_project_passes_its_own_lint"
    assert [test for test in tests if test.startswith(lint)] == [f"{lint}[{everything}]"]


def test_cis_gate_runs_every_tier() -> None:
    """`make check` with CI=true is `make test-full`, which selects every combination."""
    assert marker("true") == marker(None, "test-full")
    tests = collected(marker("true"))
    assert conftest.combinations_run(tests) == [combo.id for combo in conftest.COMBOS]
    lint = "tests/test_template.py::test_rendered_project_passes_its_own_lint"
    linted = conftest.combinations_run(test for test in tests if test.startswith(lint))
    assert linted == [combo.id for combo in conftest.COMBOS if combo.full_lint]


def test_cis_gate_sets_what_make_check_looks_for() -> None:
    """Read at the tag ci.yml pins, so a bump that drops `CI=true` or the job fails its PR."""
    gate = yaml.safe_load(CI_YML.read_text())["jobs"]["gate"]
    path, ref = gate["uses"].split("@")
    owner, repo, file = path.split("/", 2)
    called = fetch(f"{owner}/{repo}/{ref}/{file}")
    inputs = called[True]["workflow_call"]["inputs"]  # YAML 1.1: `on` is True
    target = gate["with"].get("target", inputs["target"]["default"])
    name = called["jobs"]["gate"]["name"].replace("${{ inputs.target }}", target)
    rules = json.loads(RULESET.read_text())["rules"]
    (checks,) = [rule for rule in rules if rule["type"] == "required_status_checks"]
    required = {c["context"] for c in checks["parameters"]["required_status_checks"]}
    assert f"gate / {name}" == "gate / make check (devcontainer)"
    assert f"gate / {name}" in required

    (step,) = [s for s in called["jobs"]["gate"]["steps"] if s["uses"].startswith(ACTION)]
    assert step["with"]["run"] == 'make "$TARGET"'
    pinned = step["uses"].split("@")[1]
    action = fetch(f"{owner}/{repo}/{pinned}/.github/actions/devcontainer-run/action.yml")
    (container,) = [s for s in action["runs"]["steps"] if "runCmd" in s.get("with", {})]
    assert "CI=true" in container["with"]["env"].split(), "CI would run one combination"
    assert "CI=" not in step["with"]["env"]


def test_the_summary_names_what_ran() -> None:
    """From the test ids, brackets and all; other parametrized tests are not combinations."""
    ids = [combo.id for combo in conftest.COMBOS]
    nodes = [f"tests/test_template.py::test_x[{i}]" for i in reversed(ids)]
    assert conftest.combinations_run(nodes) == ids
    assert conftest.combinations_run([nodes[0], "tests/test_x.py::test_y[python]"]) == [ids[-1]]
    assert conftest.combinations_run(["tests/test_x.py::test_y"]) == []
