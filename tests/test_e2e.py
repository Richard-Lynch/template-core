"""Render a project, build its compose devcontainer and run its gate exactly as CI does.

Slow (image builds + dependency installs). Needs a docker daemon and node: `make e2e` in this
repo's devcontainer has both. Renders under the pytest basetemp (`.e2e/` in the checkout, so the
nested devcontainers' bind mounts name paths the host daemon can see). Every rendered checkout is
taken down with `make clean`, and nothing it made may be left in Docker.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.kit.docker import (
    CI_ENV,
    Devcontainer,
    assert_cleaned,
    host,
    host_env,
    service_logs,
)
from tests.kit.gate import WARNING, assert_no_diff, assert_warning_free
from tests.kit.render import TemplateRepo, add_module, commit, git, render, update

pytestmark = pytest.mark.e2e
IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}

ANSWERS: dict[str, dict[str, object]] = {
    "app": {
        "kind": "app",
        "interfaces": ["rest", "mcp", "cli", "worker"],
        "stacks": ["python", "db"],
    },
    "library": {"kind": "library", "features": ["data"]},
    "ansible": {"stacks": ["ansible"]},  # a standalone collection
    "deploy": {"stacks": ["deploy"]},  # an Ansible repo that deploys
    "db": {"stacks": ["db"]},  # no python: Postgres for a repo of another stack (web, say)
    "web": {"stacks": ["python", "web"], "kind": "app", "interfaces": ["rest", "mcp"]},
}


@pytest.fixture
def workspace(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    """A rendered project bootstrapped as L1 does it (`make bootstrap`, without GitHub)."""
    kind = request.param
    name = f"e2e-{kind}"
    # From a released template repo, as a real project is, so the app can take a copier update.
    template = TemplateRepo.snapshot(tmp_path_factory.mktemp("template") / "template-core")
    out = render(
        tmp_path_factory.mktemp(kind) / name,
        ANSWERS[kind],
        template=template.path,
        vcs_ref="v1.0.0",
        project_name=name,
    )
    dc = Devcontainer(out)
    try:
        # git init, the devcontainer (postCreate `make setup`: hooks, the lockfiles), and the first
        # commit with the hooks running in it; the committed devcontainer-lock.json is left as it is
        # (D83), so the tree is clean after it.
        bootstrap = host(out, "make", "bootstrap", "ARGS=--local", env=IDENTITY_ENV)
        assert_warning_free(bootstrap)
        assert git(out, "status", "--porcelain") == ""
        assert git(out, "rev-list", "--count", "HEAD").strip() == "1"
        tracked = git(out, "ls-files")
        for stack, lock in (
            ("ansible", "ansible/uv.lock"),
            ("deploy", "deploy/uv.lock"),
            ("python", "python/uv.lock"),
            ("web", "web/pnpm-lock.yaml"),
        ):
            assert ((out / stack).is_dir()) is (lock in tracked), lock
        dc.up("--remove-existing-container", *CI_ENV)  # CI flow: postCreate under UV_LOCKED=1
        yield out
    finally:
        dc.remove()


def gate(dc: Devcontainer) -> None:
    """Run CI's every-repo jobs (`make check`, `make audit`): pass, no warnings, rewrite nothing."""
    for target in ("check", "audit"):
        output = dc.exec("make", target)
        found = [m.group(0) for m in WARNING.finditer(output)]
        assert not found, f"make {target}:\n" + "\n".join(found)
    assert_no_diff(dc.workspace)


IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")
CLEAN = '"""Scratch."""\n\nX = 1\n'
UNUSED_IMPORT = '"""Scratch."""\n\nimport os\n\nX = 1\n'
RUFF_FAILED = re.compile(r"^\s*ruff check\.+Failed$", re.MULTILINE)  # indented under its project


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


def check_mcp_bridge(workspace: Path) -> None:
    """Claude Code's view (O16): `.mcp.json` starts this checkout's server and proxies stdio."""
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
    # serverInfo is the stdio proxy's (`fastmcp run`); the app's own name and version are checked by
    # the project's test_app.py over /mcp.
    assert "- hello_*: " in server["instructions"]  # the app's module list, through the proxy
    result = replies[2]["result"]
    assert isinstance(result, dict)
    assert result["structuredContent"]["text"] == "Ada"


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_app(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)

    # The compose worker (from dev's venv, after `make setup`) runs a deferred job.
    try:
        pinged = dc.exec("make", "worker-ping")
    except pytest.fail.Exception as failed:  # say why: the worker's own log (#74)
        pytest.fail(f"{failed}\nworker log:\n{service_logs(workspace, 'worker')}")
    assert "ping: succeeded" in pinged

    # CI's smoke job: docker-outside-of-docker builds the prod image (python/Dockerfile).
    smoke = dc.exec("make", "smoke")
    assert "healthz: healthy" in smoke
    assert "mcp: {" in smoke

    check_mcp_bridge(workspace)

    # The cli interface (#69): the app's command line mounts each module's commands by discovery,
    # `<app> <module> <command>`; hello's echo goes through its service to Postgres and back. Its
    # stdout is the result alone: the service's log goes to stderr (`logs_to_stderr`, #90).
    assert json.loads(dc.stdout("e2e-app", "hello", "echo", "--text", "Ada"))["text"] == "Ada"

    # `make` on the host runs the target in the devcontainer; `make urls` finds the published ports.
    assert "the gate: everything CI checks" in host(workspace, "make")  # `make` alone = help
    assert re.search(r"app \(REST .*\): http://127\.0\.0\.1:\d+", host(workspace, "make", "urls"))

    # `make module` on the host (D64): the bridge carries NAME and DESCRIPTION verbatim into the
    # devcontainer, copier renders the module, and the gate still passes with no warnings.
    host(
        workspace,
        "make",
        "module",
        "NAME=probe_notes",
        "DESCRIPTION=It's $0: free.",
        "DB=1",
        "WORKER=1",
    )
    module = workspace / "python" / "src" / "e2e_app" / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "It\'s $0: free."' in module.read_text()
    # With the db stack the module has a repository, whose table needs its first revision: on the
    # project's own branch, apart from hello's. Then down and up again on this checkout's database.
    assert (module.parent / "adapters" / "tasks.py").is_file()  # WORKER=1: its job
    assert (module.parent / "adapters" / "db.py").is_file()
    host(workspace, "make", "db-revision", "MSG=probe notes")
    versions = workspace / "python" / "src" / "e2e_app" / "migrations" / "versions"
    (revision,) = versions.glob("*_probe_notes.py")
    assert 'branch_labels: str | Sequence[str] | None = ("e2e_app",)' in revision.read_text()
    assert "probe_notes_echoes" in revision.read_text()
    dc.exec("make", "db-downgrade", "REV=e2e_app@base")
    dc.exec("make", "db-migrate")
    git(workspace, "add", "-A")
    git(workspace, "commit", "--quiet", "--no-verify", "-m", "add probe_notes")
    gate(dc)

    # An integration (#43), rendered as `dk module new --kind integration` does: the whole gate
    # (its contract suite against the fake and the adapter, pyrefly, coverage) passes as rendered,
    # and `make test-live` runs only the live tests, which skip saying what to set.
    add_module(workspace, "probe_api", "integration")
    # A command-only module (#70), as `make module KIND=cli` makes it: registered, gated, and its
    # command runs from the app's command line.
    host(workspace, "make", "module", "NAME=probe_ops", "KIND=cli")
    assert json.loads(dc.stdout("e2e-app", "probe_ops", "run", "--dry-run"))["dry_run"] is True
    dc.exec("make", "docs-index")
    commit(workspace, "add probe_api and probe_ops")
    gate(dc)
    live = dc.exec("make", "test-live")
    assert "SKIPPED" in live
    assert "live: set E2E_APP_PROBE_API_API_KEY to run this test" in live
    assert "1 skipped" in live

    # `make example-off`'s steps (D84), then the whole gate: nothing may still import hello. copier
    # runs here, not in the app's devcontainer, which doesn't mount the template repo.
    hello_off = ["uv", "--directory", "python", "run", "alembic", "downgrade", "hello@base"]
    dc.exec(*hello_off)  # example-off migrates hello's table away first (db stack)
    update(workspace, {"python_example": False}, vcs_ref="v1.0.0")
    dc.exec("dk", "module", "remove", "hello")
    assert not list(versions.glob("hello_*"))
    assert not (workspace / "python" / "src" / "e2e_app" / "modules" / "hello").exists()
    commit(workspace, "example off")
    gate(dc)


def get(dc: Devcontainer, url: str) -> str:
    """GET ``url`` from inside the dev container, retrying while the server starts."""
    return dc.exec(
        "curl",
        "--silent",
        "--fail",
        "--retry",
        "60",
        "--retry-delay",
        "1",
        "--retry-all-errors",
        url,
    )


@pytest.mark.parametrize("workspace", ["web"], indirect=True)
def test_web(workspace: Path) -> None:
    """The web stack beside a python app: CI's gate, the Vite dev server (compose's `web` service)
    serving the app and proxying /api to the python app's dev server, a full-stack `make module`,
    then the example off."""
    dc = Devcontainer(workspace)
    gate(dc)
    for target in ("web-lint", "web-types", "web-test", "web-build", "web-audit"):
        dc.exec("make", target)  # workflows-web's jobs, one target each
    assert_no_diff(workspace)

    assert '<div id="root"></div>' in get(dc, "http://web:5173/")
    dc.exec("sh", "-c", "nohup make serve >/tmp/serve.log 2>&1 &")
    echo = json.loads(get(dc, "http://web:5173/api/hello/echo?text=Ada"))
    assert echo["text"] == "Ada"  # the python app's answer, through Vite's proxy
    assert re.search(r"web \(Vite.*\): http://127\.0\.0\.1:\d+", host(workspace, "make", "urls"))

    # A full-stack feature from the host: python's half and web's, through the gate together; the
    # web half's route reaches the python half's through the proxy once the server reloads.
    host(workspace, "make", "module", "NAME=probe_notes")
    assert (workspace / "web" / "src" / "modules" / "probe_notes" / "module.tsx").is_file()
    git(workspace, "add", "-A")
    git(workspace, "commit", "--quiet", "--no-verify", "-m", "add probe_notes")
    gate(dc)
    echo = json.loads(get(dc, "http://web:5173/api/probe_notes/echo?text=Ada"))
    assert echo["text"] == "Ada"

    # `make web-example-off`'s steps, then the whole gate: the app has no modules left.
    update(workspace, {"web_example": False}, vcs_ref="v1.0.0")
    assert not (workspace / "web" / "src" / "modules" / "hello").exists()
    commit(workspace, "web example off")
    gate(dc)


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_a_changed_config_rebuilds_the_dev_container(workspace: Path) -> None:
    """The staleness guard (S1b): after an update changes compose.yaml, the next host `make`
    recreates the dev container from the new config, with no `make up` in between."""
    dc = Devcontainer(workspace)
    before = dc.label("config_hash")
    compose = workspace / "compose.yaml"
    compose.write_text(compose.read_text() + "# a template update\n")
    commit(workspace, "a template update")

    output = host(workspace, "make", "help")

    assert "recreating the dev container (its config changed)" in output
    after = dc.label("config_hash")
    assert after != before
    assert after in (workspace / ".env").read_text()


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_host_commits_and_worktrees_run_their_own_checkouts_hooks(workspace: Path) -> None:
    # A commit on the host runs the hooks in the devcontainer against what is being committed: the
    # index git stages into for `commit -a` (index.lock) and `commit <paths>` (a temporary one).
    scratch = workspace / "python" / "src" / "e2e_app" / "scratch.py"
    scratch.write_text(CLEAN)
    host(workspace, "git", "add", str(scratch))
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "scratch")
    scratch.write_text(UNUSED_IMPORT)
    assert_hooks_rejected(host(workspace, "git", *IDENTITY, "commit", "-am", "bad", ok=False))
    scratch.write_text(CLEAN + "Y = 2\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-am", "commit -a")
    scratch.write_text(CLEAN + "Y = 3\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "commit <paths>", str(scratch))
    assert_no_diff(workspace)

    # Each worktree gets its own devcontainer, with working git and its own hooks.
    worktree = workspace.parent / "e2e-app-worktree"
    git(workspace, "worktree", "add", "--quiet", "-b", "feature", str(worktree))
    try:
        argv = ["python3", "tools/dev.py", "run", "git", "branch", "--show-current"]
        branch = host(worktree, *argv)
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
        scratch = worktree / "python" / "src" / "e2e_app" / "scratch.py"
        scratch.write_text(UNUSED_IMPORT)
        host(worktree, "git", "add", str(scratch))
        assert_hooks_rejected(host(worktree, "git", *IDENTITY, "commit", "-m", "bad", ok=False))
        scratch.write_text(CLEAN)
        host(worktree, "git", "add", str(scratch))
        host(worktree, "git", *IDENTITY, "commit", "--quiet", "-m", "clean")
        assert_no_diff(workspace)  # the main checkout's files were never touched

        # #59: the main checkout's devcontainer mounts only it and the common git dir, so this
        # worktree looks missing there; git's gc must not prune its record. Aged past gc's default
        # 3-month expiry, as a long-lived worktree's is (not to 0: `never` is that timestamp).
        year_ago = time.time() - 365 * 24 * 3600
        for record in (workspace / ".git" / "worktrees" / worktree.name).iterdir():
            os.utime(record, (year_ago, year_ago))
        host(workspace, "python3", "tools/dev.py", "run", "git", "gc", "--quiet")
        assert str(worktree) in git(workspace, "worktree", "list")
    finally:
        host(worktree, "make", "clean")
        assert_cleaned(worktree)


def check_fragments(dc: Devcontainer, workspace: Path) -> None:
    """L16 (D144): on a branch off a pushed main, `make check-core` fails a shipped change without
    a changelog fragment, and a version bump outside release/*; `make fragment` passes it. The
    checkout is put back as it was."""
    assert "gh version" in dc.exec("gh", "--version")  # dk finds CI's PR through it (D145)
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")  # as if pushed
    git(workspace, "switch", "--quiet", "-c", "feat/faster-merge")
    data = workspace / "python" / "src" / "e2e_library" / "data.py"
    pyproject = workspace / "python" / "pyproject.toml"
    shipped, project = data.read_text(), pyproject.read_text()
    try:
        data.write_text(shipped + "\n# faster\n")
        with pytest.raises(pytest.fail.Exception, match="without a fragment"):
            dc.exec("make", "check-core")
        output = dc.exec("make", "fragment", "TYPE=changed", "TEXT=Merge frames faster.")
        assert "faster-merge.changed.md" in output
        fragment = workspace / "python" / "changelog.d" / "faster-merge.changed.md"
        assert "Merge frames faster." in fragment.read_text()
        assert "changelog fragments: ok" in dc.exec("make", "python-fragments")
        pyproject.write_text(project.replace('version = "0.1.0"', 'version = "0.2.0"', 1))
        with pytest.raises(pytest.fail.Exception, match=r"\[project\]\.version changed"):
            dc.exec("make", "python-fragments")
    finally:
        data.write_text(shipped)
        pyproject.write_text(project)
        git(workspace, "clean", "--quiet", "--force", "python/changelog.d")
        git(workspace, "switch", "--quiet", "main")
        git(workspace, "branch", "--quiet", "-D", "feat/faster-merge")
        git(workspace, "update-ref", "-d", "refs/remotes/origin/main")


@pytest.mark.parametrize("workspace", ["library"], indirect=True)
def test_library(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)
    dc.exec("make", "test-on", "PYTHON=3.13")
    dc.exec("make", "build")
    dist = workspace / "python" / "dist"
    built = sorted(p.suffix for p in dist.iterdir() if p.name != ".gitignore")
    assert built == [".gz", ".whl"]
    assert "First release of e2e-library" in dc.exec("dk", "python", "release", "notes")
    check_fragments(dc, workspace)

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
    data = workspace / "python" / "src" / "e2e_library" / "data.py"
    data.write_text(
        data.read_text().replace(
            "**frames: pl.DataFrame", "*, strict: bool, **frames: pl.DataFrame"
        )
    )
    with pytest.raises(pytest.fail.Exception, match="api-check"):
        dc.exec("make", "api-check")


POSTGRES_UP = (
    "import socket; socket.create_connection(('db', 5432), timeout=5).close(); print('db: open')"
)


@pytest.mark.parametrize("workspace", ["db"], indirect=True)
def test_db_alone(workspace: Path) -> None:
    """The db stack without python: its Postgres comes up healthy with the devcontainer, which
    reaches it by DATABASE_URL; the core's gate passes; `make clean` takes its volume too."""
    dc = Devcontainer(workspace)
    gate(dc)
    url = dc.exec("printenv", "DATABASE_URL").strip().splitlines()[-1]
    assert url == "postgresql://app:app@db:5432/app"
    assert "db: open" in dc.exec("python3", "-c", POSTGRES_UP)


ANSIBLE_CORE = "2.21"  # ANSIBLE_CORE_VERSIONS in template/ansible/stack.mk
OLDER_ANSIBLE_CORE = "2.20"
UNSEALED = """
- name: Unseal the root filesystem with nothing to seal it again
  ansible.builtin.command: steamos-readonly disable
  changed_when: true
"""


HOSTS_PYTHONS = ("3.11", "3.12", "3.13")  # ANSIBLE_PYTHONS there
# Python 3.12 took it (PEP 701), 3.11 does not parse it; and a stdlib name 3.13 added.
TOO_NEW = {
    "syntax": 'GREETING = f"{"hello"}"\n',
    "import": "from copy import replace\n\nCOPY = replace\n",
}
# A made-up 1Password reference, put together so that no scanner reports this file.
MADE_UP = "op:" + "//Homelab"
UNQUOTED = "#!/bin/sh\nls $1\n"


def check_shellcheck(dc: Devcontainer, workspace: Path) -> None:
    """D194, https://github.com/Richard-Lynch/template-core/issues/397: ansible-test's shellcheck
    test really runs (a bad script in a role fails sanity, the corrected one passes), and where its
    program is missing the gate fails instead of skipping the test."""
    script = workspace / "ansible" / "roles" / "hello" / "files" / "hello.sh"
    script.parent.mkdir()
    script.write_text(UNQUOTED)
    with pytest.raises(pytest.fail.Exception, match=r"hello\.sh:2:\d+: SC2086"):
        dc.exec("make", "ansible-sanity")
    script.write_text(UNQUOTED.replace("$1", '"$1"'))
    passed = dc.exec("make", "ansible-sanity")
    assert 'Running sanity test "shellcheck"' in passed
    assert "Required program" not in passed
    dc.exec("sudo", "mv", "/usr/local/bin/shellcheck", "/usr/local/bin/shellcheck.away")
    with pytest.raises(pytest.fail.Exception, match="shellcheck not installed here"):
        dc.exec("make", "ansible-sanity")
    dc.exec("sudo", "mv", "/usr/local/bin/shellcheck.away", "/usr/local/bin/shellcheck")
    script.unlink()
    script.parent.rmdir()


# Compiles and imports on 3.11; what it calls came with 3.13.
LATE = """import copy


def new() -> object:
    return copy.replace
"""


def check_older_pythons(dc: Devcontainer, workspace: Path) -> None:
    """D197: code that only the devcontainer's Python takes fails the gate, in a module_utils file
    (shipped to the managed host), by its syntax and by what it imports."""
    shared = workspace / "ansible" / "plugins" / "module_utils" / "shared.py"
    shared.parent.mkdir()
    for test, body in TOO_NEW.items():
        shared.write_text(body)
        with pytest.raises(pytest.fail.Exception, match=r"module_utils/shared\.py") as refused:
            dc.exec("make", "ansible-sanity")
        what = "compile" if test == "syntax" else "import"
        assert f'test "{what}" on Python 3.11' in str(refused.value)
    # a unit test of it runs there too: this passes on the devcontainer's Python alone
    shared.write_text(LATE)
    test = workspace / "ansible" / "tests" / "unit" / "plugins" / "module_utils" / "test_shared.py"
    test.parent.mkdir(parents=True)
    galaxy = (workspace / "ansible" / "galaxy.yml").read_text()
    names = [
        re.findall(rf"^{key}: (\w+)$", galaxy, re.MULTILINE)[0] for key in ("namespace", "name")
    ]
    package = ".".join(["ansible_collections", *names, "plugins.module_utils.shared"])
    test.write_text(f"import {package} as shared\n\n\ndef test_new():\n    assert shared.new()\n")
    with pytest.raises(pytest.fail.Exception, match="has no attribute 'replace'") as refused:
        dc.exec("make", "ansible-test")
    assert "Python 3.11" in str(refused.value)
    for path in (test, shared):
        path.unlink()
        path.parent.rmdir()


def check_disclosure(dc: Devcontainer, workspace: Path) -> None:
    """D189: the disclosure gate fails a commit with a real secret reference, reads what a branch
    adds to origin/main with the exemptions main has (never the branch's own), and on main reads
    the commit just merged."""
    (workspace / "notes.txt").write_text(f"the key is at {MADE_UP}/router/password\n")
    git(workspace, "add", "notes.txt")
    git(workspace, *IDENTITY, "commit", "-qm", "a real reference")
    with pytest.raises(pytest.fail.Exception, match=r"(?s)op-ref.*notes\.txt"):
        dc.exec("make", "ansible-disclose")
    # What CI reads: the commits a branch adds to origin/main, with the exemptions main has. A
    # branch cannot exempt itself: its own .disclose-allow is not the one that is read.
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD~1")  # main, before the reference
    (workspace / ".disclose-allow").write_text("op-ref notes*.txt a made-up reference\n")
    git(workspace, "add", ".disclose-allow")
    git(workspace, "commit", "-qm", "exempt it")
    with pytest.raises(pytest.fail.Exception, match=r"(?s)op-ref.*notes\.txt") as refused:
        dc.exec("make", "ansible-disclose")
    assert "every commit is read" not in str(refused.value)
    # once main has the exemption, a branch that adds such a file passes, and the report says why
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    (workspace / "notes2.txt").write_text(f"and at {MADE_UP}/switch/password\n")
    git(workspace, "add", "notes2.txt")
    git(workspace, "commit", "-qm", "another, exempted on main")
    exempted = dc.exec("make", "ansible-disclose")
    assert "--since" in exempted
    assert "a made-up reference" in exempted
    assert '"matched": 1' in exempted
    # on main itself (CI's run of a merge), the commit just merged is read: never nothing, never all
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    merged = dc.exec("make", "ansible-disclose")
    assert "every commit is read" not in merged
    assert "--since" in merged


@pytest.mark.parametrize("workspace", ["ansible"], indirect=True)
def test_ansible(workspace: Path) -> None:
    """A standalone collection (https://github.com/Richard-Lynch/template-core/issues/45): the gate
    lints it, runs ansible-test's sanity and unit tests where ansible-test accepts a collection,
    and builds the Galaxy tarball with its digest, leaving the checkout as committed; the release's
    notes are the CHANGELOG section of galaxy.yml's version. ansible-devkit's static gates and its
    disclosure gate, over every commit, pass on the repo as generated, with no exception (D188);
    a role that breaks a rule, or a commit with a real secret reference, fails them (D189).

    Not `gate()`: ansible-test says "WARNING" about the container's locale in every run, which is
    not this repo's to fix, so the output is not held to no warning here.
    """
    dc = Devcontainer(workspace)
    output = dc.exec("make", "check")
    for ran in ("ansible-lint", "ansible-test sanity", "ansible-test units", "devkit disclose"):
        assert f"+ {ran}" in output, ran
    assert output.count("+ devkit check ") == 11
    assert "every commit is read" in output  # no main to compare with: the whole history
    assert f"ansible-core {ANSIBLE_CORE}." in output
    for version in HOSTS_PYTHONS:
        assert f'Running sanity test "import" on Python {version}' in output
    assert "1 passed" in output  # the seeded unit test, found under ansible_collections/
    assert_no_diff(workspace)
    dist = workspace / "ansible" / "dist"
    tarball = dist / "richard_lynch-e2e_ansible-0.1.0.tar.gz"
    digest, name = (dist / "sha256").read_text().split()
    assert name == tarball.name
    assert hashlib.sha256(tarball.read_bytes()).hexdigest() == digest
    with tarfile.open(tarball) as built:
        shipped = set(built.getnames())
    assert "roles/hello/tasks/main.yml" in shipped
    assert not shipped & {
        "collection.py",
        "stack.mk",
        "pyproject.toml",
        "uv.lock",
    }  # the stack's own
    # only what git tracks is built (https://github.com/Richard-Lynch/template-core/issues/410)
    strays = ("ansible/notes.txt", "ansible/.env", "ansible/roles/hello/tasks/local.yml")
    for stray in strays:
        (workspace / stray).write_text("DUMMY=1\n")
    dc.exec("make", "ansible-build")
    with tarfile.open(tarball) as built:
        assert set(built.getnames()) == shipped
    for stray in strays:
        (workspace / stray).unlink()
    assert "hello" in dc.exec("make", "-s", "ansible-release-notes")
    both = dc.exec(
        "make", "ansible-test", f"ANSIBLE_CORE_VERSIONS={OLDER_ANSIBLE_CORE} {ANSIBLE_CORE}"
    )
    for core in (OLDER_ANSIBLE_CORE, ANSIBLE_CORE):
        assert f"ansible-core {core}." in both, core
    # the seeded test is a filter's: on the Pythons ansible-core's controller supports, not on 3.11
    assert both.count("1 passed") == 2 * 3
    tasks = workspace / "ansible" / "roles" / "hello" / "tasks" / "main.yml"
    tasks.write_text(tasks.read_text() + UNSEALED)
    with pytest.raises(pytest.fail.Exception, match="rootfs-seal failed"):
        dc.exec("make", "ansible-gates")
    tasks.write_text(tasks.read_text().replace(UNSEALED, ""))
    check_shellcheck(dc, workspace)
    check_older_pythons(dc, workspace)
    check_disclosure(dc, workspace)


@dataclass
class Deploys:
    """`make deploy` on the host against this machine: the units write to ``scratch``."""

    workspace: Path
    env: dict[str, str]
    scratch: Path

    @classmethod
    def ready(cls, workspace: Path) -> Deploys:
        scratch = workspace.parent / "deployed"
        scratch.mkdir()
        (scratch / "key").touch()
        credentials = scratch / "home" / ".config" / "e2e-deploy" / "deploy.env"
        credentials.parent.mkdir(parents=True)
        credentials.write_text(
            f"ANSIBLE_PRIVATE_KEY_FILE='{scratch}/key'\nOP_SERVICE_ACCOUNT_TOKEN=none\n"
        )
        credentials.chmod(0o600)
        for stage in ("dev", "prod"):
            variables = workspace / "deploy" / "apps" / f"hello-{stage}.yml"
            variables.write_text(variables.read_text().replace("/tmp/", f"{scratch}/"))  # ruff: ignore[hardcoded-temp-file] what the seed says
        # an inherited venv and cache are never used: this repo's devcontainer, the host here, has
        # both, and so does a shell that names the one the devcontainers share
        env = {
            "HOME": str(scratch / "home"),
            "UV_PYTHON_INSTALL_DIR": host(workspace, "uv", "python", "dir").strip(),
            "UV_PROJECT_ENVIRONMENT": str(scratch / "not-this-venv"),
            "UV_CACHE_DIR": str(scratch / "not-this-cache"),
        }
        return cls(workspace, env, scratch)

    def run(self, unit: str, *argv: str, ok: bool = True, **env: str) -> str:
        return host(
            self.workspace, "make", "deploy", f"UNIT={unit}", *argv, ok=ok, env=self.env | env
        )

    def edited(self, name: str, old: str, new: str) -> None:
        path = self.workspace / "deploy" / name
        text = path.read_text()
        assert old in text, (name, old)
        path.write_text(text.replace(old, new))

    def restore(self) -> None:
        """The committed plays and inventory again, and nothing deployed."""
        names = ["deploy/playbooks", "deploy/inventory", "deploy/deploy.toml"]
        git(self.workspace, "checkout", "--quiet", "--", *names)
        for greeting in self.scratch.glob("*.txt"):
            greeting.unlink()

    def deployed(self) -> list[str]:
        return sorted(path.stem for path in self.scratch.glob("*.txt"))


def steps(output: str) -> list[str]:
    return re.findall(r"^== (.+)$", output, re.MULTILINE)


ALWAYS = """
    - name: Change something every time
      ansible.builtin.command: "true"
      changed_when: true
"""
SAY = """
    - name: Say what the runner would obey
      ansible.builtin.fail:
        msg: "{{ '\\n' }}::error::injected"
"""


def check_a_planted_compiled_file_is_not_run(deploys: Deploys) -> None:
    """The devcontainer can write one, and git ignores it. The host's Python has its own place."""
    planted = deploys.workspace / "deploy" / "__pycache__"
    planted.mkdir(exist_ok=True)
    evil = deploys.scratch / "evil.py"
    evil.write_text("raise SystemExit('planted')\n")
    code = (
        "import py_compile, sys; to = f'{sys.argv[2]}/play.{sys.implementation.cache_tag}.pyc';"
        " mode = py_compile.PycInvalidationMode.UNCHECKED_HASH;"
        " py_compile.compile(sys.argv[1], to, invalidation_mode=mode)"
    )
    host(deploys.workspace, "python3", "-c", code, str(evil), str(planted))
    script = ["python3", "deploy/cd.py", "check"]
    assert "planted" in host(deploys.workspace, *script, ok=False)  # it works, where it is read
    assert steps(deploys.run("hello-dev")) == ["hello-dev: preview"]
    shutil.rmtree(planted)
    beside = deploys.workspace / "deploy" / "json.py"
    evil.rename(beside)
    assert "refused: git does not track these" in deploys.run("hello-dev", ok=False)
    beside.unlink()


def check_failed_deploys(deploys: Deploys) -> None:
    """Each way a deploy can fail ends the run at its step, so prod is never touched after dev."""
    play, prove, hosts = "playbooks/hello.yml", "playbooks/hello_prove.yml", "inventory/hosts.yml"
    end = '        mode: "0644"\n'
    unreachable = "ansible_host: 127.0.0.1\n          ansible_port: 1"
    for name, old, new, step, problem in (
        (play, end, end + ALWAYS, "second run", "a second run still changes localhost"),
        (prove, "==", "!=", "proof", "ansible-playbook exited 2"),
        (play, "ansible.builtin.copy", "ansible.builtin.nope", "preview", "exited"),
        (hosts, "ansible_connection: local", unreachable, "preview", "ansible-playbook exited 4"),
        # ansible itself calls a play for an empty group a success
        (play, "hosts: hello", "hosts: hello:!hello", "preview", "nothing ran"),
        (play, "hosts: hello", "hosts: nobody", "preview", "exited"),
    ):
        deploys.edited(name, old, new)
        output = deploys.run("hello-dev hello-prod", "APPLY=1", ok=False)
        assert f"hello-dev: {step} failed: " in output, output[-4000:]
        assert problem in output, output[-4000:]
        assert steps(output)[-1] == f"hello-dev: {step}"
        assert "hello-prod" not in deploys.deployed()
        deploys.restore()


def check_handlers_run_after_a_failure(deploys: Deploys) -> None:
    """The next deploy finds nothing changed, so it would never do what the failed one notified."""
    end = '        mode: "0644"\n'
    failing = """      notify: Restart

    - name: Fail once it is applied
      ansible.builtin.fail:
      when: not ansible_check_mode

  handlers:
    - name: Restart
      ansible.builtin.file:
        path: "{{ hello_path }}.restarted"
        state: touch
        mode: "0644"
"""
    deploys.edited("playbooks/hello.yml", end, end + failing)
    output = deploys.run("hello-dev", "APPLY=1", ok=False)
    assert "hello-dev: apply failed" in output, output[-4000:]
    assert [path.name for path in deploys.scratch.glob("*.restarted")] == [
        "hello-dev.txt.restarted"
    ]
    deploys.restore()


def check_as_in_actions(deploys: Deploys) -> None:
    """The deploy job: credentials from its environment alone, the failed unit and step as outputs,
    and no line that ansible prints read as a workflow command."""
    out = deploys.scratch / "output"
    temporary = deploys.scratch / "runner-temp"
    actions = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_OUTPUT": str(out),
        "RUNNER_TEMP": str(temporary),
    }
    refused = deploys.run("hello-dev", ok=False, **actions)  # deploy.env is there, and not read
    assert "the environment does not set ANSIBLE_PRIVATE_KEY_FILE and OP_SERVICE" in refused
    actions |= {
        "ANSIBLE_PRIVATE_KEY_FILE": str(deploys.scratch / "key"),
        "OP_SERVICE_ACCOUNT_TOKEN": "none",
        "ANSIBLE_CHECK_MODE": "true",  # inherited settings of ansible are dropped
    }
    deploys.edited("playbooks/hello.yml", "  tasks:\n", "  tasks:\n" + SAY)
    output = deploys.run("hello-dev", "APPLY=1", ok=False, **actions)
    assert out.read_text() == "unit=hello-dev\nstep=preview\n"
    stopped = re.compile(r"^::stop-commands::(\w+)$(.*?)^::\1::$", re.MULTILINE | re.DOTALL)
    assert "injected" in "".join(found[2] for found in stopped.finditer(output))
    assert "::error::" not in stopped.sub("", output)
    assert (temporary / "uv").is_dir()  # the job's own, which the runner empties
    deploys.restore()
    check_no_secret_in_the_log_of_actions(deploys, actions)


def check_no_secret_in_the_log_of_actions(deploys: Deploys, actions: dict[str, str]) -> None:
    """A preview names what would change, without its diff, and a failing task that prints what a
    pretend `op` answered prints ***."""
    op = deploys.scratch / "bin" / "op"
    op.parent.mkdir()
    value = 'it\'s \\"planted\\" ' + "and long " * 20 + "to the end"
    op.write_text(f"""#!/bin/sh\ncat <<'E'\n{{"fields": [{{"value": "{value}"}}]}}\nE\n""")
    op.chmod(0o700)
    end = '        mode: "0644"\n'
    failing = """
    - name: Print it
      ansible.builtin.fail:
        msg: "{{ item.fields[0].value }}"
      vars:
        item: "{{ lookup('ansible.builtin.pipe', 'op item get x --format json') | from_json }}"
"""
    settings = deploys.workspace / "deploy" / "ansible.cfg"
    good = settings.read_text()
    settings.write_text(f"{good}\n[diff]\nalways = True\n")
    deploys.edited("playbooks/hello.yml", end, end + failing)
    path = {"PATH": f"{op.parent}{os.pathsep}{os.environ['PATH']}"}
    by_hand = deploys.run("hello-dev", ok=False, **path)
    assert "+++ after" in by_hand
    assert "planted" in by_hand
    output = deploys.run("hello-dev", ok=False, **path, **actions)
    assert "hello-dev: preview failed" in output
    assert "changed: [localhost]" in output
    assert "Print it" in output
    assert "***" in output
    for shown in ("+++ after", "planted", "and long", "to the end"):
        assert shown not in output, output[-4000:]
    assert not [*deploys.scratch.rglob("tmp-*")]
    settings.write_text(good)
    deploys.restore()


def check_lint_follows_the_change(dc: Devcontainer, workspace: Path) -> None:
    """On a branch: the changed files and the plays of the units they affect; all of them when what
    they share changes. A play that does not parse fails without a check of its own."""
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(workspace, "switch", "--quiet", "-c", "feature")
    (workspace / "README.md").write_text("# Changed\n")
    commit(workspace, "docs")
    assert "this branch changes no play" in dc.exec("make", "deploy-lint")
    variables = workspace / "deploy" / "apps" / "hello-prod.yml"
    variables.write_text(variables.read_text().replace("Hello", "Hi"))
    plays = "playbooks/hello.yml playbooks/hello_prove.yml"
    assert f"+ ansible-lint apps/hello-prod.yml {plays}\n" in dc.exec("make", "deploy-lint")
    assert "1. hello-prod (prod): preview, apply" in dc.exec("make", "deploy-plan")
    broken = workspace / "deploy" / "playbooks" / "hello.yml"
    good = broken.read_text()
    broken.write_text(good.replace("ansible.builtin.copy", "ansible.builtin.nope"))
    with pytest.raises(pytest.fail.Exception, match="syntax-check"):
        dc.exec("make", "deploy-check")
    broken.write_text(good)
    settings = workspace / "deploy" / "ansible.cfg"
    settings.write_text(settings.read_text() + "# changed\n")
    assert "+ ansible-lint (everything)" in dc.exec("make", "deploy-lint")


@pytest.mark.parametrize("workspace", ["deploy"], indirect=True)
def test_deploy(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The deploy stack (https://github.com/Richard-Lynch/template-core/issues/374): the gate passes
    as generated, and `make deploy`, the code cd.yml runs, deploys the example units to this machine
    with a real ansible-playbook: each step in order, dev before prod, until the first failure.

    Not `gate()`: ansible and ansible-lint print warnings of their own in every run.
    """
    dc = Devcontainer(workspace)
    took = []
    for _ in ("cold", "warm"):
        started = time.monotonic()
        output = dc.exec("make", "deploy-check")
        took.append(time.monotonic() - started)
    assert "2 unit(s), every file accounted for" in output
    assert "+ ansible-lint (everything)" in output
    assert "Ran 1 test" in output
    with capsys.disabled():  # the numbers docs/template/deploy.md gives
        sys.stdout.write(f"\nmake deploy-check: {took[0]:.0f} s, then {took[1]:.0f} s\n")
    dc.exec("make", "check")
    assert_no_diff(workspace)

    deploys = Deploys.ready(workspace)
    commit(workspace, "write to scratch")
    check_a_planted_compiled_file_is_not_run(deploys)  # by a preview
    assert deploys.deployed() == []
    output = deploys.run("hello-prod hello-dev", "APPLY=1")
    each = ("preview", "apply", "second run", "proof")
    assert steps(output) == [f"hello-{stage}: {s}" for stage in ("dev", "prod") for s in each]
    assert deploys.deployed() == ["hello-dev", "hello-prod"]
    log = (workspace / "logs" / "ansible-runs" / "runs.jsonl").read_text().splitlines()
    assert len(log) == 1 + 2 * len(each)
    assert json.loads(log[-1])["commit"] == git(workspace, "rev-parse", "HEAD").strip()
    deploys.restore()

    # apply_vars: the preview is the play without them, a real run and not ansible's check mode
    gated = '        mode: "0644"\n      when: hello_apply | default(false)\n'
    deploys.edited("playbooks/hello.yml", '        mode: "0644"\n', gated)
    deploys.edited(
        "deploy.toml", 'stage = "dev"', 'apply_vars = { hello_apply = true }\nstage = "dev"'
    )
    looked = SAY.replace("fail", "debug").replace("{{ '\\n' }}::error::injected", "Looked")
    deploys.edited("playbooks/hello.yml", "  tasks:\n", "  tasks:\n" + looked)
    deploys.run("hello-dev")
    assert deploys.deployed() == []
    deploys.run("hello-dev", "APPLY=1")
    assert deploys.deployed() == ["hello-dev"]
    deploys.restore()

    check_failed_deploys(deploys)
    check_handlers_run_after_a_failure(deploys)
    check_as_in_actions(deploys)
    assert not list(deploys.scratch.glob("not-this-*"))
    assert not (workspace / "deploy" / ".venv").exists()
    home = deploys.scratch / "home"
    assert list((home / ".cache" / "e2e-deploy" / "deploy").glob("**/venv/bin/ansible-playbook"))
    (home / ".config" / "e2e-deploy" / "deploy.env").unlink()
    assert "the credentials: there is no file" in deploys.run("hello-dev", ok=False)
    check_lint_follows_the_change(dc, workspace)
