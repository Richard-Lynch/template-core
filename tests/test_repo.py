"""This repo dogfoods what it generates: shared files never drift from the rendered ones (D38)."""

import re
import tomllib
from pathlib import Path

import pytest

from tests.conftest import TEMPLATE, render
from tools.dogfood import HELLO_DIRS, SHARED, hello_sources

IDENTICAL = SHARED


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return render(
        tmp_path_factory.mktemp("lib") / "p", project_name="template-python-app", kind="library"
    )


@pytest.mark.parametrize("path", IDENTICAL)
def test_shared_file_is_the_rendered_one(library: Path, path: str) -> None:
    """Same image, entrypoint, hooks and tools as every generated repo: `make dogfood`."""
    assert (TEMPLATE / path).read_text() == (library / path).read_text(), path


def test_hadolint_config_matches_except_its_header(library: Path) -> None:
    def body(path: Path) -> list[str]:
        return path.read_text().splitlines()[1:]

    assert body(TEMPLATE / ".hadolint.yaml") == body(library / ".hadolint.yaml")


def test_image_tool_pins_match_the_lock() -> None:
    """The dev image's prek/copier ARGs and this repo's uv.lock name the same versions."""
    dockerfile = (TEMPLATE / "Dockerfile").read_text()
    lock = tomllib.loads((TEMPLATE / "uv.lock").read_text())
    locked = {p["name"]: p["version"] for p in lock["package"]}
    for arg, package in (("PREK_VERSION", "prek"), ("COPIER_VERSION", "copier")):
        (pinned,) = re.findall(rf"^ARG {arg}=(\S+)$", dockerfile, flags=re.MULTILINE)
        assert pinned == locked[package], (
            f"{arg}={pinned} but uv.lock has {package} {locked[package]}"
        )


def test_makefile_has_the_targets_ci_runs() -> None:
    """The reusable workflow's default jobs (`make check`, `make audit`) and `make e2e` exist."""
    targets = set(re.findall(r"^([\w-]+):", (TEMPLATE / "Makefile").read_text(), re.MULTILINE))
    assert {"check", "audit", "e2e"} <= targets


def test_the_seeded_hello_module_is_the_module_template_rendered() -> None:
    """hello is `make module NAME=hello` (D64): one source, exercised by every render and gate."""
    want = hello_sources()
    have = {
        path.relative_to(TEMPLATE): path.read_text()
        for target in HELLO_DIRS.values()
        for path in (TEMPLATE / target).rglob("*")
        if path.is_file()
    }
    assert have.keys() == want.keys(), "run `make dogfood`"
    stale = [str(path) for path in want if have[path] != want[path]]
    assert not stale, f"run `make dogfood`: {stale}"
