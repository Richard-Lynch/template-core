"""A project's own check in a required CI job (`SMOKE_CHECKS`), beside the template's `make smoke`.

https://github.com/Richard-Lynch/template-core/issues/278. The real `make` in rendered repos, with
stand-ins for the tools that its recipes start; tests/test_e2e.py runs the real `make smoke`.
"""

import re
import subprocess
from pathlib import Path

import pytest

from tests.kit.files import load
from tests.kit.gate import devcontainer_env
from tests.kit.render import TEMPLATE, render

SHAPES: dict[str, dict[str, object]] = {
    "app": {"stacks": ["python"]},
    "app-and-web": {"stacks": ["python", "web"]},
    "library": {"stacks": ["python"], "kind": "library"},
    "web": {"stacks": ["web"]},
    "core": {"stacks": []},
}
DOC = (TEMPLATE / "template" / "docs" / "template" / "core.md").read_text()
(DOCUMENTED,) = re.findall(r"^```make\n(SMOKE_CHECKS .*?)^```$", DOC, re.MULTILINE | re.DOTALL)
OWN = "python3 tools/e2e.py"  # what the documented target runs
SMOKE = "dk python smoke"
TOOL = """#!/bin/sh
echo "ran: ${0##*/} $*"
[ "${0##*/} $*" != "$BROKEN" ]
"""
STARTED = re.compile(r"^ran: (.+)$", re.MULTILINE)


def ci_target(out: Path) -> str:
    """The make target that CI runs a project's own checks in: the smoke job's if there is one."""
    workflows = out / ".github" / "workflows"
    python = workflows / "python.yml"
    if python.is_file():
        caller = load(python)
        assert isinstance(caller, dict)
        if caller["jobs"]["python"]["with"].get("smoke"):
            return "smoke"
    core = load(workflows / "core.yml")
    assert isinstance(core, dict)
    return str(core["jobs"]["core"]["with"]["target"])


def run(out: Path, target: str, broken: str = "") -> tuple[int, list[str], str]:
    """`make <target>` in the devcontainer: its status, the tools it started, its output."""
    tools = out.parent / f"{out.name}-tools"
    tools.mkdir(exist_ok=True)
    for name in ("dk", "gitleaks", "python3"):
        (tools / name).write_text(TOOL)
        (tools / name).chmod(0o755)
    env = devcontainer_env(out)
    env |= {"PATH": f"{tools}:{env['PATH']}", "BROKEN": broken}
    done = subprocess.run(
        ["make", target], cwd=out, env=env, capture_output=True, text=True, check=False
    )
    output = done.stdout + done.stderr
    return done.returncode, STARTED.findall(output), output


@pytest.mark.parametrize("shape", SHAPES)
def test_the_documented_check_runs_in_a_required_ci_job(tmp_path: Path, shape: str) -> None:
    out = render(tmp_path / "demo-proj", SHAPES[shape])
    target = ci_target(out)
    status, before, output = run(out, target)
    assert status == 0, output
    assert before
    assert OWN not in before
    assert (SMOKE in before) is (target == "smoke") is shape.startswith("app")

    (out / "project.mk").write_text(DOCUMENTED)
    (out / "e2e").mkdir()  # a directory named like the target doesn't hide it
    status, after, output = run(out, target)
    assert status == 0, output
    assert "warning" not in output
    assert [tool for tool in after if tool != OWN] == before  # the template's own, as before
    assert after.count(OWN) == 1
    assert target != "smoke" or after == [SMOKE, OWN]

    assert run(out, target, broken=OWN)[0] != 0
    assert run(out, target, broken=before[0])[0] != 0


GUARDED = "ifeq ($(IN_DEVCONTAINER),1)\n{}\nendif\n"
E2E = f".PHONY: e2e\ne2e:\n\t{OWN}"


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return render(tmp_path_factory.mktemp("smoke") / "demo-proj", SHAPES["app"])


@pytest.mark.parametrize(
    "project_mk",
    [
        GUARDED.format(f"smoke: e2e\n{E2E}"),
        GUARDED.format(f"smoke:\n\t{OWN}"),
        f"SMOKE_CHECKS := e2e\n{GUARDED.format(E2E)}",
        f"SMOKE_CHECKS = e2e\n{GUARDED.format(E2E)}",
    ],
    ids=["prerequisite", "recipe", "set-not-added", "recursive"],
)
def test_the_templates_own_smoke_is_not_replaced(app: Path, project_mk: str) -> None:
    """Whatever a project writes, and `smoke: e2e`, as projects did before, still works."""
    (app / "project.mk").write_text(project_mk)
    status, ran, output = run(app, "smoke")
    assert (status, ran) == (0, [SMOKE, OWN]), output
    assert "warning" not in output
    assert run(app, "smoke", broken=SMOKE)[0] != 0


def test_a_check_that_is_no_target_fails(app: Path) -> None:
    (app / "project.mk").write_text(f"SMOKE_CHECKS += e2ee\n{GUARDED.format(E2E)}")
    status, _, output = run(app, "smoke")
    assert status != 0
    assert "No rule to make target 'e2ee', needed by 'smoke'" in output


@pytest.mark.parametrize("name", ["src", "tools/dev.py"])
@pytest.mark.parametrize("shape", ["app", "core"])
def test_a_path_that_is_no_target_fails(tmp_path: Path, shape: str, name: str) -> None:
    """make takes a file or directory without a rule as done, so nothing would run."""
    out = render(tmp_path / "demo-proj", SHAPES[shape])
    (out / "src").mkdir()
    (out / "project.mk").write_text(f"SMOKE_CHECKS += {name}\n")
    status, _, output = run(out, ci_target(out))
    assert status != 0, output
    assert f"SMOKE_CHECKS names {name}, a path here but no target" in output
