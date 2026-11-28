"""Render a project, build its devcontainer and run its gate exactly as CI does.

Slow (image builds + dependency installs). Needs a docker daemon and node: `just e2e` in this
repo's devcontainer has both. Renders under the pytest basetemp (`.e2e/` in the checkout; see the
justfile).
"""

import json
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.conftest import git, render

pytestmark = pytest.mark.e2e

DEVCONTAINER_CLI = ["npx", "--yes", "@devcontainers/cli@0.91.0"]
CI_ENV = ["--remote-env", "CI=true", "--remote-env", "UV_LOCKED=1"]
# A green gate must also be a quiet one: any tool's warning line fails the e2e.
WARNING = re.compile(r"^.*\b(warn|warning|deprecat\w*)\b.*$", re.IGNORECASE | re.MULTILINE)


class Devcontainer:
    """Drives one project's devcontainer through the devcontainer CLI, as devcontainers/ci does."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.container_ids: set[str] = set()

    def up(self, *extra: str) -> None:
        out = self._cli(
            "up",
            "--workspace-folder",
            str(self.workspace),
            "--remove-existing-container",
            *extra,
        )
        outcome = next(line for line in reversed(out.splitlines()) if line.startswith("{"))
        self.container_ids.add(json.loads(outcome)["containerId"])

    def exec(self, *command: str) -> str:
        return self._cli("exec", "--workspace-folder", str(self.workspace), *CI_ENV, *command)

    def remove(self) -> None:
        for container_id in self.container_ids:
            subprocess.run(
                ["docker", "rm", "--force", container_id],
                check=False,
                capture_output=True,
            )

    @staticmethod
    def _cli(*args: str) -> str:
        # stdin stays open (a pipe nobody writes) until the command ends. Under
        # docker-outside-of-docker with a root-owned socket (Docker Desktop), the feature proxies it
        # through socat, which closes the exec stream soon after stdin hits EOF: output is cut and
        # the command keeps running.
        with subprocess.Popen(
            [*DEVCONTAINER_CLI, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as proc:
            assert proc.stdout is not None
            output = proc.stdout.read()
            returncode = proc.wait()
        if returncode != 0:
            pytest.fail(f"devcontainer {args[0]} failed:\n{output[-12000:]}")
        return output


@pytest.fixture
def workspace(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    """A rendered project, committed, with its lock created by the developer flow."""
    kind = request.param
    name = f"e2e-{kind}"
    out = render(tmp_path_factory.mktemp(kind) / name, project_name=name, kind=kind)
    git(out, "init", "--quiet")
    git(out, "add", "-A")
    git(out, "commit", "--quiet", "-m", "copier copy")
    dc = Devcontainer(out)
    try:
        dc.up()  # developer flow: postCreate `just setup` creates uv.lock
        assert (out / "uv.lock").is_file()
        # `just setup` installed the hooks, which run inside the container: commit from there.
        dc.exec("git", "add", "-A")
        dc.exec(
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "--quiet",
            "-m",
            "lock",
        )
        dc.up(*CI_ENV)  # CI flow: postCreate under UV_LOCKED=1
        yield out
    finally:
        dc.remove()
        subprocess.run(
            ["docker", "volume", "rm", "--force", f"{name}-venv"],
            check=False,
            capture_output=True,
        )


def gate(dc: Devcontainer) -> None:
    """Run `just check` as CI does: it must pass, print no warnings, and rewrite nothing."""
    output = dc.exec("just", "check")
    assert not WARNING.findall(output), "\n".join(m.group(0) for m in WARNING.finditer(output))
    assert_clean(dc.workspace)


def assert_clean(out: Path) -> None:
    """The gate must not rewrite tracked files (a formatter or lock change would hide a failure)."""
    assert git(out, "status", "--porcelain", "--untracked-files=no") == ""


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_app_gate_and_smoke(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)
    # In the devcontainer, as CI's smoke job runs it (docker-outside-of-docker builds the image).
    output = dc.exec("just", "smoke")
    assert "healthz: healthy" in output
    assert "mcp: {" in output


@pytest.mark.parametrize("workspace", ["library"], indirect=True)
def test_library_gate_matrix_build_and_docs(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)
    dc.exec("just", "test-on", "3.13")
    dc.exec("just", "build")
    dc.exec("just", "docs-build")
    assert_clean(workspace)
    built = sorted(p.suffix for p in (workspace / "dist").iterdir() if p.name != ".gitignore")
    assert built == [".gz", ".whl"]
    assert (workspace / "site" / "index.html").is_file()
