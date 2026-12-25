"""Unit tests for tools/dev.py, the host bootstrap every generated repo copies.

It is a plain (not Jinja) stdlib script, so it is imported straight from template/tools/; each
test points its ROOT at a throwaway checkout. Every other behaviour is devkit-core's `dk`, tested
there.
"""

import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Generator, Sequence
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from tests.kit.render import TEMPLATE, git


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
        return subprocess.CompletedProcess(argv, 0, "", "")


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
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path / ".git")
    monkeypatch.setattr(dev, "capture", docker.capture)
    monkeypatch.setattr(dev.subprocess, "run", docker.run)
    dev.env()
    written = dict(line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines())
    assert written == {
        "COMPOSE_PROJECT_NAME": dev.project_name(),
        "CONFIG_HASH": "fresh",
        "DEV_WORKSPACE": str(tmp_path),
        "DEV_GIT_COMMON": str(tmp_path / ".git"),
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
    present = {"vsc-x-uid", "vsc-x", "f573dc067d97"}  # the last: the smoke image, by id

    def capture(*argv: str) -> str:
        if argv[:2] == ("docker", "images"):
            return "f573dc067d97"
        return docker.capture(*argv)

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(argv, 0 if argv[3] in present else 1, "", "")
        return docker.run(argv, **kwargs)

    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev.subprocess, "run", run)
    dev.clean()
    assert dev.compose("down", "--volumes", "--rmi", "local", "--remove-orphans") in docker.ran
    removed = {argv[-1] for argv in docker.ran if argv[:3] == ["docker", "image", "rm"]}
    assert removed == present
    assert not [argv for argv in docker.ran if argv[:2] == ["docker", "volume"]]


def test_inside_the_devcontainer_commands_run_directly(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IN_DEVCONTAINER", "1")
    monkeypatch.setattr(
        dev, "up", lambda: pytest.fail("must not start a container from inside one")
    )
    assert dev.run(["true"]) == 0
    assert dev.run(["false"]) == 1


@pytest.fixture
def bridged(dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    """The argv ``dev.run`` hands to the devcontainer CLI, as on the host (no container started),
    its exit-status file as ``<status>``. The command "succeeds": the fake writes a 0 there."""
    monkeypatch.delenv("IN_DEVCONTAINER", raising=False)
    for name in dev.GIT_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "cli", lambda: ["devcontainer"])
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    calls: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        prefix = "--remote-env=DEV_RUN_STATUS="
        (status,) = (arg.removeprefix(prefix) for arg in argv if arg.startswith(prefix))
        assert Path(status).parent.parent == tmp_path  # in the git dir: mounted, never tracked
        Path(status).write_text("0\n")
        calls.append([f"{prefix}<status>" if arg.startswith(prefix) else arg for arg in argv])
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dev.subprocess, "run", run)
    return calls


def test_on_the_host_commands_run_in_the_devcontainer(
    dev: ModuleType, bridged: list[list[str]]
) -> None:
    assert dev.run(["make", "check"]) == 0
    assert bridged == [
        [
            "devcontainer",
            "exec",
            "--workspace-folder",
            str(dev.ROOT),
            "--remote-env=DEV_RUN_STATUS=<status>",
            *dev.EXIT_STATUS,
            "make",
            "check",
        ]
    ]


def test_gits_per_invocation_environment_reaches_the_devcontainer(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, bridged: list[list[str]]
) -> None:
    """A hook's GIT_INDEX_FILE (index.lock for `commit -a`) and a worktree's GIT_DIR go along;
    nothing else from the host does."""
    monkeypatch.setenv("GIT_INDEX_FILE", "/repo/.git/index.lock")
    monkeypatch.setenv("GIT_DIR", "/repo/.git/worktrees/wt")
    monkeypatch.setenv("GIT_PREFIX", "")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("HOME", "/host/home")
    assert dev.run(["prek"]) == 0
    assert bridged == [
        [
            "devcontainer",
            "exec",
            "--workspace-folder",
            str(dev.ROOT),
            "--remote-env=GIT_INDEX_FILE=/repo/.git/index.lock",
            "--remote-env=GIT_DIR=/repo/.git/worktrees/wt",
            "--remote-env=GIT_PREFIX=",
            "--remote-env=DEV_RUN_STATUS=<status>",
            *dev.EXIT_STATUS,
            "prek",
        ]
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
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)


@pytest.mark.usefixtures("fake_cli")
def test_a_bridged_command_reports_its_own_exit_status(dev: ModuleType) -> None:
    assert dev.run(["sh", "-c", "exit 3"]) == 3
    assert dev.run(["true"]) == 0
    assert dev.run(["no-such-command-here"]) == 127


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
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("dev-run-")]  # cleaned up


# --- .githooks ------------------------------------------------------------------------------------

FAKE_DEV = "import sys\nfrom pathlib import Path\nprint(Path(__file__).resolve(), *sys.argv[1:])\n"
# pre-push's stdin: one `<local ref> <local sha> <remote ref> <remote sha>` line per ref.
ZERO = "0" * 40
PUSH = f"refs/heads/main {'a' * 40} refs/heads/main {'b' * 40}\n"
DELETE = f"(delete) {ZERO} refs/heads/old {'c' * 40}\n"


@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_a_hook_bridges_into_the_checkout_git_runs_it_in_not_its_own(
    tmp_path: Path, hook: str
) -> None:
    """A shared, absolute core.hooksPath runs one checkout's hook file for every worktree: the
    hook must still run the committing checkout's tools/dev.py (git runs hooks at its top)."""
    worktree = tmp_path / "worktree"
    (worktree / "tools").mkdir(parents=True)
    (worktree / "tools" / "dev.py").write_text(FAKE_DEV)
    script = TEMPLATE / "template" / ".githooks" / hook
    result = subprocess.run(
        [sys.executable, str(script), "origin"],
        cwd=worktree,
        input=PUSH if hook == "pre-push" else "",
        capture_output=True,
        text=True,
        check=True,
    )
    ran, *argv = result.stdout.split()
    assert Path(ran) == (worktree / "tools" / "dev.py").resolve()
    assert argv[:2] == ["run", "prek"]
    assert f"--hook-dir={worktree.resolve() / '.githooks'}" in argv
    assert f"--hook-type={hook}" in argv
    assert argv[-2:] == ["--", "origin"]


@pytest.mark.parametrize("refs", [DELETE, DELETE * 2, ""])
def test_a_delete_only_push_never_starts_the_devcontainer(tmp_path: Path, refs: str) -> None:
    """#62: `git push --delete` pushes nothing to check: pre-push must not bridge (dev.py up)."""
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "dev.py").write_text("import sys\nsys.exit('bridged')\n")
    result = subprocess.run(
        [sys.executable, str(TEMPLATE / "template" / ".githooks" / "pre-push"), "origin"],
        cwd=tmp_path,
        input=refs,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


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
dev.git_common_dir = lambda: dev.ROOT
try:
    sys.exit(dev.main(sys.argv[1:]))
except dev.DevError as error:
    sys.exit(f"dev.py: {{error}}")
"""
# prek in the "devcontainer": echoes the hook's stdin (pre-push's refs) and fails.
FAKE_PREK = "#!/bin/sh\ncat\nexit 5\n"


@pytest.mark.parametrize(
    ("hook", "refs"),
    [("pre-commit", None), ("pre-push", PUSH), ("pre-push", DELETE + PUSH)],
    ids=["pre-commit", "pre-push", "pre-push-mixed"],
)
@pytest.mark.parametrize("mode", ["", "cut"])
def test_a_hook_fails_when_its_bridged_status_is_lost(
    tmp_path: Path, hook: str, refs: str | None, mode: str
) -> None:
    """#50: git hands pre-commit /dev/null and pre-push its refs, then EOF; through socat the
    stream is cut and `devcontainer exec` exits 0. The hook must fail, not pass unchecked; and when
    the stream is whole, prek's own status and pre-push's refs go through. A push that deletes a
    ref and updates another still bridges (#62)."""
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
    env |= {"FAKE_CLI_MODE": mode, "PATH": f"{bin_dir}:{env['PATH']}"}
    result = subprocess.run(
        [sys.executable, str(TEMPLATE / "template" / ".githooks" / hook), "origin"],
        cwd=checkout,
        input=refs,
        stdin=None if refs else subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if mode == "cut":
        assert result.returncode != 0
        assert "never reported its exit status" in result.stderr
    else:
        assert result.returncode == 5, result.stderr
        assert result.stdout == (refs or "")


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

    @contextlib.contextmanager
    def popen(self, argv: list[str], *, env: dict[str, str], **_: object) -> Generator[MagicMock]:
        assert "ls-remote" in argv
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
    ["mcp"],
    ["bootstrap", "--local"],
]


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
    assert capsys.readouterr().out == ""  # stdout is the command's (`mcp`: the protocol's)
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


class FakeHost:
    """git runs for real in the copy; GitHub (gh) and `dk repo apply` are recorded and faked."""

    def __init__(self, origin: Path) -> None:
        self.origin = origin
        self.calls: list[list[str]] = []
        self.real = subprocess.run

    def __call__(self, argv: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        self.calls.append(argv)
        if argv[0] == "git":
            cwd = str(kwargs["cwd"])  # dev.py reads only git's returncode and its captured text
            return self.real(argv, cwd=cwd, capture_output=True, text=True, check=False)
        if argv[:3] == ["gh", "repo", "create"]:
            cwd = str(kwargs["cwd"])
            self.real(["git", "init", "--quiet", "--bare", str(self.origin)], check=True)
            self.real(["git", "remote", "add", "origin", str(self.origin)], cwd=cwd, check=True)
            self.real(["git", "push", "--quiet", "origin", "HEAD"], cwd=cwd, check=True)
        stdout = '[{"databaseId": 7}]' if argv[:3] == ["gh", "run", "list"] else ""
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    def ran(self) -> list[list[str]]:
        """The calls that act (not git's own queries)."""
        quiet = {"rev-parse", "remote"}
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
    monkeypatch.setattr(dev, "ROOT", root)
    monkeypatch.setattr(dev, "up", lambda: None)
    host = FakeHost(tmp_path / "origin.git")
    monkeypatch.setattr(dev.subprocess, "run", host)
    return root, host


def test_bootstrap_takes_a_fresh_copy_to_green_ci(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    root, host = fresh_copy
    assert dev.main(["bootstrap"]) == 0
    dev_py = str((TEMPLATE / "template" / "tools" / "dev.py").resolve())
    assert host.ran() == [
        ["git", "init", "--quiet", "--initial-branch=main"],
        ["git", "add", "--all"],
        ["git", "commit", "--quiet", "--message", "chore: generate from template-core"],
        ["gh", "repo", "create", "my-svc", "--private", "--source", ".", "--push"],
        [sys.executable, dev_py, "dk", "repo", "apply"],
        [
            "gh",
            "run",
            "list",
            "--commit",
            git(root, "rev-parse", "HEAD").strip(),
            "--json",
            "databaseId",
        ],
        ["gh", "run", "watch", "7", "--exit-status"],
    ]
    assert git(root, "status", "--porcelain") == ""


def test_bootstrap_skips_the_steps_already_done(
    dev: ModuleType, fresh_copy: tuple[Path, FakeHost]
) -> None:
    """Resumable: a local bootstrap, then a public one, re-runs nothing that is done."""
    root, host = fresh_copy
    assert dev.main(["bootstrap", "--local"]) == 0
    assert not any(c[0] == "gh" for c in host.calls)
    host.calls.clear()
    assert dev.main(["bootstrap", "--public"]) == 0
    acted = [c[:3] for c in host.ran()]
    assert ["git", "init", "--quiet"] not in acted
    assert ["git", "commit", "--quiet"] not in acted
    assert ["gh", "repo", "create", "my-svc", "--public", "--source", ".", "--push"] in host.ran()
    host.calls.clear()
    assert dev.main(["bootstrap"]) == 0  # all done: push (a no-op), apply, CI
    assert not any(c[:3] == ["gh", "repo", "create"] for c in host.calls)
    assert git(root, "log", "--oneline").count("\n") == 1


def test_bootstrap_refuses_an_unknown_option(dev: ModuleType) -> None:
    with pytest.raises(dev.DevError, match="unknown option"):
        dev.bootstrap(["--everyone"])
