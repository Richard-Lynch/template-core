"""Docker: drive a rendered project's devcontainer as CI does; prove `make clean` left nothing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from tests.kit.gate import assert_warning_free, clean_env
from tests.kit.timing import STEPS
from tools.dev import DEVCONTAINER_CLI_VERSION, helper_image

DEVCONTAINER_CLI = ["npx", "--yes", f"@devcontainers/cli@{DEVCONTAINER_CLI_VERSION}"]
CI_ENV = ["--remote-env", "CI=true", "--remote-env", "UV_LOCKED=1"]
CHECKOUT_LABEL = "template-core.checkout"


def project_name(folder: Path) -> str:
    """The compose project tools/dev.py names for ``folder``."""
    base = re.sub(r"[^a-z0-9_-]", "", folder.name.lower()).lstrip("-_") or "repo"
    return f"{base}-{hashlib.sha256(str(folder).encode()).hexdigest()[:8]}"


def docker(*argv: str) -> list[str]:
    return subprocess.run(
        ["docker", *argv], capture_output=True, text=True, check=True
    ).stdout.split()


def networks(folder: Path) -> list[str]:
    """``folder``'s project networks: compose's (labelled) and, by name, its default one, as a
    checkout made it before its lone `dev` moved to Docker's default bridge."""
    project = f"label=com.docker.compose.project={project_name(folder)}"
    labelled = docker("network", "ls", "--format", "{{.Name}}", "--filter", project)
    default = f"{project_name(folder)}_default"
    named = [n for n in docker("network", "ls", "--format", "{{.Name}}") if n == default]
    return sorted({*labelled, *named})


def environment_directory(folder: Path, volume: str = "uv-shared") -> list[str]:
    """A checkout directory in a shared volume; never create a missing volume."""
    if volume not in docker("volume", "ls", "--quiet"):
        return []
    return docker(
        "run",
        "--rm",
        "--mount",
        f"source={volume},target=/uv",
        helper_image(),
        "sh",
        "-c",
        'test ! -d "/uv/envs/$1" || printf "%s\n" "$1"',
        "sh",
        project_name(folder),
    )


def leftovers(folder: Path, volume: str = "uv-shared") -> dict[str, list[str]]:
    """What Docker still holds for ``folder``: containers, volumes, images, networks.

    Networks too: each takes one of the daemon's ~31 address pools
    (https://github.com/Richard-Lynch/template-core/issues/193).
    """
    project = f"label=com.docker.compose.project={project_name(folder)}"
    return {
        "environment directories": environment_directory(folder, volume),
        "networks": networks(folder),
        "containers": docker("ps", "--all", "--quiet", "--filter", project)
        + docker("ps", "--all", "--quiet", "--filter", f"label=devcontainer.local_folder={folder}"),
        "volumes": docker("volume", "ls", "--quiet", "--filter", project),
        "images": docker("images", "--quiet", "--filter", f"label={CHECKOUT_LABEL}={folder}")
        + docker("images", "--quiet", "--filter", project)  # built by compose (web's dev server)
        + docker("images", "--quiet", f"{project_name(folder)}-dev"),
    }


def service_logs(folder: Path, service: str, tail: int = 80) -> str:
    """The last ``tail`` log lines of ``folder``'s compose ``service``, for a failure message."""
    project = f"label=com.docker.compose.project={project_name(folder)}"
    ids = docker("ps", "--all", "--quiet", "--filter", project, "--filter",
                 f"label=com.docker.compose.service={service}")  # fmt: skip
    if not ids:
        return f"(no {service} container)"
    found = subprocess.run(
        ["docker", "logs", "--tail", str(tail), ids[0]], capture_output=True, text=True, check=False
    )
    return found.stdout + found.stderr


def assert_cleaned(folder: Path, volume: str = "uv-shared") -> None:
    """No container, volume or image made for ``folder`` is left in Docker."""
    left = {kind: ids for kind, ids in leftovers(folder, volume).items() if ids}
    assert not left, f"left behind for {folder}: {left}"


# Run within the devcontainer, where /uv and its hard links are visible on the same mount.
ENVIRONMENT_SIZE = r"""
import json, os, stat, sys
own = total = 0
for root, dirs, files in os.walk(sys.argv[1]):
    dirs[:] = [name for name in dirs if name != "__pycache__"]
    for path in [root, *(os.path.join(root, name) for name in files)]:
        info = os.lstat(path)
        if stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode):
            size = info.st_blocks * 512
            total += size
            if stat.S_ISDIR(info.st_mode) or info.st_nlink == 1:
                own += size
print(json.dumps([own, total]))
"""
ENVIRONMENT_HASH = r"""
import hashlib, os, stat, sys
root = sys.argv[1]
hash = hashlib.sha256()
for directory, dirs, files in os.walk(root):
    dirs.sort()
    for name in sorted(files):
        path = os.path.join(directory, name)
        info = os.lstat(path)
        hash.update(os.path.relpath(path, root).encode() + b"\0")
        if stat.S_ISLNK(info.st_mode):
            hash.update(os.readlink(path).encode())
        elif stat.S_ISREG(info.st_mode):
            with open(path, "rb") as file:
                while chunk := file.read(1048576):
                    hash.update(chunk)
        hash.update(b"\0")
print(hash.hexdigest())
"""


def environment_size(dc: Devcontainer, path: str) -> tuple[int, int]:
    """Allocated bytes unique to this environment and total, excluding bytecode directories."""
    own, total = json.loads(dc.stdout("python3", "-c", ENVIRONMENT_SIZE, path))
    return int(own), int(total)


def environment_hash(dc: Devcontainer, path: str) -> str:
    """Hash every file, including bytecode, with its relative name."""
    return dc.stdout("python3", "-c", ENVIRONMENT_HASH, path).strip()


def host_env() -> dict[str, str]:
    """A host shell's environment: outside any devcontainer, so tools/dev.py bridges into one."""
    return {k: v for k, v in clean_env().items() if k != "IN_DEVCONTAINER"}


def host(workspace: Path, *argv: str, ok: bool = True, env: dict[str, str] | None = None) -> str:
    """Run a command as on the host (plus ``env``); it must succeed (or, with ``ok=False``, fail).
    stdin stays open (see Devcontainer.cli)."""
    with (
        STEPS.step(f"{workspace.name}, host: {' '.join(argv)}"),
        subprocess.Popen(
            argv,
            cwd=workspace,
            env=host_env() | (env or {}),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as proc,
    ):
        assert proc.stdout is not None
        output = proc.stdout.read()
        returncode = proc.wait()
    assert (returncode == 0) is ok, f"{argv} exited {returncode}:\n{output[-8000:]}"
    return output


class Devcontainer:
    """Drives one project's devcontainer through the devcontainer CLI, as devcontainers/ci does."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def up(self, *extra: str) -> str:
        """`devcontainer up`; the container id. The build and postCreate must be warning-free."""
        with STEPS.step(f"{self.workspace.name}: devcontainer up"):
            out = self.cli("up", "--workspace-folder", str(self.workspace), *extra)
        assert_warning_free(out)
        outcome = next(line for line in reversed(out.splitlines()) if line.startswith("{"))
        return str(json.loads(outcome)["containerId"])

    def exec(self, *command: str, limit_s: float | None = None) -> str:
        argv = ("exec", "--workspace-folder", str(self.workspace), *CI_ENV, *command)
        with STEPS.step(f"{self.workspace.name}: {' '.join(command)}"):
            return self.cli(*argv, limit_s=limit_s)

    def stdout(self, *command: str) -> str:
        """A command's stdout alone, as a pipe gets it: its logs (stderr) stay out (#90). Merged,
        they arrive in no fixed order, since the CLI forwards the two streams separately."""
        argv = ("exec", "--workspace-folder", str(self.workspace), *CI_ENV, *command)
        with STEPS.step(f"{self.workspace.name}: {' '.join(command)}"):
            return self.cli(*argv, merged=False)

    def label(self, name: str) -> str:
        """A label of the running dev container."""
        (cid,) = docker(
            "ps", "--quiet", "--filter", f"label=devcontainer.local_folder={self.workspace}"
        )
        config = json.loads(subprocess.check_output(["docker", "inspect", cid]))[0]["Config"]
        return str((config["Labels"] or {}).get(name, ""))

    def remove(self) -> None:
        """`make clean` on the host, as a person would: nothing this checkout made may remain."""
        host(self.workspace, "make", "clean")
        assert_cleaned(self.workspace)

    @staticmethod
    def cli(*args: str, merged: bool = True, limit_s: float | None = None) -> str:
        """The CLI's stdout, with its stderr merged in (or, unmerged, only in a failure message).
        After ``limit_s`` it is killed, which is a failure."""
        # stdin stays open (a pipe nobody writes) until the command ends. Under
        # docker-outside-of-docker with a root-owned socket (Docker Desktop), the feature proxies it
        # through socat, which closes the exec stream soon after stdin hits EOF: output is cut and
        # the command keeps running. So no communicate(); unmerged stderr goes to a file.
        with (
            tempfile.TemporaryFile("w+") as stderr,
            subprocess.Popen(
                [*DEVCONTAINER_CLI, *args],
                env=host_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT if merged else stderr,
                text=True,
                start_new_session=limit_s is not None,  # so that all of it can be killed
            ) as proc,
        ):
            assert proc.stdout is not None
            expired = threading.Event()

            def expire() -> None:
                expired.set()
                os.killpg(proc.pid, signal.SIGKILL)

            killer = threading.Timer(limit_s or 0, expire)
            if limit_s is not None:
                killer.start()
            try:
                output = proc.stdout.read()
                returncode = proc.wait()
            finally:
                killer.cancel()
            stderr.seek(0)
            logs = stderr.read()
        if expired.is_set():  # whatever the CLI's own status: a child of it can outlive it
            pytest.fail(f"devcontainer {args[0]} took over {limit_s}s:\n{(logs + output)[-12000:]}")
        if returncode != 0:
            pytest.fail(f"devcontainer {args[0]} failed:\n{(logs + output)[-12000:]}")
        return output
