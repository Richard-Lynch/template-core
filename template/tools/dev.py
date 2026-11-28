"""Run things in this checkout's devcontainer: the one bridge from the host.

managed by template-python-app.

    python3 tools/dev.py run <command...>  run a command in the devcontainer (started if needed)
    python3 tools/dev.py up                build/start this checkout's devcontainer
    python3 tools/dev.py down              remove this checkout's devcontainer (keeps volumes)
    python3 tools/dev.py urls              host URLs of the dev servers' published ports

On the host, `make <target>` is `dev.py run make <target>` (make/bridge.mk), so a person, Claude
Code or a git hook runs exactly what CI runs. Inside the devcontainer (IN_DEVCONTAINER=1) `run`
runs the command directly.
Each checkout, git worktrees included, gets its own container: it is found by the devcontainer
CLI's `devcontainer.local_folder` label. A worktree's git metadata lives in the main checkout, so
that directory is mounted at its host path too. Stdlib only; needs docker and the devcontainer CLI
(or npx) on the host.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEVCONTAINER_CLI_VERSION = "0.91.0"
# Container ports the dev servers listen on; Docker assigns the host side (no fixed host ports).
DEV_PORTS = {"8000": "app (REST /api, /docs, MCP /mcp)", "8001": "docs"}


class DevError(Exception):
    """A host-side step failed."""


def in_devcontainer() -> bool:
    return os.environ.get("IN_DEVCONTAINER") == "1"


def cli() -> list[str]:
    """The devcontainer CLI: on PATH, else the pinned version through npx."""
    if shutil.which("devcontainer"):
        return ["devcontainer"]
    if shutil.which("npx"):
        return ["npx", "--yes", f"@devcontainers/cli@{DEVCONTAINER_CLI_VERSION}"]
    msg = "needs the devcontainer CLI or npx (node) on the host"
    raise DevError(msg)


def capture(*argv: str) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=ROOT)
    if result.returncode != 0:
        msg = f"{' '.join(argv)} failed ({result.returncode}): {result.stderr.strip()}"
        raise DevError(msg)
    return result.stdout.strip()


def container_id() -> str | None:
    """This checkout's running devcontainer, if any."""
    label = f"label=devcontainer.local_folder={ROOT}"
    ids = capture("docker", "ps", "--quiet", "--filter", label)
    return ids.splitlines()[0] if ids else None


def git_mounts() -> list[str]:
    """Mount the main checkout's .git at its host path for a worktree (it lives outside ROOT)."""
    common = Path(capture("git", "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if common.is_relative_to(ROOT):
        return []
    return ["--mount", f"type=bind,source={common},target={common}"]


def up() -> None:
    """Start the devcontainer if it is not running. Progress goes to stderr: stdout stays clean."""
    if container_id():
        return
    argv = [*cli(), "up", "--workspace-folder", str(ROOT), *git_mounts()]
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=sys.stderr, check=False)
    if result.returncode != 0:
        msg = f"devcontainer up failed ({result.returncode})"
        raise DevError(msg)


def run(command: list[str]) -> int:
    """Run ``command`` in the devcontainer and return its exit code."""
    if not command:
        msg = "nothing to run"
        raise DevError(msg)
    if in_devcontainer():
        return subprocess.run(command, check=False).returncode
    up()
    argv = [*cli(), "exec", "--workspace-folder", str(ROOT), *command]
    return subprocess.run(argv, check=False).returncode


def down() -> None:
    if (cid := container_id()) is not None:
        capture("docker", "rm", "--force", cid)


def urls() -> None:
    """Print where each published dev port is reachable on the host."""
    cid = os.environ.get("HOSTNAME") if in_devcontainer() else container_id()
    if not cid:
        msg = "the devcontainer is not running: `make up`"
        raise DevError(msg)
    published = json.loads(capture("docker", "inspect", cid))[0]["NetworkSettings"]["Ports"] or {}
    for port, what in DEV_PORTS.items():
        for binding in published.get(f"{port}/tcp") or []:
            print(f"{what}: http://{binding['HostIp'] or '127.0.0.1'}:{binding['HostPort']}")


def main(argv: list[str]) -> int:
    match argv:
        case ["run", *command]:
            return run(command)
        case ["up"]:
            up()
        case ["down"]:
            down()
        case ["urls"]:
            urls()
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except DevError as error:
        sys.exit(f"dev.py: {error}")
