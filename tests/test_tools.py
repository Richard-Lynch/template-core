"""Unit tests for tools/dev.py, the host bootstrap every generated repo copies.

It is a plain (not Jinja) stdlib script, so it is imported straight from template/tools/; each
test points its ROOT at a throwaway checkout. Every other behaviour is devkit-core's `dk`, tested
there.
"""

import ast
import contextlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Generator, Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests.kit.render import TEMPLATE, git, render
from tools.protect_venv import protect


@pytest.fixture(scope="module")
def dev() -> ModuleType:
    path = TEMPLATE / "template" / "tools" / "dev.py"
    spec = importlib.util.spec_from_file_location("dev", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- dev.py ---------------------------------------------------------------------------------------


def test_a_venv_s_mount_point_is_made_before_docker_makes_it(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Docker makes a missing one as root on Linux, and `make editor` could then not write there."""
    render(tmp_path, stacks=["python", "ansible"])
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "outdated", lambda: None)
    dev.refresh()
    for project in ("python", "ansible"):
        assert (tmp_path / project / ".venv").is_dir()
        (tmp_path / project / ".venv" / "kept").touch()
    dev.refresh()
    assert (tmp_path / "python" / ".venv" / "kept").exists()
    shutil.rmtree(tmp_path / "ansible")  # nor a project that isn't there
    dev.refresh()
    assert not (tmp_path / "ansible").exists()


def test_the_hosts_python_can_read_it() -> None:
    """An older one too, down to 3.8, to say that it is too old. ruff formats for this repo's own,
    where `except (A, B):` loses its parentheses, a syntax error before 3.14: an exception with a
    name keeps them."""
    for path in ("tools/dev.py", ".githooks/pre-commit"):
        source = (TEMPLATE / "template" / path).read_text()
        ast.parse(source, path, feature_version=(3, 8))
        ruff = ["ruff", "check", "--isolated", "--target-version=py38", "--select=E9", "-"]
        found = subprocess.run(ruff, input=source, capture_output=True, text=True, check=False)
        assert found.returncode == 0, found.stdout  # what `ast` lets through, such as f-strings


def test_the_readme_has_the_python_that_the_host_needs(dev: ModuleType) -> None:
    needs = "python3 ≥ {}.{},".format(*dev.NEEDS_PYTHON)
    assert needs in (TEMPLATE / "README.md").read_text()


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout and a git worktree of it."""
    main, worktree = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git(main, "init", "--quiet", "-b", "main")
    git(main, "commit", "--quiet", "--allow-empty", "-m", "x")
    git(main, "worktree", "add", "--quiet", str(worktree))
    return main.resolve(), worktree.resolve()


def test_a_worktree_mounts_its_main_checkouts_git_dir(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, checkout: tuple[Path, Path]
) -> None:
    main, worktree = checkout
    monkeypatch.setattr(dev, "ROOT", main)
    assert dev.git_common_dir() == main / ".git"
    monkeypatch.setattr(dev, "ROOT", worktree)
    assert dev.git_common_dir() == main / ".git"


def test_each_checkout_is_its_own_compose_project(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Same basename, different paths: different projects (the isolation bug S1a fixed)."""
    names = set()
    for parent in ("a", "b"):
        monkeypatch.setattr(dev, "ROOT", tmp_path / parent / "My.App")
        names.add(dev.project_name())
    assert len(names) == 2
    assert all(re.fullmatch(r"myapp-[0-9a-f]{8}", name) for name in names)


def test_the_config_hash_covers_what_the_dev_container_is_built_from(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for path in (".devcontainer/Dockerfile", "compose.yaml", "README.md", "db/services.yaml"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("v1\n")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    before = dev.config_hash()
    (tmp_path / "README.md").write_text("v2\n")
    assert dev.config_hash() == before, "a change the image doesn't see"
    for path in (".devcontainer/Dockerfile", "compose.yaml", "db/services.yaml"):
        (tmp_path / path).write_text("v2\n")
        assert dev.config_hash() != before, path
        before = dev.config_hash()


class FakeDocker:
    """Stands in for docker: `ps` finds the dev container ``labels`` (None: none)."""

    def __init__(self, labels: dict[str, str] | None) -> None:
        self.labels = labels
        self.ran: list[list[str]] = []

    def capture(self, *argv: str) -> str:
        if argv[:2] == ("docker", "ps"):
            return "" if self.labels is None else "c1"
        if argv[:2] == ("docker", "inspect"):
            return json.dumps([{"Config": {"Labels": self.labels, "Image": "vsc-x-uid"}}])
        return ""

    def run(self, argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        code = 1 if argv[:2] == ["git", "config"] else 0
        return subprocess.CompletedProcess(argv, code, "", "")

    def watched(self, argv: list[str], _what: str, stdout: object = None) -> int:
        return self.run(argv).returncode


@pytest.mark.parametrize(
    ("labels", "recreated"),
    [
        (None, False),
        ({"config_hash": "fresh", "devcontainer.local_folder": "/x"}, False),
        ({"config_hash": "stale", "devcontainer.local_folder": "/x"}, True),
        ({"config_hash": "fresh"}, True),  # started by `docker compose up`: no CLI labels
    ],
    ids=["no-container", "fresh", "stale", "not-the-clis"],
)
def test_env_writes_the_project_and_recreates_a_stale_dev_container(
    dev: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    labels: dict[str, str] | None,
    recreated: bool,
) -> None:
    docker = FakeDocker(labels)
    (tmp_path / ".devcontainer").mkdir()
    shutil.copy(
        TEMPLATE / ".devcontainer" / "Dockerfile", tmp_path / ".devcontainer" / "Dockerfile"
    )
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path / ".git")
    monkeypatch.setattr(dev, "capture", docker.capture)
    monkeypatch.setattr(dev.subprocess, "run", docker.run)
    monkeypatch.setattr(dev, "watched", docker.watched)
    dev.env()
    written = dict(line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines())
    assert written == {
        "COMPOSE_PROJECT_NAME": dev.project_name(),
        "CONFIG_HASH": "fresh",
        "DEV_WORKSPACE": str(tmp_path),
        "DEV_GIT_COMMON": str(tmp_path / ".git"),
        "IDLE_STOP_MINUTES": str(dev.IDLE_DEFAULT_MINUTES),
    }
    down = [*dev.compose("down", "--remove-orphans")]
    assert (down in docker.ran) is recreated


@pytest.mark.parametrize(
    ("available", "expected"),
    [({"devcontainer", "npx"}, ["devcontainer"]), ({"npx"}, ["npx", "--yes"])],
)
def test_cli_prefers_an_installed_devcontainer_cli(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, available: set[str], expected: list[str]
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda name: name if name in available else None)
    assert dev.cli()[: len(expected)] == expected


def test_a_headless_caller_does_not_download_the_cli(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda name: name if name == "npx" else None)
    monkeypatch.delenv("IS_HEADLESS_HOOK", raising=False)
    assert "--offline" not in dev.cli()
    monkeypatch.setenv("IS_HEADLESS_HOOK", "1")
    assert dev.cli()[:3] == ["npx", "--yes", "--offline"]


def test_cli_without_node_says_what_is_missing(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda _name: None)
    with pytest.raises(dev.DevError, match="devcontainer CLI or npx"):
        dev.cli()


def test_a_second_devcontainer_of_the_checkout_is_not_ours(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/424: found by the folder alone, one in
    `.devcontainer/<name>/` made `up` return with ours not running."""
    folder = f"devcontainer.local_folder={tmp_path}"
    config = f"devcontainer.config_file={tmp_path}/.devcontainer/"
    running = {"second": {folder, config + "second/devcontainer.json"}}

    def ps(*argv: str) -> str:
        assert argv[:3] == ("docker", "ps", "--quiet")
        wanted = {arg.removeprefix("label=") for arg in argv if arg.startswith("label=")}
        return "\n".join(name for name, labels in running.items() if wanted <= labels)

    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "capture", ps)
    assert dev.container_id() is None
    running["ours"] = {folder, config + "devcontainer.json"}
    assert dev.container_id() == "ours"


def test_clean_takes_the_project_down_with_its_volumes_and_images(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """compose down -v --rmi local, then the CLI's images and the checkout-labelled ones (by id)."""
    docker = FakeDocker({"config_hash": "fresh", "devcontainer.local_folder": "/x"})
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    present = {"vsc-x-uid", "vsc-x", "f573dc067d97"}  # the last: the smoke image, by id

    def capture(*argv: str) -> str:
        if argv[:2] == ("docker", "images"):
            return "f573dc067d97"
        if argv[:2] == ("docker", "ps") and docker.ran:
            return ""
        return docker.capture(*argv)

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if tuple(argv[:3]) == ("docker", "volume", "inspect"):
            return subprocess.CompletedProcess(argv, 1, "", "")
        if argv[:3] == ("docker", "image", "inspect"):
            return subprocess.CompletedProcess(argv, 0 if argv[3] in present else 1, "", "")
        return docker.run(argv, **kwargs)

    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev.subprocess, "run", run)
    monkeypatch.setattr(dev, "watched", docker.watched)
    dev.clean()
    assert dev.compose("down", "--volumes", "--rmi", "local", "--remove-orphans") in docker.ran
    removed = {argv[-1] for argv in docker.ran if argv[:3] == ["docker", "image", "rm"]}
    assert removed == present
    assert not [argv for argv in docker.ran if argv[:3] == ["docker", "volume", "rm"]]


def test_inside_the_devcontainer_commands_run_directly(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IN_DEVCONTAINER", "1")
    monkeypatch.setattr(
        dev, "up", lambda: pytest.fail("must not start a container from inside one")
    )
    assert dev.run(["true"]) == 0
    assert dev.run(["false"]) == 1


@pytest.fixture(params=["docker", "the devcontainer CLI"])
def bridged(
    request: pytest.FixtureRequest, dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> list[dict[str, Any]]:
    """What ``dev.run`` hands to Docker, or to the devcontainer CLI where `direct` can't (the two
    ways to run a command in a running container), as the variables the command gets and the
    command itself, as on the host (no container started). Its exit-status file is ``<status>``.
    The command "succeeds": the fake writes a 0 there."""
    monkeypatch.delenv("IN_DEVCONTAINER", raising=False)
    for name in dev.GIT_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "cli", lambda: ["devcontainer"])
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    if request.param == "docker":
        monkeypatch.setattr(
            dev,
            "direct",
            lambda remote, _status: dev.Direct(["docker", "exec", "c1"], dict(remote)),
        )
    else:
        monkeypatch.setattr(dev, "direct", lambda *_: "")
    calls: list[dict[str, Any]] = []

    def popen(argv: list[str], **_: object) -> MagicMock:
        if request.param == "docker":
            assert argv[:2] == ["docker", "exec"]
            assert not [a for a in argv if "=" in a and a.split("=")[0].isupper()]  # none in argv
            file = argv[argv.index("--env-file") + 1]
            assert (Path(file).stat().st_mode & 0o077) == 0  # only this user's
            lines = Path(file).read_text().splitlines()
            command = argv[argv.index("c1") + 1 :]
        else:
            lines = [a.removeprefix("--remote-env=") for a in argv if a.startswith("--remote-env=")]
            command = argv[argv.index(dev.EXIT_STATUS[0]) :]
        env = {k: v for k, _, v in (line.partition("=") for line in lines)}
        status = env["DEV_RUN_STATUS"]
        assert Path(status).parent.parent == tmp_path  # in the git dir: mounted, never tracked
        Path(status).write_text("0\n")
        env["DEV_RUN_STATUS"] = "<status>"
        calls.append({"env": env, "command": command})
        return MagicMock(wait=lambda *_: 0)

    monkeypatch.setattr(dev.subprocess, "Popen", popen)
    return calls


def test_on_the_host_commands_run_in_the_devcontainer(
    dev: ModuleType, bridged: list[dict[str, Any]]
) -> None:
    assert dev.run(["make", "check"]) == 0
    assert bridged == [
        {"env": {"DEV_RUN_STATUS": "<status>"}, "command": [*dev.EXIT_STATUS, "make", "check"]}
    ]


def test_gits_per_invocation_environment_reaches_the_devcontainer(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, bridged: list[dict[str, Any]]
) -> None:
    """A hook's GIT_INDEX_FILE (index.lock for `commit -a`) and a worktree's GIT_DIR go along;
    nothing else from the host does."""
    monkeypatch.setenv("GIT_INDEX_FILE", "/repo/.git/index.lock")
    monkeypatch.setenv("GIT_DIR", "/repo/.git/worktrees/wt")
    monkeypatch.setenv("GIT_PREFIX", "")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("HOME", "/host/home")
    monkeypatch.setenv("CI", "true")
    assert dev.run(["prek"]) == 0
    assert bridged == [
        {
            "env": {
                "GIT_INDEX_FILE": "/repo/.git/index.lock",
                "GIT_DIR": "/repo/.git/worktrees/wt",
                "GIT_PREFIX": "",
                "DEV_RUN_STATUS": "<status>",
            },
            "command": [*dev.EXIT_STATUS, "prek"],
        }
    ]


# A devcontainer CLI that runs `exec`'s command here, with its --remote-env; FAKE_CLI_MODE=cut exits
# 0 having run nothing, as `devcontainer exec` does when socat cuts its stream, and =fail exits 1.
FAKE_CLI = """\
import os, subprocess, sys
args = sys.argv[sys.argv.index("--workspace-folder") + 2 :]
env = dict(os.environ)
while args[0].startswith("--remote-env="):
    name, _, value = args.pop(0).removeprefix("--remote-env=").partition("=")
    env[name] = value
mode = os.environ.get("FAKE_CLI_MODE")
sys.exit({"cut": 0, "fail": 1}[mode] if mode else subprocess.run(args, env=env).returncode)
"""


@pytest.fixture
def fake_cli(dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("IN_DEVCONTAINER", raising=False)
    monkeypatch.delenv("FAKE_CLI_MODE", raising=False)
    script = tmp_path / "devcontainer.py"
    script.write_text(FAKE_CLI)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "cli", lambda: [sys.executable, str(script)])
    monkeypatch.setattr(dev, "container_id", lambda *_: None)  # nothing to stop after a lost status
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)


@pytest.mark.usefixtures("fake_cli")
def test_a_bridged_command_reports_its_own_exit_status(dev: ModuleType) -> None:
    assert dev.run(["sh", "-c", "exit 3"]) == 3
    assert dev.run(["true"]) == 0
    assert dev.run(["no-such-command-here"]) == 127


def test_the_docs_have_dockers_limits(dev: ModuleType) -> None:
    doc = (TEMPLATE / "template" / "docs" / "template" / "core.md").read_text()
    section = doc.partition("### When Docker doesn't answer")[2].partition("\n### ")[0]
    assert f"takes over {dev.DOCKER_NOTICE_S} seconds" in section
    assert f"after {dev.DOCKER_LIMIT_S} seconds" in section
    assert dev.DOCKER_LIMIT_S == 60, "it says `once a minute` too"


def test_a_stop_that_takes_its_time_is_not_blamed_on_docker(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`docker exec` lasts as long as its command, up to 12 seconds here; a question doesn't."""

    def run(argv: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
        time.sleep(1)  # so that the notice, due at once, is there
        return subprocess.CompletedProcess(argv, 0, "c1", "")

    monkeypatch.setattr(dev, "DOCKER_NOTICE_S", 0)
    monkeypatch.setattr(dev, "subprocess", SimpleNamespace(**(vars(subprocess) | {"run": run})))
    with monkeypatch.context() as patched:
        patched.setattr(dev, "container_id", lambda: "c1")
        dev.stop(Path("/x/status"), 2)
        assert capsys.readouterr().err == ""
    dev.container_id()
    assert "Docker hasn't answered yet" in capsys.readouterr().err


def test_a_silence_during_a_command_is_said_less_and_less(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Twenty limits pass. Docker answers nothing, at first; from the twelfth on, everything."""
    passed, asked = [0], [0]

    def wait(_limit: int) -> int:
        passed[0] += 1
        if passed[0] > 20:
            return 7
        raise subprocess.TimeoutExpired([], 1)

    def popen(*_: object, **__: object) -> MagicMock:
        asked[0] += 1
        return MagicMock(poll=lambda: 0 if passed[0] >= 12 else None)

    monkeypatch.setattr(dev, "subprocess", SimpleNamespace(**(vars(subprocess) | {"Popen": popen})))
    assert dev.wait(MagicMock(wait=wait), "x", lambda: True) == 7
    assert capsys.readouterr().err.count("may be lost") == 4  # after 1, 2, 4 and 8
    assert asked[0] == 2 + 9  # two at a time, no more, until there is an answer


@pytest.mark.parametrize("args", [[], ["/x/status"], ["/x/status", "2", "x"]])
def test_a_stop_with_other_arguments_prints_the_usage(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.setenv("IN_DEVCONTAINER", "1")
    monkeypatch.setattr(dev, "stop_here", lambda *_: pytest.fail("stopped something"))
    assert dev.main(["stop", *args]) == 2


def test_a_call_stopped_before_its_command_began_never_starts_it(
    dev: ModuleType, tmp_path: Path
) -> None:
    """`stop` removes the status file's directory: a client still connecting comes too late."""
    env = os.environ | {"DEV_RUN_STATUS": str(tmp_path / "gone" / "status")}
    argv = [*dev.EXIT_STATUS, "touch", str(tmp_path / "ran")]
    assert subprocess.run(argv, env=env, check=False).returncode == 1
    assert not (tmp_path / "ran").exists()


@pytest.mark.usefixtures("fake_cli")
def test_a_bridged_command_whose_status_never_arrives_fails(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """socat's cut stream: `devcontainer exec` exits 0 mid-command. A hook must not pass on that."""
    monkeypatch.setenv("FAKE_CLI_MODE", "cut")
    with pytest.raises(dev.DevError, match="never reported its exit status"):
        dev.run(["prek"])
    monkeypatch.setenv("FAKE_CLI_MODE", "fail")
    assert dev.run(["prek"]) == 1  # the CLI's own failure stands
    monkeypatch.setenv("IS_HEADLESS_HOOK", "1")  # npx with no copy of the CLI, and offline
    with pytest.raises(dev.DevError, match=r"CLI failed \(1\); .*run `make help`"):
        dev.run(["prek"])
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("dev-run-")]  # cleaned up


# --- .githooks ------------------------------------------------------------------------------------

FAKE_DEV = "import sys\nfrom pathlib import Path\nprint(Path(__file__).resolve(), *sys.argv[1:])\n"


def test_a_hook_bridges_into_the_checkout_git_runs_it_in_not_its_own(tmp_path: Path) -> None:
    """A shared, absolute core.hooksPath runs one checkout's hook file for every worktree: the
    hook must still run the committing checkout's tools/dev.py (git runs hooks at its top)."""
    worktree = tmp_path / "worktree"
    (worktree / "tools").mkdir(parents=True)
    (worktree / "tools" / "dev.py").write_text(FAKE_DEV)
    script = TEMPLATE / "template" / ".githooks" / "pre-commit"
    result = subprocess.run(
        [sys.executable, str(script), "origin"],
        cwd=worktree,
        input="",
        capture_output=True,
        text=True,
        check=True,
    )
    ran, *argv = result.stdout.splitlines()[-1].split()  # the last call: after `up`
    assert Path(ran) == (worktree / "tools" / "dev.py").resolve()
    assert argv[:2] == ["run", "prek"]
    assert f"--hook-dir={worktree.resolve() / '.githooks'}" in argv
    assert "--hook-type=pre-commit" in argv
    assert argv[-2:] == ["--", "origin"]


def test_a_hook_outside_a_checkout_fails_loudly(tmp_path: Path) -> None:
    script = TEMPLATE / "template" / ".githooks" / "pre-commit"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert "has no tools/dev.py" in result.stderr


# The real tools/dev.py with only the container plumbing replaced: no container is started, and the
# devcontainer CLI is FAKE_CLI.
SHIM_DEV = """\
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("dev", {dev!r})
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)
dev.ROOT = Path(__file__).resolve().parents[1]
dev.up = lambda: None
dev.cli = lambda: [sys.executable, {cli!r}]
dev.container_id = lambda *_: None
dev.git_common_dir = lambda: dev.ROOT
try:
    sys.exit(dev.main(sys.argv[1:]))
except dev.DevError as error:
    sys.exit(f"dev.py: {{error}}")
"""
# prek in the "devcontainer": fails.
FAKE_PREK = "#!/bin/sh\nexit 5\n"


def run_hook(tmp_path: Path, mode: str, slow_s: str) -> subprocess.CompletedProcess[str]:
    checkout, bin_dir = tmp_path / "checkout", tmp_path / "bin"
    (checkout / "tools").mkdir(parents=True)
    bin_dir.mkdir()
    (tmp_path / "devcontainer.py").write_text(FAKE_CLI)
    dev = TEMPLATE / "template" / "tools" / "dev.py"
    shim = SHIM_DEV.format(dev=str(dev), cli=str(tmp_path / "devcontainer.py"))
    (checkout / "tools" / "dev.py").write_text(shim)
    (bin_dir / "prek").write_text(FAKE_PREK)
    (bin_dir / "prek").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "IN_DEVCONTAINER"}
    env |= {"FAKE_CLI_MODE": mode, "PATH": f"{bin_dir}:{env['PATH']}", "PRE_COMMIT_SLOW_S": slow_s}
    return subprocess.run(
        [sys.executable, str(TEMPLATE / "template" / ".githooks" / "pre-commit"), "origin"],
        cwd=checkout,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("mode", ["", "cut"])
def test_a_hook_fails_when_its_bridged_status_is_lost(tmp_path: Path, mode: str) -> None:
    """#50: through socat the stream is cut and `devcontainer exec` exits 0. The hook must fail, not
    pass unchecked; and when the stream is whole, prek's own status goes through."""
    result = run_hook(tmp_path, mode, "5")
    if mode == "cut":
        assert result.returncode != 0
        assert "never reported its exit status" in result.stderr
    else:
        assert result.returncode == 5, result.stderr


def test_a_commit_inside_the_devcontainer_never_starts_the_stack(tmp_path: Path) -> None:
    """`up` could stop the container the commit runs in: inside it, the hook goes to run."""
    worktree = tmp_path / "worktree"
    (worktree / "tools").mkdir(parents=True)
    (worktree / "tools" / "dev.py").write_text(FAKE_DEV)
    script = TEMPLATE / "template" / ".githooks" / "pre-commit"

    def calls(in_container: str) -> list[str]:
        env = {**os.environ, "IN_DEVCONTAINER": in_container}
        done = subprocess.run(
            [sys.executable, str(script)],
            cwd=worktree,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return [line.split()[1] for line in done.stdout.splitlines()]

    assert calls("1") == ["run"]
    assert calls("") == ["up", "run"]


def test_a_slow_commit_says_its_time_and_where_to_see_each_hooks(tmp_path: Path) -> None:
    """D228: hooks over the limit say how long they took and which command shows each hook's time;
    the commit's status is prek's, not the slowness's. Under the limit they say nothing."""
    result = run_hook(tmp_path, "", "0")
    assert re.search(r"pre-commit: the hooks took \d+\.\d s", result.stderr), result.stderr
    assert "tools/dev.py run prek run --verbose" in result.stderr
    assert "D228" in result.stderr
    assert result.returncode == 5
    quiet = run_hook(tmp_path / "again", "", "5")
    assert "took" not in quiet.stderr


def test_the_command_a_slow_commit_points_to_shows_each_hooks_time(tmp_path: Path) -> None:
    """With the real prek: `prek run --verbose` reports a duration for each hook that ran. (In
    hook mode, prek 0.5 doesn't: that is why the hook points here and doesn't parse.)"""
    config = (
        "repos:\n  - repo: local\n    hooks:\n"
        "      - id: slow\n        name: slow one\n        entry: sleep 1\n"
        "        language: system\n        pass_filenames: false\n"
    )
    git(tmp_path, "init", "--quiet")
    (tmp_path / ".pre-commit-config.yaml").write_text(config)
    (tmp_path / "a").write_text("a\n")
    git(tmp_path, "add", "-A")
    result = subprocess.run(
        ["prek", "run", "--verbose"], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert re.search(r"slow one\.+Passed\n- hook id: slow\n- duration: 1\.\d\ds", result.stdout), (
        result.stdout + result.stderr
    )


# --- the devkit-core pin (https://github.com/Richard-Lynch/template-core/issues/203) --------------

DEVKIT_CORE = "https://github.com/Richard-Lynch/devkit-core"
# The pin as the first template release with it wrote it: an unedited one must keep working.
PIN = f"""\
FROM x
# renovate: datasource=git-tags depName=Richard-Lynch/devkit-core packageName={DEVKIT_CORE} version=v0.6.0
ARG DEVKIT_CORE_REF=74dc9694a51b64d63eed97496ed8e14ece7a4d12
RUN uv tool install "git+{DEVKIT_CORE}@${{DEVKIT_CORE_REF}}" \\
    && dk --version
"""  # ruff: ignore[line-too-long] Renovate's comment is one line
COMMIT = "74dc9694a51b64d63eed97496ed8e14ece7a4d12"
TAG_OBJECT = "098c5c5bdc4a51df313d17764e4a5b048cc714f3"
FORK_COMMIT = "f" * 40
ANNOTATED = f"{TAG_OBJECT}\trefs/tags/v0.6.0\n{COMMIT}\trefs/tags/v0.6.0^{{}}\n"
LIGHTWEIGHT = f"{COMMIT}\trefs/tags/v0.6.0\n"


class Pinned:
    """A checkout with a pin, and devkit-core's `git ls-remote` answering ``stdout``. Any other
    program dev.py starts is recorded in ``ran``, not run."""

    def __init__(self, root: Path) -> None:
        self.dockerfile = root / ".devcontainer" / "Dockerfile"
        self.dockerfile.parent.mkdir(parents=True)
        self.dockerfile.write_text(PIN)
        self.stdout = ANNOTATED
        self.fails: Exception | tuple[int, str] | None = None
        self.asked: list[tuple[list[str], dict[str, str]]] = []
        self.ran: list[list[str]] = []

    def run(self, argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def popen(self, argv: list[str], *, env: dict[str, str] | None = None, **_: object) -> Any:
        if "ls-remote" in argv:
            return self.answer(argv, env or {})
        self.ran.append(argv)
        return MagicMock(wait=lambda *_: 0)

    @contextlib.contextmanager
    def answer(self, argv: list[str], env: dict[str, str]) -> Generator[MagicMock]:
        self.asked.append((argv, env))
        if isinstance(self.fails, Exception):
            raise self.fails
        code, stderr = self.fails or (0, "")
        process = MagicMock(returncode=code)
        process.communicate.return_value = ("" if code else self.stdout, stderr)
        yield process


@pytest.fixture
def pinned(dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Pinned:
    fake = Pinned(tmp_path / "checkout")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("IN_DEVCONTAINER", raising=False)
    monkeypatch.setattr(dev, "ROOT", tmp_path / "checkout")
    monkeypatch.setattr(dev.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(dev.subprocess, "run", fake.run)
    monkeypatch.setattr(dev.subprocess, "Popen", fake.popen)
    monkeypatch.setattr(dev.os, "execvp", lambda _file, argv: fake.ran.append(argv))
    return fake


@pytest.mark.parametrize("stdout", [ANNOTATED, LIGHTWEIGHT], ids=["annotated", "lightweight"])
def test_dk_on_the_host_runs_the_dev_images_pin(
    dev: ModuleType, pinned: Pinned, stdout: str
) -> None:
    """OD-9: `make repo-check` runs dk through uvx at the commit the dev image installs, once
    devkit-core says it is the tag's. Git can't ask for a login."""
    pinned.stdout = stdout
    dev.main(["dk", "repo", "check"])
    source = f"git+{DEVKIT_CORE}@{COMMIT}#subdirectory=python"
    assert pinned.ran == [["uvx", "--from", source, "--python", "3.14", "dk", "repo", "check"]]
    ((argv, env),) = pinned.asked
    assert argv[-3:] == [DEVKIT_CORE, "refs/tags/v0.6.0", "refs/tags/v0.6.0^{}"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_ASKPASS"] == ""
    assert "credential.helper=" in argv


# Every command of dev.py's that starts devkit-core, or the container it is installed in.
STARTS_DEVKIT = [
    ["dk", "repo", "apply"],
    ["env"],
    ["up"],
    ["run", "make", "check"],
    ["bootstrap", "--local"],
]  # and `mcp`, which answers a client: tests/test_mcp_bridge.py


@pytest.mark.parametrize("command", STARTS_DEVKIT, ids=lambda c: c[0])
def test_a_forks_commit_never_runs(
    dev: ModuleType, pinned: Pinned, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """A commit that is not the tag's, which GitHub serves through devkit-core's URL when a fork
    has it, stops the command before uvx, docker or the devcontainer CLI, with one line."""
    pinned.dockerfile.write_text(PIN.replace(COMMIT, FORK_COMMIT))
    with pytest.raises(dev.DevError) as error:
        dev.main(command)
    for part in ("v0.6.0", FORK_COMMIT, COMMIT, DEVKIT_CORE):
        assert part in str(error.value)
    assert "\n" not in str(error.value)
    assert [argv for argv in pinned.ran if argv[0] != "git"] == []  # bootstrap's own `git init`
    assert capsys.readouterr().out == ""  # stdout is the command's
    with pytest.raises(dev.DevError):  # never remembered as proven
        dev.main(command)


LIVE = {"main": 1, "ci-web": 2, "main-protection": 3, "release tags": 4}


@pytest.fixture
def live_rulesets(dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A checkout that declares `main` alone, and GitHub with LIVE; the API paths read."""
    folder = pinned.dockerfile.parents[1] / ".github" / "rulesets"
    folder.mkdir(parents=True)
    (folder / "main.json").write_text('{"name": "main"}')
    read: list[str] = []

    def capture(*argv: str) -> str:
        if argv[:3] == ("gh", "repo", "view"):
            return "o/r"
        assert argv[:2] == ("gh", "api")
        read.append(argv[2])
        if "?" in argv[2]:
            return json.dumps([{"name": name, "id": number} for name, number in LIVE.items()])
        return f"the JSON of {argv[2]}"

    monkeypatch.setattr(dev, "capture", capture)
    return read


def test_apply_never_deletes_a_ruleset_it_was_not_told_to(
    dev: ModuleType, pinned: Pinned, live_rulesets: list[str]
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/408: `dk repo apply` deletes what no
    file declares. It doesn't start while that is a rule nobody named; a removed stack's may go."""
    with pytest.raises(dev.DevError, match=r"'main-protection', 'release tags'") as error:
        dev.main(["dk", "repo", "apply"])
    assert "ci-web" not in str(error.value)
    with pytest.raises(dev.DevError, match=r"nothing applied.*'release tags'"):  # one of the two
        dev.main(["dk", "repo", "apply", "--delete-ruleset", "main-protection"])
    with pytest.raises(dev.DevError, match="no undeclared ruleset 'main'"):  # a declared one
        dev.main(["dk", "repo", "apply", "--delete-ruleset", "main"])
    with pytest.raises(dev.DevError, match="needs a name"):
        dev.main(["dk", "repo", "apply", "--delete-ruleset"])
    for odd in (
        ["repo", "apply", "--root", "/elsewhere"],  # another repo than the one looked at
        ["repo", "--layout", "stack", "apply"],
    ):
        with pytest.raises(dev.DevError, match="takes only"):
            dev.main(["dk", *odd])
    assert pinned.ran == []
    assert {path.split("?")[0] for path in live_rulesets} == {"repos/o/r/rulesets"}


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("live", [True, False])
def test_immutable_releases_are_turned_on_and_never_off(
    dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch,
    declared: bool, live: bool,
) -> None:  # fmt: skip
    """`dk` does not know the setting, so dev.py compares and applies it around `dk`."""
    settings = pinned.dockerfile.parents[1] / ".github" / "repo-settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"immutable_releases": True} if declared else {}))
    asked: list[tuple[str, ...]] = []

    def capture(*argv: str) -> str:
        if argv[:3] == ("gh", "repo", "view"):
            return "o/r"
        asked.append(argv)
        return json.dumps({"enabled": live})

    monkeypatch.setattr(dev, "capture", capture)
    path = "repos/o/r/immutable-releases"
    dev.main(["dk", "repo", "apply"])
    on = ("gh", "api", "--method", "PUT", path)
    assert asked == ([("gh", "api", path)] if declared else []) + (
        [on] if declared and not live else []
    )
    pinned.ran.clear()
    if declared and not live:
        with pytest.raises(dev.DevError, match="immutable releases: want on, live off"):
            dev.main(["dk", "repo", "check"])
    else:
        dev.main(["dk", "repo", "check"])
    assert [argv[-2:] for argv in pinned.ran] == [["repo", "check"]]  # dk's own findings too
    asked.clear()
    dev.main(["dk", "repo", "check", "--rulesets-only"])  # CI's token may not read the setting
    assert asked == []


def test_a_make_targets_args_are_split_as_a_shell_does_and_run_by_none(
    dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ruleset's name may have spaces: `ARGS="--delete-ruleset 'release tags'"`."""
    got: list[list[str]] = []
    monkeypatch.setattr(dev, "host_dk", got.append)
    monkeypatch.setenv("ARGS", "--delete-ruleset 'release tags' $(id) ; id")
    dev.main(["--with-args", "dk", "repo", "apply"])
    dev.main(["dk", "repo", "check"])  # only when it is asked to
    assert got == [
        ["repo", "apply", "--delete-ruleset", "release tags", "$(id)", ";", "id"],
        ["repo", "check"],
    ]
    monkeypatch.setenv("ARGS", "'open")
    with pytest.raises(dev.DevError, match="ARGS: No closing quotation"):
        dev.main(["--with-args", "dk", "repo", "apply"])


def test_apply_prints_each_ruleset_it_deletes(
    dev: ModuleType,
    pinned: Pinned,
    live_rulesets: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """GitHub keeps no copy, so the JSON to put it back from comes first. `dk` gets its own
    arguments alone."""
    named = ["--delete-ruleset", "release tags", "--delete-ruleset", "main-protection"]
    dev.main(["dk", "repo", "apply", *named])
    (argv,) = pinned.ran
    assert argv[argv.index("dk") :] == ["dk", "repo", "apply"]
    printed = capsys.readouterr().err
    for number in (2, 3, 4):
        assert f"the JSON of repos/o/r/rulesets/{number}" in printed
    assert "repos/o/r/rulesets/1" not in live_rulesets


@pytest.mark.parametrize("command", [["down"], ["clean"]], ids=lambda c: c[0])
def test_a_bad_pin_can_still_be_cleaned_up(
    dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    monkeypatch.setattr(dev, "capture", lambda *_: "")
    monkeypatch.setattr(
        dev, "ask", lambda *args: subprocess.CompletedProcess(args, 1, "", "no shared volume")
    )
    pinned.dockerfile.write_text(PIN.replace(COMMIT, FORK_COMMIT))
    assert dev.main(command) == 0
    assert pinned.asked == []


def before_install(instruction: str) -> str:
    """The pin, then ``instruction``, then the install."""
    return PIN.replace("RUN uv", f"{instruction}\nRUN uv")


# Dockerfiles in which the pinned commit is not (or can't be seen to be) the one installed.
UNEXPECTED = {
    "no-version": PIN.replace(" version=v0.6.0", ""),
    "tag": PIN.replace(COMMIT, "v0.6.0"),  # a tag is not a pin
    "apart": PIN.replace("ARG", "\nARG"),  # the comment belongs to something else
    "none": "FROM x\n",
    "twice": before_install(f"ARG DEVKIT_CORE_REF={FORK_COMMIT}"),  # docker uses the last one
    "lowercase": before_install(f"arg  DEVKIT_CORE_REF={FORK_COMMIT}"),
    "continued": before_install(f"ARG DEVKIT_CORE_REF\\\n={FORK_COMMIT}"),
    "split-name": before_install(f"ARG DEVKIT_\\\n# why\nCORE_REF={FORK_COMMIT}"),
    "env": PIN.replace("FROM x\n", f"FROM x\nENV DEVKIT_CORE_REF {FORK_COMMIT}\n"),
    "env-quoted": before_install(f'ENV "DEVKIT_CORE"_REF={FORK_COMMIT}'),
    "shell": PIN.replace("RUN uv", f"RUN DEVKIT_CORE_REF={FORK_COMMIT}; uv"),
    "default": PIN.replace("{DEVKIT_CORE_REF}", f"{{DEVKIT_CORE_REF:+{FORK_COMMIT}}}"),
    "other-repo": PIN.replace(f"git+{DEVKIT_CORE}", "git+https://github.com/someone/devkit-core"),
    "right-in-a-comment": PIN.replace("{DEVKIT_CORE_REF}", f"{{DEVKIT_CORE_REF:+{FORK_COMMIT}}}")
    + f"# git+{DEVKIT_CORE}@${{DEVKIT_CORE_REF}}\n",
}


@pytest.mark.parametrize("dockerfile", UNEXPECTED.values(), ids=UNEXPECTED)
def test_a_pin_that_may_not_be_what_is_installed_is_refused(
    dev: ModuleType, pinned: Pinned, dockerfile: str
) -> None:
    pinned.dockerfile.write_text(dockerfile)
    with pytest.raises(dev.DevError, match="DEVKIT_CORE_REF") as error:
        dev.devkit_ref()
    assert "\n" not in str(error.value)
    assert pinned.asked == []


@pytest.mark.parametrize(
    "dockerfile",
    [
        PIN,
        (TEMPLATE / "template" / ".devcontainer" / "Dockerfile").read_text(),
        PIN.replace(
            "FROM x\n",
            "# DEVKIT_CORE_REF is devkit-core's\nFROM x\nARG OTHER_REF=\\\n1\nENV DEVKIT_CORE=1\n",
        )
        + "# DEVKIT_CORE_REF=ours\nRUN dk help && echo \\\n  done\nUSER dev\n",
    ],
    ids=["first-shipped", "shipped-now", "a-projects-lines-around-it"],
)
def test_a_shipped_pin_is_accepted_whatever_is_around_it(
    dev: ModuleType, pinned: Pinned, dockerfile: str
) -> None:
    pinned.dockerfile.write_text(dockerfile)
    tag, sha = dev.DEVKIT_PIN.search(dockerfile).groups()
    pinned.stdout = f"{sha}\trefs/tags/{tag}\n"
    assert dev.devkit_ref() == sha


@pytest.mark.parametrize(
    "stdout",
    [
        f"\n{ANNOTATED}",
        f"{COMMIT}\trefs/tags/v0.6.0\textra\n",
        f"{COMMIT} refs/tags/v0.6.0\n",
        f"{COMMIT[:12]}\trefs/tags/v0.6.0\n",
        f"{FORK_COMMIT}\trefs/tags/v0.6.0\n{LIGHTWEIGHT}",
        "<html>sign in to this network</html>\n",
    ],
    ids=["blank-line", "extra-field", "no-tab", "short", "twice", "a-web-page"],
)
def test_an_answer_that_is_not_a_list_of_refs_is_refused(
    dev: ModuleType, pinned: Pinned, stdout: str
) -> None:
    pinned.stdout = stdout
    with pytest.raises(dev.DevError, match=r"cannot verify .* not a list of refs") as error:
        dev.devkit_ref()
    assert "\n" not in str(error.value)


def test_a_tag_devkit_core_does_not_have_is_refused(dev: ModuleType, pinned: Pinned) -> None:
    """Git's patterns match the end of a ref: a branch may be called `refs/tags/v0.6.0` too."""
    for stdout in ("", f"{COMMIT}\trefs/heads/refs/tags/v0.6.0\n"):
        pinned.stdout = stdout
        with pytest.raises(dev.DevError, match=r"v0\.6\.0.*no such tag"):
            dev.devkit_ref()


OFFLINE = (128, "fatal: unable to access 'https://x/':\nCould not resolve host: github.com\n")


@pytest.mark.parametrize(
    ("failure", "said"),
    [
        (OFFLINE, "Could not resolve host"),
        ((1, ""), "git exited 1"),
        (FileNotFoundError(2, "No such file or directory", "git"), "No such file"),
    ],
    ids=["offline", "silent", "no-git"],
)
def test_no_answer_is_never_a_yes(
    dev: ModuleType, pinned: Pinned, failure: Exception | tuple[int, str], said: str
) -> None:
    """Without the network an unproven pin is refused, in one line; a proven one needs none."""
    pinned.fails = failure
    with pytest.raises(dev.DevError, match=r"cannot verify devkit-core v0\.6\.0") as error:
        dev.devkit_ref()
    assert said in str(error.value)
    assert "\n" not in str(error.value)
    pinned.fails = None
    assert dev.devkit_ref() == COMMIT
    pinned.fails = failure
    assert dev.devkit_ref() == COMMIT
    assert len(pinned.asked) == 2


def test_a_headless_caller_does_not_wait_for_an_unproven_pin(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, pinned: Pinned
) -> None:
    monkeypatch.setenv("IS_HEADLESS_HOOK", "1")
    with pytest.raises(dev.DevError, match=r"isn't verified on this machine yet; .*`make up`"):
        dev.main(["run", "make", "fix"])
    assert (pinned.asked, pinned.ran) == ([], [])


def test_a_server_that_never_answers_is_given_up_on(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Within the limit, with a reason, and with git's helper stopped too, not left waiting."""
    assert dev.DEVKIT_TIMEOUT_S <= 30
    helper = tmp_path / "helper"
    os.mkfifo(helper)
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\nsh -c 'exec 3>\"{helper}\"; sleep 60; :' &\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setattr(dev, "DEVKIT_TIMEOUT_S", 2)
    alive = os.open(helper, os.O_RDONLY | os.O_NONBLOCK)
    try:
        with pytest.raises(dev.DevError, match="no answer in 2s"):
            dev.devkit_tag("v0.6.0")
        # End of file: nobody holds the write end any more. (A helper still there: BlockingIOError.)
        os.set_blocking(alive, True)
        started = time.monotonic()
        assert os.read(alive, 1) == b""
        assert time.monotonic() - started < 30
    finally:
        os.close(alive)


def test_a_proven_pin_is_remembered_for_every_checkout_but_only_exactly(
    dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert dev.devkit_ref() == COMMIT
    worktree = Pinned(tmp_path / "worktree")
    monkeypatch.setattr(dev, "ROOT", tmp_path / "worktree")
    assert dev.devkit_ref() == COMMIT
    assert len(pinned.asked) == 1
    worktree.dockerfile.write_text(PIN.replace(COMMIT, FORK_COMMIT))  # another commit
    with pytest.raises(dev.DevError):
        dev.devkit_ref()
    worktree.dockerfile.write_text(PIN.replace("v0.6.0", "v0.6"))  # another tag
    with pytest.raises(dev.DevError):
        dev.devkit_ref()
    worktree.dockerfile.write_text(PIN)
    monkeypatch.setattr(dev, "DEVKIT_CORE", "https://github.com/someone/devkit-core")
    pinned.fails = OFFLINE
    with pytest.raises(dev.DevError, match="someone"):  # another repo
        dev.devkit_ref()


@pytest.mark.parametrize("home", [".", "home", "link"])
def test_a_checkout_cannot_bring_its_own_proof(
    dev: ModuleType, pinned: Pinned, monkeypatch: pytest.MonkeyPatch, home: str
) -> None:
    """A file from the repo is never read as proof, not even with the home directory in it, or
    with that a link to somewhere else."""
    (dev.ROOT.parent / "elsewhere").mkdir()
    (dev.ROOT / "link").symlink_to(dev.ROOT.parent / "elsewhere")
    monkeypatch.setenv("HOME", str(dev.ROOT / home))
    planted = dev.ROOT / home / dev.DEVKIT_VERIFIED
    planted.parent.mkdir(parents=True)
    planted.write_text(f"{DEVKIT_CORE} v0.6.0 {FORK_COMMIT}\n")
    pinned.dockerfile.write_text(PIN.replace(COMMIT, FORK_COMMIT))
    with pytest.raises(dev.DevError, match=COMMIT):
        dev.devkit_ref()


def test_a_proven_pin_runs_when_it_cannot_be_remembered(
    dev: ModuleType, pinned: Pinned, tmp_path: Path
) -> None:
    (tmp_path / "home").write_text("not a directory\n")
    assert [dev.devkit_ref(), dev.devkit_ref()] == [COMMIT, COMMIT]
    assert len(pinned.asked) == 2


def test_real_git_reads_the_tag_from_devkit_core_and_not_the_checkouts_config(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The same with real git and no network: this machine's config (a mirror, a proxy) is used, and
    the checkout's own, which code in the devcontainer can write, is not. Nor from inside a hook."""
    upstream = tmp_path / "mirror" / "Richard-Lynch" / "devkit-core"
    fork, root = tmp_path / "fork", tmp_path / "checkout"
    shas = {}
    for repo in (upstream, fork, root):
        repo.mkdir(parents=True)
        git(repo, "init", "--quiet", "-b", "main")
        git(repo, "commit", "--quiet", "--allow-empty", "-m", repo.name)
        git(repo, "tag", "light")
        git(repo, "tag", "--annotate", "annotated", "-m", "x")
        shas[repo] = git(repo, "rev-parse", "HEAD").strip()
    # Git takes the longest match: the checkout's, if it read it.
    git(root, "config", f"url.{fork.as_uri()}.insteadOf", DEVKIT_CORE)
    config = tmp_path / "gitconfig"
    mirror = (tmp_path / "mirror").as_uri()
    config.write_text(f'[url "{mirror}/"]\n\tinsteadOf = https://github.com/\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_DIR", str(root / ".git"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(dev, "ROOT", root)
    for tag in ("light", "annotated"):
        assert dev.devkit_tag(tag) == shas[upstream], tag
    assert dev.devkit_tag("v9.9.9") is None

    # With the home in the checkout, the global config is the repo's own content too: not read.
    (root / ".gitconfig").write_text(f'[url "{fork.as_uri()}"]\n\tinsteadOf = {DEVKIT_CORE}\n')
    monkeypatch.delenv("GIT_CONFIG_GLOBAL")
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # unredirected, git stops before the network
    with pytest.raises(dev.DevError, match="'https' not allowed"):
        dev.devkit_tag("light")


# --- dev.py bootstrap (L1) ------------------------------------------------------------------------


def ci_run(run_id: int, workflow: str, conclusion: str = "success", **kw: object) -> dict:
    """A `gh run view` state: a completed run whose jobs all have ``conclusion``."""
    jobs = kw.pop("jobs", [{"name": f"{workflow} / make check", "conclusion": conclusion}])
    return {
        "databaseId": run_id,
        "workflowName": workflow,
        "headSha": kw.pop("sha", None),
        "status": kw.pop("status", "completed"),
        "conclusion": conclusion,
        "url": f"https://github.com/o/my-svc/actions/runs/{run_id}",
        "attempt": kw.pop("attempt", 1),
        "event": kw.pop("event", "push"),
        "jobs": jobs,
    }


class FakeCI:
    """GitHub's runs for the pushed commit. Each `gh run list` moves every listed run to its next
    state in ``views`` (the last one repeats); `gh run view` shows a run's current state, jobs
    included. ``late`` lists a run from that `gh run list` call on (counting from 1); ``logs`` is
    each run's `--log-failed`; ``blips`` fails that many `gh run view` calls first (``log_blips``
    those of `--log-failed`); ``refuse`` fails `gh run rerun`. Reruns are recorded.
    """

    def __init__(
        self,
        views: dict[int, list[dict]],
        *,
        late: dict[int, int] | None = None,
        logs: dict[int, str] | None = None,
        blips: int = 0,
        refuse: bool = False,
    ) -> None:
        self.views = views
        self.late = late or {}
        self.logs = logs or {}
        self.blips = blips
        self.log_blips = 0  # set by a test, like `blips` but for `--log-failed`
        self.garbled = 0  # set by a test: that many `gh run list` calls print cut-off JSON
        self.refuse = refuse
        self.sha = ""
        self.lists = 0
        self.current: dict[int, dict] = {}
        self.reruns: list[str] = []

    def runs(self, sha: str, limit: int = 20) -> str:
        """`gh run list`: the newest ``limit`` runs (gh's default is 20)."""
        self.sha = sha
        self.lists += 1
        for i, queue in self.views.items():
            if self.late.get(i, 1) <= self.lists:
                self.current[i] = self.state(queue.pop(0) if len(queue) > 1 else queue[0])
        newest = sorted(self.current.values(), key=lambda r: -r["databaseId"])[:limit]
        return json.dumps([{k: r[k] for k in r if k != "jobs"} for r in newest])

    def state(self, state: dict) -> dict:
        return {**state, "headSha": state["headSha"] or self.sha}

    def view(self, argv: list[str]) -> tuple[int, str]:
        run_id = int(argv[3])
        if "--log-failed" in argv:
            if self.log_blips:
                self.log_blips -= 1
                return 1, ""
            return 0, self.logs.get(run_id, "")
        if self.blips:
            self.blips -= 1
            return 1, ""
        return 0, json.dumps(self.current[run_id])

    def rerun(self, run_id: str) -> int:
        self.reruns.append(run_id)
        return 1 if self.refuse else 0


# Made-up addresses, put together so that no scanner reports this file.
AT_GITHUB = "@" + "github.com"
NOREPLY = "123+octo-cat@users.noreply.github.com"


class FakeHost:
    """git runs for real in the copy; GitHub (gh) and `dk repo apply` are recorded and faked."""

    def __init__(self, origin: Path) -> None:
        self.origin = origin
        self.calls: list[list[str]] = []
        self.real = subprocess.run
        self.ci = FakeCI({7: [ci_run(7, "core")]})
        self.signed_in = True
        self.visibility = ""  # origin's, once `gh repo create` made it
        self.refuse_push = False

    def __call__(self, argv: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        assert all(isinstance(a, str) for a in argv), f"argv must be strings: {argv}"
        self.calls.append(argv)
        if argv[0] == "git" and "push" in argv and self.refuse_push:
            return subprocess.CompletedProcess(argv, 1, "", "")
        if argv[0] == "git":
            cwd = str(kwargs["cwd"])  # dev.py reads only git's returncode and its captured text
            return self.real(argv, cwd=cwd, capture_output=True, text=True, check=False)
        if argv[:3] == ["gh", "repo", "create"]:
            cwd = str(kwargs["cwd"])
            self.real(["git", "init", "--quiet", "--bare", str(self.origin)], check=True)
            self.real(["git", "remote", "add", "origin", str(self.origin)], cwd=cwd, check=True)
            self.visibility = "PUBLIC" if "--public" in argv else "PRIVATE"
        code, stdout = 0, ""
        if argv[:3] == ["gh", "run", "list"]:
            limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 20
            stdout = self.ci.runs(argv[4], limit)
            if self.ci.garbled:
                self.ci.garbled -= 1
                stdout = stdout[: len(stdout) // 2]
        elif argv[:3] == ["gh", "run", "view"]:
            code, stdout = self.ci.view(argv)
        elif argv[:3] == ["gh", "run", "rerun"]:
            code = self.ci.rerun(argv[3])
        elif argv[:3] == ["gh", "api", "user"]:
            code, stdout = (0, NOREPLY) if self.signed_in else (4, "")
        elif argv[:3] == ["gh", "repo", "view"]:
            seen = self.visibility if argv[3] == str(self.origin) else "PUBLIC"
            code, stdout = (0, seen) if self.signed_in else (4, "")
        return subprocess.CompletedProcess(argv, code, stdout, "")

    def ran(self) -> list[list[str]]:
        """The calls that act (not git's own queries)."""
        quiet = {"rev-parse", "remote", "diff-tree", "status", "var", "rev-list", "config"}
        return [c for c in self.calls if not (c[0] == "git" and c[1] in quiet)]


@pytest.fixture
def fresh_copy(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, FakeHost]:
    """A directory as `uvx copier copy` leaves it; no container is started."""
    root = tmp_path / "my-svc"
    root.mkdir()
    (root / ".copier-answers.yml").write_text("_commit: v2.0.0\nproject_name: my-svc\n")
    (root / "README.md").write_text("# my-svc\n")
    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, "t")
    for var in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(var, "t@example.com")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # never this machine's identity
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(dev, "ROOT", root)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "CI_POLL_S", 0)
    monkeypatch.setattr(dev, "CI_RERUN_WAIT_S", 0)
    host = FakeHost(tmp_path / "origin.git")

    def popen(argv: Sequence[str], **options: object) -> MagicMock:
        return MagicMock(wait=lambda: host(argv, **options).returncode)

    # dev.py's alone: FakeHost runs git with the real one.
    fakes = {"run": host, "Popen": popen}
    monkeypatch.setattr(dev, "subprocess", SimpleNamespace(**(vars(subprocess) | fakes)))
    return root, host


def commit_as(monkeypatch: pytest.MonkeyPatch, author: str, committer: str) -> None:
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", author)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", committer)


def test_bootstrap_takes_a_fresh_copy_to_green_ci(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    assert dev.main(["bootstrap"]) == 0
    dev_py = str((TEMPLATE / "template" / "tools" / "dev.py").resolve())
    sha = git(root, "rev-parse", "HEAD").strip()
    acted = host.ran()
    assert acted[:6] == [
        ["git", "init", "--quiet", "--initial-branch=main"],
        ["git", "add", "--all"],
        ["git", "commit", "--quiet", "--message", "chore: generate from template-core"],
        ["gh", "repo", "create", "my-svc", "--private", "--source", "."],
        [
            "git",
            *("-c", "credential.https://github.com.helper="),
            *("-c", "credential.https://github.com.helper=!gh auth git-credential"),
            *("push", "--quiet", "--no-follow-tags", "--set-upstream", "origin", "HEAD"),
        ],
        [sys.executable, dev_py, "dk", "repo", "apply"],
    ]
    listing = ["gh", "run", "list", "--commit", sha, "--json"]
    view = ["gh", "run", "view", "7", "--json"]
    assert acted[6][:6] == listing
    ci = [c for c in acted[6:] if c[0] == "gh"]
    assert all(c[:6] == listing or c[:5] == view for c in ci), ci
    assert any(c[:5] == view for c in acted)
    assert git(root, "status", "--porcelain") == ""


def test_bootstrap_skips_the_steps_already_done(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resumable: a local bootstrap, then a public one, re-runs nothing that is done."""
    root, host = fresh_copy
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    assert dev.main(["bootstrap", "--local"]) == 0
    assert not any(c[0] == "gh" for c in host.calls)
    host.calls.clear()
    assert dev.main(["bootstrap", "--public"]) == 0
    acted = [c[:3] for c in host.ran()]
    assert ["git", "init", "--quiet"] not in acted
    assert ["git", "commit", "--quiet"] not in acted
    assert ["gh", "repo", "create", "my-svc", "--public", "--source", "."] in host.ran()
    host.calls.clear()
    assert dev.main(["bootstrap"]) == 0  # all done: push (a no-op), apply, CI
    assert not any(c[:3] == ["gh", "repo", "create"] for c in host.calls)
    push = ["git", "push", "--quiet", "--no-follow-tags", "--set-upstream", "origin", "HEAD"]
    assert [c for c in host.calls if "push" in c] == [push]  # with the owner's login, not gh's
    assert git(root, "log", "--oneline").count("\n") == 1


def test_bootstrap_refuses_an_unknown_option(dev: ModuleType) -> None:
    with pytest.raises(dev.DevError, match="unknown option"):
        dev.bootstrap(["--everyone"])


# --- bootstrap --public: the email addresses it would publish -----------------------------------
# https://github.com/Richard-Lynch/template-core/issues/217


@pytest.mark.parametrize("who", ["GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"])
def test_a_public_bootstrap_stops_before_it_publishes_an_email(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    """Author or committer: nothing is started, committed or created, and a re-run just works."""
    root, host = fresh_copy
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    monkeypatch.setenv(who, "me@example.com")
    monkeypatch.setattr(dev, "up", lambda: pytest.fail("started the devcontainer"))
    with pytest.raises(dev.DevError) as stopped:
        dev.main(["bootstrap", "--public"])
    message = str(stopped.value)
    assert "public history for good: me@example.com\n" in message
    assert f"    git config user.email {NOREPLY}\n    make bootstrap-public\n" in message
    assert 'make bootstrap ARGS="--public --publish-email"' in message
    assert [c[:2] for c in host.ran()] == [["git", "init"], ["gh", "api"]]
    # What the message says to do, then again.
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL")
    monkeypatch.delenv("GIT_COMMITTER_EMAIL")
    git(root, "config", "user.email", NOREPLY)
    assert dev.main(["bootstrap", "--public"]) == 0
    assert git(root, "log", "--format=%ae %ce").split() == [NOREPLY, NOREPLY]


def test_a_public_bootstrap_reads_the_config_git_reads(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An included file's author.email outranks user.email; without gh's answer the message gives
    the noreply address's form."""
    root, host = fresh_copy
    host.signed_in = False
    monkeypatch.delenv("GIT_AUTHOR_EMAIL")
    monkeypatch.delenv("GIT_COMMITTER_EMAIL")
    included, config = root.parent / "work.gitconfig", root.parent / "gitconfig"
    included.write_text("[author]\n\temail = me@example.com\n")
    config.write_text(f"[user]\n\temail = {NOREPLY}\n[include]\n\tpath = {included}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    with pytest.raises(dev.DevError, match=r"for good: me@example\.com") as stopped:
        dev.main(["bootstrap", "--public"])
    form = "ID+USERNAME@users.noreply.github.com"
    assert f"    git config user.email {form}\n" in str(stopped.value)
    assert "(author.email, " in str(stopped.value)


def test_a_public_bootstrap_checks_the_commits_it_would_push(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A commit made before (--local) counts, whatever git would use now. Amending mends it only
    while it is the last one."""
    root, host = fresh_copy
    assert dev.main(["bootstrap", "--local"]) == 0
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    host.calls.clear()
    with pytest.raises(dev.DevError, match=r"for good: t@example\.com") as stopped:
        dev.main(["bootstrap", "--public"])
    assert "    git commit --amend --no-edit --reset-author\n" in str(stopped.value)
    assert [c[:2] for c in host.ran()] == [["gh", "api"]]
    commit_as(monkeypatch, "t@example.com", NOREPLY)
    git(root, "commit", "--quiet", "--allow-empty", "-m", "second")
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    git(root, "commit", "--quiet", "--allow-empty", "-m", "third")
    with pytest.raises(dev.DevError, match="\nCommits that have it: 2") as stopped:
        dev.main(["bootstrap", "--public"])
    assert "    git c" not in str(stopped.value)  # no command that wouldn't solve it
    assert "https://git-scm.com/book/en/v2/Git-Tools-Rewriting-History" in str(stopped.value)
    assert dev.main(["bootstrap", "--public", "--publish-email"]) == 0


def test_a_public_bootstrap_does_not_trust_origins_refs(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """origin/main can be from a private repo that origin named before."""
    root, _ = fresh_copy
    assert dev.main(["bootstrap", "--local"]) == 0
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    with pytest.raises(dev.DevError, match=r"for good: t@example\.com"):
        dev.main(["bootstrap", "--public"])


def test_a_public_bootstrap_checks_again_after_setup_and_the_hooks(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `make up` or a hook changed after the first check is seen before GitHub is touched."""
    _, host = fresh_copy
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    monkeypatch.setattr(dev, "up", lambda: commit_as(monkeypatch, NOREPLY, "hook@example.com"))
    with pytest.raises(dev.DevError, match=r"for good: hook@example\.com"):
        dev.main(["bootstrap", "--public"])
    assert not any(c[:2] == ["gh", "repo"] or "push" in c for c in host.calls)


def test_a_bare_rerun_checks_what_it_pushes_to_a_public_repo(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The push failed after the repo was created: the message names the same command, and a re-run
    without --public is checked all the same, unless origin is private."""
    root, host = fresh_copy
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    host.refuse_push = True
    with pytest.raises(dev.DevError, match=r"push failed: .* `make bootstrap-public` again"):
        dev.main(["bootstrap", "--public"])
    host.refuse_push = False
    commit_as(monkeypatch, "me@example.com", NOREPLY)
    git(root, "commit", "--quiet", "--allow-empty", "-m", "a fix")
    host.calls.clear()
    with pytest.raises(dev.DevError, match=r"for good: me@example\.com") as stopped:
        dev.main(["bootstrap"])
    assert "\n    make bootstrap\n" in str(stopped.value)
    assert '\n    make bootstrap ARGS="--publish-email"' in str(stopped.value)
    host.signed_in = False
    with pytest.raises(dev.DevError, match="can't say if origin is public"):
        dev.main(["bootstrap"])
    assert not any("push" in c for c in host.calls)
    host.signed_in, host.visibility = True, "PRIVATE"
    assert dev.main(["bootstrap"]) == 0  # the repo exists: it is pushed to, not created again
    assert git(root, "rev-parse", "origin/main") == git(root, "rev-parse", "HEAD")
    assert not any(c[:3] == ["gh", "repo", "create"] for c in host.calls)
    for url in (host.origin, root.parent / "public.git"):  # git pushes to every push URL
        git(root, "remote", "set-url", "--add", "--push", "origin", str(url))
    with pytest.raises(dev.DevError, match=r"for good: me@example\.com"):
        dev.main(["bootstrap"])


def test_bootstrap_pushes_with_ghs_login(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pushing to the repo it just made needs no credential helper of the owner's over https, and
    one they have is neither asked nor given gh's token. Real git, with the push's own options, and
    a stand-in for gh."""
    root, host = fresh_copy
    assert dev.main(["bootstrap"]) == 0
    push = next(c for c in host.calls if "push" in c)
    config = (root / ".git" / "config").read_text()
    assert "credential" not in config
    gh = root.parent / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(
        '#!/bin/sh\n[ "$*" = "auth git-credential get" ] || exit 0\n'
        "echo username=octo-cat\necho password=made-up-token\n"
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")

    def credential(action: str, asked: str) -> str:
        argv = [*push[: push.index("push")], "credential", action]
        done = host.real(argv, cwd=root, input=asked, capture_output=True, text=True, check=True)
        return done.stdout

    github = "protocol=https\nhost=github.com\n\n"
    assert "password=made-up-token\n" in credential("fill", github)
    stored = root.parent / "credentials"
    owners = f"https://me:mine{AT_GITHUB}\nhttps://me:mine@git.example.com\n"
    stored.write_text(owners)
    git(root, "config", "credential.helper", f"store --file={stored}")
    filled = credential("fill", github)
    assert "password=made-up-token\n" in filled
    credential("approve", filled)  # what git does after a push that worked
    assert stored.read_text() == owners
    other = credential("fill", "protocol=https\nhost=git.example.com\n\n")
    assert "password=mine\n" in other
    assert not any("made-up-token" in arg for call in host.calls for arg in call)


def test_bootstrap_pushes_no_tags(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """push.followTags would send annotated tags, each with its tagger's address."""
    root, host = fresh_copy
    commit_as(monkeypatch, NOREPLY, NOREPLY)
    assert dev.main(["bootstrap", "--local", "--public"]) == 0
    git(root, "config", "push.followTags", "true")
    commit_as(monkeypatch, "me@example.com", "me@example.com")
    git(root, "tag", "--annotate", "v0", "-m", "v0")
    assert dev.main(["bootstrap", "--public"]) == 0
    assert git(host.origin, "for-each-ref", "--format=%(refname)").split() == ["refs/heads/main"]


def test_only_a_public_bootstrap_checks_the_email(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    _, host = fresh_copy
    assert dev.main(["bootstrap"]) == 0
    asks = (["git", "var"], ["git", "rev-list"], ["gh", "repo", "view"])
    assert not any(c[: len(ask)] == ask for c in host.calls for ask in asks)


@pytest.mark.parametrize(
    ("email", "safe"),
    [
        (NOREPLY, True),
        ("octo-cat@users.noreply.github.com", True),
        ("49699333+dependabot[bot]@users.noreply.github.com", True),
        ("noreply@github.com", True),
        ("me" + AT_GITHUB, False),
        ("me@example.com", False),
        ("ID+USERNAME@users.noreply.github.com", False),  # the form, pasted as it is
        ("me@users.noreply.github.com.example.com", False),
        ("me@example.com@users.noreply.github.com", False),
        ("octo-cat@" + "users.noreply.g\N{LATIN SMALL LETTER DOTLESS I}thub.com", False),
    ],
)
def test_only_githubs_noreply_addresses_are_safe(dev: ModuleType, email: str, safe: bool) -> None:
    assert (dev.NOREPLY.fullmatch(email) is not None) is safe


# --- bootstrap's CI wait: every run on the first commit ---------------------------------------
# https://github.com/Richard-Lynch/template-core/issues/222

CORE_YML = "name: core\non:\n  pull_request:\n  push:\n    branches: [main]\njobs: {}\n"
PYTHON_YML = "name: python\non:\n  push:\n    branches: [main]\njobs: {}\n"
CACHE_JOB = "core / devcontainer image (cache)"
CHECK_JOB = "core / make check-core (devcontainer)"
# The tail of the failed cache job's log in
# https://github.com/Richard-Lynch/finances/actions/runs/50321100541 (attempt 1).
DENIED = (
    "core / devcontainer image (cache)\tUNKNOWN STEP\t2026-12-18T15:00:52.5Z 05036a4aba11: Pushed\n"
    "core / devcontainer image (cache)\tUNKNOWN STEP\t2026-12-18T15:00:53.1Z error from registry:"
    " denied\n"
    "core / devcontainer image (cache)\tUNKNOWN STEP\t2026-12-18T15:00:53.1Z denied\n"
    "core / devcontainer image (cache)\tUNKNOWN STEP\t2026-12-18T15:00:53.1Z ##[error]Error: push"
    " failed with 1\n"
)
# The same job's build log prints this on success too: on its own it is no denied push.
RC_DENIED = "#34 6.936 invoke-rc.d: policy-rc.d denied execution of start.\n"
# testpypi's log in https://github.com/Richard-Lynch/lazy-mcp/actions/runs/49778737912.
NO_PUBLISHER = (
    "testpypi\tRun pypa/gh-action-pypi-publish\t##[error]Trusted publishing exchange failure: \n"
    "testpypi\tRun pypa/gh-action-pypi-publish\t* `invalid-publisher`: valid token, but no"
    " corresponding publisher (Publisher with matching claims was not found)\n"
)
# testpypi's log in https://github.com/Richard-Lynch/agent-sessions/actions/runs/47512667675.
NO_ARTIFACT = (
    "testpypi\tRun actions/download-artifact\t##[error]Unable to download artifact(s): Artifact"
    " not found for name: dist\n"
)


def workflows(root: Path, **files: str) -> None:
    folder = root / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / f"{name}.yml").write_text(text)


def test_push_workflows_are_those_a_push_to_main_starts(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    on = "name: {0}\non:\n{1}jobs: {{}}\n"
    workflows(
        tmp_path,
        core=CORE_YML,
        python=PYTHON_YML,
        short="name: 'short' # quoted\non: [push, pull_request]\n",
        nameless="on:\n  push:\n",
        comma='name: "lint, test" # a comma and a comment\non:\n  push:\n',
        hashed="name: issue#3 fix  # a comment\non:\n  push:\n",
        glob=on.format(
            "glob", "  push:\n    branches: # why?\n      - 'release/*'\n      - '**'\n"
        ),
        later=on.format(
            "later", "  push:\n    branches: [main]\n  pull_request:\n    paths: [x/**]\n"
        ),
        drift=on.format("drift", "  schedule:\n    - cron: '17 6 * * 1'\n  workflow_dispatch:\n"),
        docs=on.format("docs", "  push:\n    branches: [main]\n    paths: [docs/**]\n"),
        tags=on.format("tags", "  push:\n    tags: ['v*']\n"),
        other=on.format("other", "  push:\n    branches: [release/*]\n"),
        ignored=on.format("ignored", "  push:\n    branches-ignore: [main]\n"),
        negated=on.format("negated", "  push:\n    branches: ['**', '!main']\n"),
        regained=on.format("regained", "  push:\n    branches: ['**', '!main', 'main']\n"),
        regated=on.format("regated", "  push:\n    branches: [main, '!m*']\n"),
        quoted='name: quoted\n"on": [push]\n',
        quotedblock="name: quotedblock\n'on':\n  \"push\":\n    branches: [main]\n",
        listed="name: listed\non:\n  - pull_request\n  - push\n",
        dispatch="name: dispatch\non:\n  workflow_dispatch: {}\n  push:\n    branches: [main]\n",
        quotecomment="name: 'qc' # it's\non:\n  push:\n",
        spaced="name: spaced\non :\n  push :\n    branches : [main]\n",
        prmap=on.format(
            "prmap", "  pull_request: {branches: [main]}\n  push:\n    branches: [main]\n"
        ),
        runname="name: runname\non:\n  push:\nrun-name: '[built'\n",
        src=on.format("src", "  push:\n    paths: ['src/**']\n"),
        rootmd=on.format("rootmd", "  push:\n    paths: ['*.md']\n"),
        rootpy=on.format("rootpy", "  push:\n    paths: ['*.py']\n"),
        anydepth=on.format("anydepth", "  push:\n    paths: ['**/main.py']\n"),
        srcbutapp=on.format("srcbutapp", "  push:\n    paths: ['src/**', '!src/app/**']\n"),
        notdocs=on.format("notdocs", "  push:\n    paths-ignore: ['docs/**']\n"),
        allignored=on.format("allignored", "  push:\n    paths-ignore: ['**']\n"),
    )
    want = {"core", "python", "short", ".github/workflows/nameless.yml", "glob", "later"}
    want |= {"regained", "quoted", "quotedblock"}
    want |= {"lint, test", "issue#3 fix", "listed", "dispatch", "prmap", "spaced", "qc", "runname"}
    want |= {"src", "rootmd", "anydepth", "notdocs"}
    assert dev.push_workflows(["README.md", "src/app/main.py"]) == Counter(want)


def test_pushed_files_are_those_the_commit_changed_against_its_first_parent(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first commit pushes every file; a later one or a merge only what it changed."""
    monkeypatch.setattr(dev, "ROOT", tmp_path)

    def commit(*files: str) -> str:
        for f in files:
            (tmp_path / f).write_text(f)
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "--quiet", "-m", "x")
        return git(tmp_path, "rev-parse", "HEAD").strip()

    git(tmp_path, "init", "--quiet", "-b", "main")
    root = commit("a.md", "b.py")
    later = commit("c.py")
    git(tmp_path, "checkout", "--quiet", "-b", "side", root)
    commit("side.py")
    git(tmp_path, "checkout", "--quiet", "main")
    git(tmp_path, "merge", "--quiet", "--no-ff", "-m", "m", "side")
    merge = git(tmp_path, "rev-parse", "HEAD").strip()
    assert dev.pushed_files(root) == ["a.md", "b.py"]
    assert dev.pushed_files(later) == ["c.py"]
    assert dev.pushed_files(merge) == ["side.py"]


def test_push_workflows_counts_workflows_that_share_a_name(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    workflows(tmp_path, core=CORE_YML, again=CORE_YML, python=PYTHON_YML)
    assert dev.push_workflows(["README.md"]) == Counter({"core": 2, "python": 1})


def test_bootstrap_waits_for_each_workflow_that_shares_a_name(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two workflows named core: one green core run does not stand for both."""
    monkeypatch.setattr(dev, "CI_APPEAR_TIMEOUT_S", 0)
    root, host = fresh_copy
    workflows(root, core=CORE_YML, again=CORE_YML)
    host.ci = FakeCI({1: [ci_run(1, "core")]})
    with pytest.raises(dev.DevError, match=r"no CI run started .*: core$"):
        dev.main(["bootstrap"])


@pytest.mark.parametrize("failing_first", [True, False], ids=["fails-first", "fails-last"])
def test_bootstrap_is_not_green_when_any_run_fails(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], failing_first: bool
) -> None:
    """Two workflows with opposite outcomes, in either completion order: never green."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, python=PYTHON_YML)
    going = {"status": "in_progress", "jobs": []}
    core = [ci_run(1, "core", "failure")]
    python = [ci_run(2, "python")]
    later = python if failing_first else core
    later.insert(0, ci_run(later[0]["databaseId"], later[0]["workflowName"], "", **going))
    host.ci = FakeCI({1: core, 2: python})
    with pytest.raises(dev.DevError, match=r"not green .*core failure: .*/runs/1$"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == []


@pytest.mark.parametrize(
    "text",
    [
        "name: flow\non: {push: {branches: [main]}}\n",
        "name: flow\non:\n  push: {tags: ['v*']}\n",
        "name: flow\non:\n  push:\n    branches: [\n      main,\n    ]\n",
        "name: flow\non:\n  push:\n    paths: ['src/[ab].py']\n",
        "name: flow\non:\n  push:\n    paths-ignore:\n      - 'docs/[!x]*'\n",
        "name: flow\non:\n  push:\n    paths: ['src/a+.py']\n",
        "name: flow\non:\n  push:\n    branches: ['mai+n']\n",
        "name: flow\non:\n  push:\n    branches-ignore: ['ma+in']\n",
        "name: flow\non:\n  push:\n    paths: ['src/app/m?in.py']\n",
        "name: flow\non:\n  push:\n    branches: ['mai?n']\n",
        "name: flow\non:\n  push:\n    branches:\n      [main]\n",
        "name: flow\non:\n  push:\n    - main\n",
        "name: flow\non:\n  pull_request:\n    branches: &b [main]\n  push:\n    branches: *b\n",
        "name: flow\non:\n  push:\n    branches: [dev, *b]\n",
        "name: flow\non:\n  push:\n    branches:\n      - *b\n",
        "name: flow\non:\n  push:\n    paths: ['src/a,b.py']\n",
        "name: flow\non:\n  push:\n    branches: ['it''s']\n",
        "name: flow\non:\n  push:\n    branches: [!main]\n",
        "name: flow\non:\n  push:\n    branches: main, dev\n",
        "name: flow\non:\n  ? push\n",
        "name: flow\n? on\n: push\n",
        'name: "say \\"hi\\""\non:\n  push:\n',
    ],
    ids=[
        "on-mapping",
        "push-mapping",
        "multi-line-list",
        "path-class",
        "ignored-path-class",
        "path-plus",
        "branch-plus",
        "ignored-branch-plus",
        "path-question",
        "branch-question",
        "list-below-key",
        "item-without-key",
        "anchor",
        "alias-in-list",
        "alias-item",
        "quoted-comma",
        "quote-escape",
        "tag",
        "plain-comma",
        "complex-event-key",
        "complex-top-key",
        "name-escape",
    ],
)
def test_push_workflows_refuses_a_trigger_it_cannot_read(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    """A trigger syntax the stdlib reader does not parse fails; it never drops the workflow."""
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    workflows(tmp_path, flow=text)
    with pytest.raises(dev.DevError, match=r"^\.github/workflows/flow\.yml: bootstrap can't read"):
        dev.push_workflows(["README.md"])


def test_bootstrap_waits_for_a_path_filtered_run_the_first_commit_starts(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """Every file is new in the first commit: a path filter that matches one is a run to wait for,
    even when it starts after the other runs finished."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, paths="name: paths\non:\n  push:\n    paths: ['**']\n")
    views = {1: [ci_run(1, "core")], 2: [ci_run(2, "paths", "failure")]}
    host.ci = FakeCI(views, late={2: 4})
    with pytest.raises(dev.DevError, match=r"not green .*paths failure: .*/runs/2$"):
        dev.main(["bootstrap"])


def test_bootstrap_reads_every_run_past_gh_default_page(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """gh lists 20 runs by default: an older red run past them still fails bootstrap."""
    root, host = fresh_copy
    names = [f"w{i:02}" for i in range(1, 23)]
    workflows(root, **{n: f"name: {n}\non:\n  push:\n" for n in names})
    views = {i: [ci_run(i, n, "failure" if i == 1 else "success")] for i, n in enumerate(names, 1)}
    host.ci = FakeCI(views)
    with pytest.raises(dev.DevError, match=r"not green .*: w01 failure: .*/runs/1$"):
        dev.main(["bootstrap"])


def test_bootstrap_waits_for_every_expected_workflow(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A green run does not stand in for a workflow whose run never started."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, python=PYTHON_YML)
    monkeypatch.setattr(dev, "CI_APPEAR_TIMEOUT_S", 0)
    host.ci = FakeCI({2: [ci_run(2, "python")]})
    with pytest.raises(dev.DevError, match=r"no CI run started .*: core$"):
        dev.main(["bootstrap"])


def test_bootstrap_does_not_count_a_dispatched_run_as_the_push_run(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `workflow_dispatch` run of `core` on the same commit is not the run the push starts."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, python=PYTHON_YML)
    monkeypatch.setattr(dev, "CI_APPEAR_TIMEOUT_S", 0)
    views = {1: [ci_run(1, "core", event="workflow_dispatch")], 2: [ci_run(2, "python")]}
    host.ci = FakeCI(views)
    with pytest.raises(dev.DevError, match=r"no CI run started .*: core$"):
        dev.main(["bootstrap"])


def test_bootstrap_judges_a_run_that_starts_late(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """A run not in the expected set (a path-filtered workflow) that starts while waiting counts."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    going = ci_run(1, "core", "", status="in_progress", jobs=[])
    host.ci = FakeCI(
        {1: [going, ci_run(1, "core")], 3: [ci_run(3, "docs", "failure")]}, late={3: 2}
    )
    with pytest.raises(dev.DevError, match=r"not green .*docs failure: .*/runs/3$"):
        dev.main(["bootstrap"])


def test_bootstrap_ignores_a_run_on_another_commit(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    monkeypatch.setattr(dev, "CI_APPEAR_TIMEOUT_S", 0)
    host.ci = FakeCI({1: [ci_run(1, "core", sha="0" * 40)]})
    with pytest.raises(dev.DevError, match="no CI run started"):
        dev.main(["bootstrap"])


def test_bootstrap_fails_a_run_that_does_not_finish(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    monkeypatch.setattr(dev, "CI_FINISH_TIMEOUT_S", 0)
    host.ci = FakeCI({1: [ci_run(1, "core", "", status="in_progress", jobs=[])]})
    with pytest.raises(dev.DevError, match=r"did not finish .*core .*/runs/1$"):
        dev.main(["bootstrap"])


def test_bootstrap_rides_out_a_gh_blip(dev: ModuleType, fresh_copy: tuple[Path, FakeHost]) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    host.ci = FakeCI({1: [ci_run(1, "core")]}, blips=dev.CI_GH_TRIES - 1)
    assert dev.main(["bootstrap"]) == 0


RELEASE_YML = "name: release\non:\n  push:\n    branches: [main]\n"
BUILD_JOB = "build / build (devcontainer)"


def release(conclusion: str, publish: str, build: str = "success") -> dict:
    jobs = [{"name": BUILD_JOB, "conclusion": build}, {"name": "testpypi", "conclusion": publish}]
    jobs += [{"name": "pypi", "conclusion": "skipped"}]
    return ci_run(2, "release", conclusion, jobs=jobs)


def test_bootstrap_warns_about_a_first_release_that_fails(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    """A library's release publishes on its first push: until PyPI is set up, a named warning."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, release=RELEASE_YML)
    views = {1: [ci_run(1, "core")], 2: [release("failure", "failure")]}
    host.ci = FakeCI(views, logs={2: NO_PUBLISHER})
    assert dev.main(["bootstrap"]) == 0
    err = capsys.readouterr().err
    assert "done: CI passed (core) with warnings:" in err
    assert "CI is green" not in err
    assert re.search(r"warning: release failure: \S+/runs/2: .*trusted publishers", err)


@pytest.mark.parametrize("log", [NO_ARTIFACT, ""], ids=["artifact-missing", "no-log"])
def test_bootstrap_fails_a_publish_that_failed_for_another_reason(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], log: str
) -> None:
    """Only PyPI refusing an unknown publisher is a warning; any other publish failure fails."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, release=RELEASE_YML)
    views = {1: [ci_run(1, "core")], 2: [release("failure", "failure")]}
    host.ci = FakeCI(views, logs={2: log})
    with pytest.raises(dev.DevError, match=r"not green .*release failure: .*/runs/2$"):
        dev.main(["bootstrap"])


@pytest.mark.parametrize(
    ("conclusion", "publish", "build"),
    [
        ("failure", "skipped", "failure"),  # the build failed: nothing was published
        ("failure", "failure", "failure"),
        ("failure", "timed_out", "success"),
        ("cancelled", "cancelled", "success"),
        ("timed_out", "success", "timed_out"),
    ],
    ids=["build-failed", "build-and-publish-failed", "publish-timed-out", "cancelled", "timed-out"],
)
def test_bootstrap_fails_a_release_that_failed_before_publishing(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], conclusion: str, publish: str, build: str
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML, release=RELEASE_YML)
    host.ci = FakeCI({1: [ci_run(1, "core")], 2: [release(conclusion, publish, build)]})
    with pytest.raises(dev.DevError, match=rf"not green .*release {conclusion}: .*/runs/2$"):
        dev.main(["bootstrap"])


def denied_core(**kw: object) -> dict:
    jobs = [
        {"name": CACHE_JOB, "conclusion": "failure"},
        {"name": CHECK_JOB, "conclusion": "success"},
    ]
    return ci_run(1, "core", "failure", jobs=jobs, **kw)


def test_bootstrap_reruns_a_denied_image_cache_push_once(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """The cache job alone failed, its log says denied: rerun it, and the new attempt decides."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, python=PYTHON_YML)
    # Listed on discovery and when finished; then GitHub still shows attempt 1 after the rerun
    # request, then attempt 2 running, then attempt 2 done.
    queue = [denied_core(), denied_core(), denied_core(), denied_core()]
    queue += [ci_run(1, "core", attempt=2, status="in_progress"), ci_run(1, "core", attempt=2)]
    views = {1: queue, 2: [ci_run(2, "python")]}
    host.ci = FakeCI(views, logs={1: DENIED})
    assert dev.main(["bootstrap"]) == 0
    assert host.ci.reruns == ["1"]
    assert not host.ci.views[1][1:]  # every state was listed: bootstrap waited for attempt 2
    assert ["gh", "run", "rerun", "1", "--failed"] in host.calls


def test_bootstrap_rides_out_a_blip_reading_the_denied_log(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    views = {1: [denied_core(), denied_core(), ci_run(1, "core", attempt=2)]}
    host.ci = FakeCI(views, logs={1: DENIED})
    host.ci.log_blips = dev.CI_GH_TRIES - 1
    assert dev.main(["bootstrap"]) == 0
    assert host.ci.reruns == ["1"]


def test_bootstrap_rides_out_cut_off_json_from_gh(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    host.ci = FakeCI({1: [ci_run(1, "core")]})
    host.ci.garbled = dev.CI_GH_TRIES - 1
    assert dev.main(["bootstrap"]) == 0


def test_bootstrap_will_not_judge_ci_by_workflows_the_commit_does_not_have(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """A resumed bootstrap reads the expected workflows from disk: they must be the pushed ones."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML, python=PYTHON_YML)
    host.ci = FakeCI({1: [ci_run(1, "core")], 2: [ci_run(2, "python")]})
    assert dev.main(["bootstrap"]) == 0
    (root / ".github" / "workflows" / "python.yml").write_text("name: python\non: [pull_request]\n")
    with pytest.raises(dev.DevError, match=r"\.github/workflows has changes"):
        dev.main(["bootstrap"])


def test_bootstrap_says_when_it_cannot_read_a_failed_log(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    host.ci = FakeCI({1: [denied_core()]}, logs={1: DENIED})
    host.ci.log_blips = dev.CI_GH_TRIES
    with pytest.raises(dev.DevError, match="core failure"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == []
    assert "could not read the failed log of run 1" in capsys.readouterr().err


def test_bootstrap_fails_when_the_cache_rerun_fails_again(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    views = {1: [denied_core(), denied_core(), denied_core(attempt=2)]}
    host.ci = FakeCI(views, logs={1: DENIED})
    with pytest.raises(dev.DevError, match="core failure"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == ["1"]


def test_bootstrap_resumed_never_reruns_a_second_time(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """`make bootstrap` again after a failed rerun: attempt 2 is the result, not a new retry."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    host.ci = FakeCI({1: [denied_core(attempt=2)]}, logs={1: DENIED})
    with pytest.raises(dev.DevError, match="core failure"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == []


def test_bootstrap_reports_a_refused_rerun_as_the_red_run(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    host.ci = FakeCI({1: [denied_core()]}, logs={1: DENIED}, refuse=True)
    with pytest.raises(dev.DevError, match=r"not green .*core failure: .*/runs/1$"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == ["1"]


@pytest.mark.parametrize(
    ("cache", "check", "log"),
    [
        ("failure", "failure", DENIED),  # a failed check beside the denial
        ("failure", "timed_out", DENIED),
        ("failure", "cancelled", DENIED),
        ("timed_out", "success", DENIED),  # the cache job itself timed out
        ("cancelled", "success", DENIED),
        ("failure", "success", "error: failed to solve: process did not complete\n"),  # a build
        ("failure", "success", "RUN chmod +x /x\nchmod: /x: permission denied\n"),
        ("failure", "success", "pull access denied for base, repository does not exist\n"),
        ("failure", "success", DENIED + "ERROR: failed to solve: exit code 1\n"),  # mixed
        ("failure", "success", RC_DENIED + "##[error]Error: push failed with 1\n"),
    ],
    ids=[
        "check-failed",
        "check-timed-out",
        "check-cancelled",
        "cache-timed-out",
        "cache-cancelled",
        "build-failed",
        "build-permission-denied",
        "pull-access-denied",
        "denied-and-build-failed",
        "rc-denied-only",
    ],
)
def test_bootstrap_never_reruns_anything_but_a_denied_cache_push(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost], cache: str, check: str, log: str
) -> None:
    """A cache denial is retried only when every other job passed on its own; nothing else is."""
    root, host = fresh_copy
    workflows(root, core=CORE_YML)
    jobs = [{"name": CACHE_JOB, "conclusion": cache}, {"name": CHECK_JOB, "conclusion": check}]
    host.ci = FakeCI({1: [ci_run(1, "core", "failure", jobs=jobs)]}, logs={1: log})
    with pytest.raises(dev.DevError, match="core failure"):
        dev.main(["bootstrap"])
    assert host.ci.reruns == []


def test_shared_helper_uses_the_pinned_image_and_checkout_arguments(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dockerfile = tmp_path / ".devcontainer" / "Dockerfile"
    dockerfile.parent.mkdir()
    dockerfile.write_text((TEMPLATE / ".devcontainer" / "Dockerfile").read_text())
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(dev, "watched", lambda args, what: calls.append(tuple(args)) or 0)
    dev.make_shared_environment()
    pinned = re.search(r"^FROM (debian:\S+) AS dev$", dockerfile.read_text(), re.MULTILINE)
    assert pinned
    assert calls[0][:6] == (
        "docker",
        "run",
        "--rm",
        "--mount",
        "source=uv-shared,target=/uv",
        pinned[1],
    )
    assert calls[0][-2:] == (dev.project_name(), str(tmp_path))
    assert str(tmp_path) not in calls[0][-4]
    assert 'chmod 0755 /uv/envs "/uv/envs/$1"' in calls[0][-4]
    assert 'chmod 1777 /uv/cache "/uv/envs/$1/venv" "/uv/envs/$1/ansible-venv"' in calls[0][-4]
    dev.remove_shared_environment(dev.project_name())
    assert calls[1][-3] == 'rm -rf -- "/uv/envs/$1"'
    assert calls[1][-1] == dev.project_name()
    monkeypatch.setattr(dev, "project_name", lambda: "../other")
    with pytest.raises(dev.DevError, match="invalid checkout id"):
        dev.remove_shared_environment(dev.project_name())
    dockerfile.write_text("FROM debian:latest AS dev\n")
    monkeypatch.setattr(dev, "project_name", lambda: "safe")
    with pytest.raises(dev.DevError, match="pinned Debian"):
        dev.make_shared_environment()


def test_shared_package_protection_preserves_metadata_and_unshared_files(tmp_path: Path) -> None:
    env = tmp_path / "venv"
    package = env / "site" / "package.py"
    metadata = env / "site" / "example.dist-info" / "RECORD"
    for path in (package, metadata):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content")
        os.link(path, tmp_path / path.name)
    unshared = env / "site" / "local.py"
    unshared.write_text("local")
    protect(env)
    assert package.stat().st_mode & 0o222 == 0
    assert metadata.stat().st_mode & 0o200
    assert unshared.stat().st_mode & 0o200
    protect(env)
    protect(tmp_path / "missing")


def test_old_volumes_are_selected_by_both_compose_labels(
    dev: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    queries: list[tuple[str, ...]] = []
    removed: list[tuple[str, ...]] = []

    def capture(*args: str) -> str:
        queries.append(args)
        return "old-venv" if args[-1].endswith("=venv") else "old-ansible"

    def ask(*args: str) -> subprocess.CompletedProcess[str]:
        removed.append(args)
        return subprocess.CompletedProcess(args, 1, "", "volume is in use")

    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev, "ask", ask)
    dev.old_volumes()
    assert all(f"label=com.docker.compose.project={dev.project_name()}" in q for q in queries)
    assert {q[-1] for q in queries} == {
        "label=com.docker.compose.volume=venv",
        "label=com.docker.compose.volume=ansible-venv",
    }
    assert {r[-1] for r in removed} == {"old-venv", "old-ansible"}
    assert "volume is in use" in capsys.readouterr().err


def test_clean_refuses_removal_when_a_container_remains(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "compose_down", lambda *args, **kwargs: None)
    monkeypatch.setattr(dev, "capture", lambda *args: "container")
    monkeypatch.setattr(
        dev, "remove_shared_environment", lambda *args: pytest.fail("must not remove")
    )
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "outdated", lambda: None)

    # The first ps feeds image inspection, the second finds a remaining container.
    def capture(*args: str) -> str:
        if args[:2] == ("docker", "inspect"):
            return json.dumps([{"Config": {"Image": "image"}}])
        return "container"

    monkeypatch.setattr(dev, "capture", capture)
    with pytest.raises(dev.DevError, match="containers of this project remain"):
        dev.clean()


def test_clean_propagates_shared_helper_failure_after_down(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    events: list[str] = []
    monkeypatch.setattr(dev, "compose_down", lambda *args, **kwargs: events.append("down"))
    monkeypatch.setattr(dev, "capture", lambda *args: "")
    monkeypatch.setattr(dev, "old_volumes", lambda: events.append("old"))
    monkeypatch.setattr(dev, "ask", lambda *args: subprocess.CompletedProcess(args, 0, "", ""))

    monkeypatch.setattr(dev, "helper_image", lambda: "image")

    def failing_helper(argv: list[str], what: str) -> int:
        assert argv[-1] == dev.project_name()
        events.append("helper")
        return 1

    monkeypatch.setattr(dev, "watched", failing_helper)
    with pytest.raises(dev.DevError, match="helper failed"):
        dev.clean()
    assert events == ["down", "old", "helper"]


def test_env_refreshes_before_shared_directories_and_old_volumes(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events = []
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "env_file", lambda **_: "")
    monkeypatch.setattr(dev, "outdated", lambda: "stale")
    monkeypatch.setattr(
        dev, "compose_down", lambda *args, **kwargs: events.append("down stale container")
    )
    monkeypatch.setattr(dev, "capture", lambda *args: events.append("volume") or "")
    monkeypatch.setattr(dev, "make_shared_environment", lambda: events.append("directories"))
    monkeypatch.setattr(dev, "old_volumes", lambda: events.append("old volumes"))
    dev.env()
    assert events[-3:] == ["down stale container", "directories", "old volumes"]
