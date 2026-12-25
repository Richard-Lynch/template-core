"""This repo dogfoods what it generates: shared files never drift from the rendered ones (D38)."""

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from tests.kit.render import TEMPLATE, render
from tools.dogfood import (
    HELLO,
    HELLO_DIRS,
    SHARED,
    WEB_HELLO_DIR,
    hello_sources,
    render_scaffold,
    web_hello_sources,
)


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


def test_makefile_has_the_targets_ci_runs() -> None:
    """The reusable workflow's default jobs (`make check`, `make audit`) and `make e2e` exist."""
    targets = set(re.findall(r"^([\w-]+):", (TEMPLATE / "Makefile").read_text(), re.MULTILINE))
    assert {"check", "audit", "e2e"} <= targets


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
