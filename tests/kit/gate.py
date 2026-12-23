"""Gate assertions: run a rendered project's own make targets as its devcontainer does."""

import fcntl
import hashlib
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from tests.kit.render import git

# Names the directory this test run's processes share (tests/conftest.py makes and removes it).
SHARED_DIR = "TEMPLATE_TESTS_SHARED_DIR"
# A green gate is a quiet one: any tool's warning line fails (D37).
WARNING = re.compile(r"^.*\b(warn|warning|deprecat\w*)\b.*$", re.IGNORECASE | re.MULTILINE)


def devcontainer_env(out: Path) -> dict[str, str]:
    """Run as inside the devcontainer, with this repo's tool venv (D43): nothing is installed.

    `uv lock --check` is skipped: there is no lock offline (the e2e checks it). The package is
    importable from its source, as the project's own venv installs it (import-linter needs it).
    """
    # Not the outer `make test ARGS=...`'s variables: they would reach the project's own make.
    outer = {"MAKEFLAGS", "MFLAGS", "MAKELEVEL", "ARGS"}
    env = {k: v for k, v in os.environ.items() if k not in outer} | {
        "IN_DEVCONTAINER": "1",
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "PREK_HOME": str(out.parent / f".prek-{out.name}"),
    }
    if (out / "python").is_dir():
        env["SKIP"] = "uv-lock"
        env["PYTHONPATH"] = str(out / "python" / "src")
    return env


def make(out: Path, *argv: str, check: bool = True, env: dict[str, str] | None = None) -> str:
    """`make <argv>` in ``out``; its combined output. Fails the test on a non-zero exit."""
    result = subprocess.run(
        ["make", *argv],
        cwd=out,
        env=env or devcontainer_env(out),
        capture_output=True,
        text=True,
        check=False,
    )
    output = result.stdout + result.stderr
    if check:
        assert result.returncode == 0, f"make {' '.join(argv)} failed:\n{output}"
    return output


def targets(out: Path) -> set[str]:
    """The targets `make help` lists."""
    lines = make(out, "help").splitlines()[2:]
    return {line.split()[0] for line in lines if line.strip()}


def assert_targets(out: Path, want: Iterable[str]) -> None:
    have, wanted = targets(out), set(want)
    assert have == wanted, f"missing {sorted(wanted - have)}, unexpected {sorted(have - wanted)}"


# The kit's own SKIP (devcontainer_env): prek says so in every run without python's hooks (web/'s).
OWN_SKIP = "warning: selector `SKIP=uv-lock` did not match any hooks"


def assert_warning_free(output: str) -> None:
    found = [m.group(0) for m in WARNING.finditer(output) if m.group(0).strip() != OWN_SKIP]
    assert not found, "warnings:\n" + "\n".join(found)


def web_setup(out: Path) -> None:
    """`make web-setup`, with web/'s versions resolved and downloaded once per test run.

    The first project with a given package.json installs as a new repo does and shares the lockfile
    it made. The others start from that lockfile, so pnpm links them from its store, offline.
    """
    web = out / "web"
    lock = web / "pnpm-lock.yaml"
    if lock.is_file():
        make(out, "web-setup")
        return
    sources = [(web / name).read_bytes() for name in ("package.json", "pnpm-workspace.yaml")]
    digest = hashlib.sha256(b"\0".join(sources)).hexdigest()[:16]
    shared = Path(os.environ[SHARED_DIR]) / f"pnpm-lock-{digest}.yaml"
    with shared.with_suffix(".mutex").open("w") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)  # the others wait for the first, not download beside it
        if not shared.is_file():
            make(out, "web-setup")
            shutil.copyfile(lock, shared)
            return
    shutil.copyfile(shared, lock)
    make(out, "web-setup", env=devcontainer_env(out) | {"pnpm_config_offline": "true"})
    assert lock.read_bytes() == shared.read_bytes(), "pnpm changed the shared lockfile"


def assert_lint_clean(out: Path) -> str:
    """The project's own `make lint` passes with no warning; its output."""
    if not (out / ".git").exists():
        git(out, "init", "--quiet")
    git(out, "add", "-A")
    if (out / "web").is_dir():
        web_setup(out)  # the web hooks run the tools from web/node_modules
    output = make(out, "lint")
    assert_warning_free(output)
    return output


def assert_format_clean(out: Path) -> None:
    """Ruff would reformat nothing in the python stack."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        cwd=out / "python",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def assert_no_diff(out: Path) -> None:
    """Tracked files are as committed (a formatter or a lock rewrite would hide a failure)."""
    diff = git(out, "status", "--porcelain", "--untracked-files=no")
    assert diff == "", f"tracked files changed:\n{diff}"


def assert_git_clean(out: Path) -> None:
    """Nothing changed and nothing new (ignored files aside)."""
    status = git(out, "status", "--porcelain")
    assert status == "", f"the tree is not clean:\n{status}"
