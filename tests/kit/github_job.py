"""Whether this runs in a GitHub job's devcontainer: the one definition (D153).

`make check` asks it which tests to run (it prints `yes` or nothing), and tests/conftest.py whether
to enforce that all of them ran. devcontainers/ci mounts GitHub's command files into the container
and names them in its environment; nothing else does. `CI` is not evidence: people set it too.
"""

import os
from collections.abc import Mapping
from pathlib import Path

MOUNT = Path("/mnt/github")


def in_github_job(environ: Mapping[str, str] = os.environ, mount: Path = MOUNT) -> bool:
    return bool(environ.get("GITHUB_STEP_SUMMARY")) or mount.is_dir()


if __name__ == "__main__" and in_github_job():
    print("yes")  # ruff: ignore[print] the Makefile reads it
