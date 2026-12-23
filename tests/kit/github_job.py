"""Whether this runs in a GitHub job's devcontainer: the one definition (D153).

`make check` asks it which tests to run (it prints `yes` or nothing), and tests/conftest.py whether
to enforce that all of them ran. devcontainers/ci bind-mounts the job's command files one by one, so
the evidence is that this file is a mount. A variable or a leftover path is none: `CI` and
`GITHUB_STEP_SUMMARY` are easily set outside a job.
"""

from pathlib import Path

COMMAND_FILE = Path("/mnt/github/step-summary")


def in_github_job(command_file: Path = COMMAND_FILE) -> bool:
    return command_file.is_mount()


if __name__ == "__main__" and in_github_job():
    print("yes")  # ruff: ignore[print] the Makefile reads it
