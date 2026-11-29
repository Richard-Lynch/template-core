"""Render helpers shared by the fast and e2e template tests."""

import subprocess
from pathlib import Path

import yaml
from copier import run_copy

TEMPLATE = Path(__file__).resolve().parents[1]


def render(
    dst: Path,
    data: dict[str, object] | None = None,
    /,
    *,
    vcs_ref: str | None = "HEAD",
    **answers: object,
) -> Path:
    """Render the template into ``dst`` with defaults plus ``data`` and ``answers``."""
    data = {"project_name": "demo-proj", **(data or {}), **answers}
    run_copy(str(TEMPLATE), dst, data=data, vcs_ref=vcs_ref, defaults=True, quiet=True)
    return dst


def git(cwd: Path, *args: str) -> str:
    """Run git in ``cwd`` with a throwaway identity."""
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def load_yaml(path: Path) -> object:
    return yaml.safe_load(path.read_text())
