"""This repo dogfoods what it generates: shared files must not drift from the rendered ones."""

import re
import tomllib
from pathlib import Path

from tests.conftest import TEMPLATE, render


def test_dockerfile_is_the_rendered_library_dockerfile(tmp_path: Path) -> None:
    """One dev image for the template repo and every generated repo (D26)."""
    out = render(tmp_path / "p", project_name="template-python-app", kind="library")
    assert (TEMPLATE / "Dockerfile").read_text() == (out / "Dockerfile").read_text()


def test_python_version_matches_the_library_dev_python(tmp_path: Path) -> None:
    out = render(tmp_path / "p", kind="library")
    assert (TEMPLATE / ".python-version").read_text() == (out / ".python-version").read_text()


def test_makefile_shim_matches_except_header(tmp_path: Path) -> None:
    out = render(tmp_path / "p")

    def body(path: Path) -> list[str]:
        return [line for line in path.read_text().splitlines() if not line.startswith("#")]

    assert body(TEMPLATE / "Makefile") == body(out / "Makefile")


def test_claude_settings_match_the_rendered_library(tmp_path: Path) -> None:
    out = render(tmp_path / "p", kind="library")
    assert (TEMPLATE / ".claude" / "settings.json").read_text() == (
        out / ".claude" / "settings.json"
    ).read_text()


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
