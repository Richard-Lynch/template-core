"""Render a project, build its devcontainer and run its gate exactly as CI does.

Slow (image builds + dependency installs). Needs a docker daemon and node: `make e2e` in this
repo's devcontainer has both. Renders under the pytest basetemp (`.e2e/` in the checkout; see the
justfile).
"""

import json
import os
import re
import signal
import subprocess
import threading
from collections.abc import Iterator, Mapping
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
        # The image build and postCreate (`make setup`) are held to the gate's no-warnings bar.
        found = [m.group(0) for m in WARNING.finditer(out)]
        assert not found, "devcontainer up:\n" + "\n".join(found)
        outcome = next(line for line in reversed(out.splitlines()) if line.startswith("{"))
        self.container_ids.add(json.loads(outcome)["containerId"])

    def exec(self, *command: str) -> str:
        return self._cli("exec", "--workspace-folder", str(self.workspace), *CI_ENV, *command)

    def remove(self) -> None:
        """`make clean` on the host, as a person would: nothing this checkout made may remain."""
        host(self.workspace, "make", "clean")
        assert_cleaned(self.workspace)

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
        dc.up()  # developer flow: postCreate `make setup` creates uv.lock
        assert (out / "uv.lock").is_file()
        # `make setup` installed the hooks, which run inside the container: commit from there.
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


def gate(dc: Devcontainer) -> None:
    """Run CI's every-repo jobs (`make check`, `make audit`): pass, no warnings, rewrite nothing."""
    for target in ("check", "audit"):
        output = dc.exec("make", target)
        found = [m.group(0) for m in WARNING.finditer(output)]
        assert not found, f"make {target}:\n" + "\n".join(found)
    assert_clean(dc.workspace)


def assert_clean(out: Path) -> None:
    """The gate must not rewrite tracked files (a formatter or lock change would hide a failure)."""
    assert git(out, "status", "--porcelain", "--untracked-files=no") == ""


def assert_cleaned(folder: Path) -> None:
    """No container, image or venv volume made for ``folder`` is left in Docker."""

    def docker(*argv: str) -> list[str]:
        return subprocess.run(
            ["docker", *argv], capture_output=True, text=True, check=True
        ).stdout.split()

    assert (
        docker("ps", "--all", "--quiet", "--filter", f"label=devcontainer.local_folder={folder}")
        == []
    )
    assert (
        docker("images", "--quiet", "--filter", f"label=template-python-app.checkout={folder}")
        == []
    )


def host_env() -> dict[str, str]:
    """A host shell's environment: outside any devcontainer, so tools/dev.py bridges into one."""
    return {k: v for k, v in os.environ.items() if k != "IN_DEVCONTAINER"}


def host(workspace: Path, *argv: str, ok: bool = True) -> str:
    """Run a command as on the host; it must succeed (or, with ``ok=False``, fail). stdin stays
    open (see Devcontainer._cli)."""
    with subprocess.Popen(
        argv,
        cwd=workspace,
        env=host_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        assert proc.stdout is not None
        output = proc.stdout.read()
        returncode = proc.wait()
    assert (returncode == 0) is ok, f"{argv} exited {returncode}:\n{output[-8000:]}"
    return output


IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")
CLEAN = '"""Scratch."""\n\nX = 1\n'
UNUSED_IMPORT = '"""Scratch."""\n\nimport os\n\nX = 1\n'
RUFF_FAILED = re.compile(r"^ruff check\.+Failed$", re.MULTILINE)


def assert_hooks_rejected(output: str) -> None:
    """The commit failed on the hooks' verdict, not on git plumbing (issue #33)."""
    assert RUFF_FAILED.search(output), output[-8000:]
    assert "index.lock" not in output


def mcp_session(
    workspace: Path, argv: list[str], *messages: Mapping[str, object], last_id: int
) -> dict[int, dict[str, object]]:
    """Speak MCP over the stdio command as Claude Code does; replies by id, until ``last_id``."""
    with subprocess.Popen(
        argv,
        cwd=workspace,
        env=host_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,  # a timeout kills the whole bridge, not only its first process
    ) as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        killer = threading.Timer(180, os.killpg, (proc.pid, signal.SIGKILL))
        killer.start()
        try:
            proc.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
            proc.stdin.flush()
            replies: dict[int, dict[str, object]] = {}
            while last_id not in replies:
                line = proc.stdout.readline()
                assert line, f"the bridge closed stdout early; replies so far: {replies}"
                reply = json.loads(line)  # anything that isn't JSON-RPC on stdout fails here
                if isinstance(reply.get("id"), int):
                    replies[reply["id"]] = reply
        finally:
            killer.cancel()
            proc.stdin.close()
            os.killpg(proc.pid, signal.SIGTERM)
    return replies


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_app(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)

    # CI's smoke job: docker-outside-of-docker builds the prod image and probes it.
    smoke = dc.exec("make", "smoke")
    assert "healthz: healthy" in smoke
    assert "mcp: {" in smoke

    # Claude Code's view (O16): the committed stdio bridge starts this checkout's server and proxies
    # MCP over stdin/stdout, with no host port involved.
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "e2e", "version": "0"},
        },
    }
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "hello_echo", "arguments": {"text": "Ada"}},
    }
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    command = json.loads((workspace / ".mcp.json").read_text())["mcpServers"]["e2e-app"]
    replies = mcp_session(
        workspace, [command["command"], *command["args"]], initialize, initialized, call, last_id=2
    )
    server = replies[1]["result"]
    assert isinstance(server, dict)
    assert "- hello_*: " in server["instructions"]  # the app's module list, through the proxy
    result = replies[2]["result"]
    assert isinstance(result, dict)
    assert result["structuredContent"]["text"] == "Ada"

    # `make` on the host runs the target in the devcontainer; `make urls` finds the published ports.
    assert "the gate: everything CI checks" in host(workspace, "make")  # `make` alone = help
    assert re.search(r"app \(REST .*\): http://127\.0\.0\.1:\d+", host(workspace, "make", "urls"))

    # `make module` on the host (D64): the bridge carries NAME and DESCRIPTION verbatim into the
    # devcontainer, copier renders the module, and the gate still passes with no warnings.
    host(workspace, "make", "module", "NAME=probe_notes", "DESCRIPTION=It's $0: free.")
    module = workspace / "src" / "e2e_app" / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "It\'s $0: free."' in module.read_text()
    git(workspace, "add", "-A")
    git(workspace, "commit", "--quiet", "--no-verify", "-m", "add probe_notes")
    gate(dc)


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_host_commits_and_worktrees_run_their_own_checkouts_hooks(workspace: Path) -> None:
    # A commit on the host runs the hooks in the devcontainer against what is being committed: the
    # index git stages into for `commit -a` (index.lock) and `commit <paths>` (a temporary one).
    scratch = workspace / "src" / "e2e_app" / "scratch.py"
    scratch.write_text(CLEAN)
    host(workspace, "git", "add", str(scratch))
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "scratch")
    scratch.write_text(UNUSED_IMPORT)
    assert_hooks_rejected(host(workspace, "git", *IDENTITY, "commit", "-am", "bad", ok=False))
    scratch.write_text(CLEAN + "Y = 2\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-am", "commit -a")
    scratch.write_text(CLEAN + "Y = 3\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "commit <paths>", str(scratch))
    assert_clean(workspace)

    # Each worktree gets its own devcontainer, with working git and its own hooks.
    worktree = workspace.parent / "e2e-app-worktree"
    git(workspace, "worktree", "add", "--quiet", "-b", "feature", str(worktree))
    try:
        branch = host(worktree, "python3", "tools/dev.py", "run", "git", "branch", "--show-current")
        assert branch.strip().splitlines()[-1] == "feature"  # after `devcontainer up` progress
        ids = {
            folder: subprocess.run(
                [
                    "docker",
                    "ps",
                    "--quiet",
                    "--filter",
                    f"label=devcontainer.local_folder={folder}",
                ],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()
            for folder in (workspace, worktree)
        }
        assert ids[worktree]
        assert not set(ids[worktree]) & set(ids[workspace])

        # Claude Code points the *shared* core.hooksPath at the main checkout's hooks when it makes
        # a worktree: they must still check the worktree's own staged changes, in its container.
        git(workspace, "config", "core.hooksPath", str(workspace / ".githooks"))
        scratch = worktree / "src" / "e2e_app" / "scratch.py"
        scratch.write_text(UNUSED_IMPORT)
        host(worktree, "git", "add", str(scratch))
        assert_hooks_rejected(host(worktree, "git", *IDENTITY, "commit", "-m", "bad", ok=False))
        scratch.write_text(CLEAN)
        host(worktree, "git", "add", str(scratch))
        host(worktree, "git", *IDENTITY, "commit", "--quiet", "-m", "clean")
        assert_clean(workspace)  # the main checkout's files were never touched
    finally:
        host(worktree, "make", "clean")
        assert_cleaned(worktree)


@pytest.mark.parametrize("workspace", ["library"], indirect=True)
def test_library(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)
    dc.exec("make", "test-on", "PYTHON=3.13")
    dc.exec("make", "build")
    built = sorted(p.suffix for p in (workspace / "dist").iterdir() if p.name != ".gitignore")
    assert built == [".gz", ".whl"]
    assert "First release of e2e-library" in dc.exec("python3", "tools/release.py", "notes")

    # Versioned docs, as CI's docs job builds them (it pushes gh-pages; here it stays local).
    identity = [
        f"GIT_{who}_{what}={value}"
        for who in ("AUTHOR", "COMMITTER")
        for what, value in (("NAME", "t"), ("EMAIL", "t@example.com"))
    ]
    dc.exec("env", *identity, "make", "docs-deploy", "VERSION=0.1.0", "ALIAS=latest")
    pages = git(workspace, "ls-tree", "--name-only", "gh-pages")
    assert {"0.1.0", "latest", "versions.json"} <= set(pages.split())

    # The API-break check: nothing to compare before a release, a breaking change after one.
    assert "no release tag yet" in dc.exec("make", "api-check")
    git(workspace, "tag", "v0.1.0")
    data = workspace / "src" / "e2e_library" / "data.py"
    data.write_text(
        data.read_text().replace(
            "**frames: pl.DataFrame", "*, strict: bool, **frames: pl.DataFrame"
        )
    )
    with pytest.raises(pytest.fail.Exception, match="api-check"):
        dc.exec("make", "api-check")
