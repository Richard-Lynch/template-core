"""Docker: drive a rendered project's devcontainer as CI does; prove `make clean` left nothing."""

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
from tools.dev import DEVCONTAINER_CLI_VERSION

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


def leftovers(folder: Path) -> dict[str, list[str]]:
    """What Docker still holds for ``folder``: containers, volumes, images, networks.

    Networks too: each takes one of the daemon's ~31 address pools
    (https://github.com/Richard-Lynch/template-core/issues/193).
    """
    project = f"label=com.docker.compose.project={project_name(folder)}"
    return {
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


def assert_cleaned(folder: Path) -> None:
    """No container, volume or image made for ``folder`` is left in Docker."""
    left = {kind: ids for kind, ids in leftovers(folder).items() if ids}
    assert not left, f"left behind for {folder}: {left}"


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
