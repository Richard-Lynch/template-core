"""What `tools/dev.py` does about the idle stop, on a host with a stand-in Docker.

https://github.com/Richard-Lynch/template-core/issues/574

The marker is the file the watcher writes in the container, a moment before it stops the stack. Here
it is a file of the test's, put into the copy of dev.py the host runs.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.kit.host import RUNNING_CLI, RUNNING_DOCKER, Host
from tests.kit.render import commit, git

PREK = '#!/bin/sh\necho "prek $*" >> "$(dirname "$0")/prek.log"\n'
# The container goes as the command is handed over: the CLI fails, and nothing runs. With `began`
# beside it the command had begun: its status file is there, empty.
GONE_CLI = """#!/bin/sh
bin=$(dirname "$0")
echo "devcontainer $*" >> "$bin/log"
case "$1" in
  exec)
    : > "$bin/running"; : > "$bin/listed"
    for arg; do
      case "$arg" in --remote-env=DEV_RUN_STATUS=*)
        [ -e "$bin/began" ] && : > "${arg#*STATUS=}" ;;
      esac
    done
    exit 1 ;;
esac
"""


# Logs, answers `up`, and hands the rest to the CLI that runs commands.
LOGGING_CLI = """#!/bin/sh
bin=$(dirname "$0")
echo "devcontainer $*" >> "$bin/log"
if [ "$1" = up ]; then echo c1 > "$bin/listed"; echo c1 > "$bin/running"; exit 0; fi
exec "$bin/devcontainer-run" "$@"
"""


class Idle(Host):
    """A host whose commands run, and whose marker is a file here."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        self.marker = tmp / "stopping"
        self.limit("IDLE_MARKER", str(self.marker))
        self.program("docker", RUNNING_DOCKER)
        self.program("devcontainer-run", RUNNING_CLI)
        self.program("devcontainer", LOGGING_CLI)
        self.program("prek", PREK)
        self.ran = self.out / "ran"

    def repository(self) -> None:
        """Git hooks that run through dev.py."""
        git(self.out, "init", "--quiet")
        git(self.out, "config", "core.hooksPath", ".githooks")
        git(self.out, "config", "user.name", "t")
        git(self.out, "config", "user.email", "t@example.com")

    def env_line(self) -> str:
        (line,) = (
            line
            for line in (self.out / ".env").read_text().splitlines()
            if line.startswith("IDLE_STOP_MINUTES=")
        )
        return line


@pytest.fixture
def idle(tmp_path: Path) -> Idle:
    return Idle(tmp_path)


@pytest.mark.parametrize("headless", [True, False], ids=["headless", "typed"])
def test_a_command_is_refused_while_the_stack_stops_and_runs_after(
    idle: Idle, headless: bool
) -> None:
    idle.marker.touch()
    code, stderr, _ = idle.run(
        "python3", "tools/dev.py", "run", "touch", str(idle.ran), headless=headless
    )
    assert code == 75
    assert "dev.py: the devcontainer is just stopping" in stderr
    assert not idle.ran.exists()
    idle.marker.unlink()
    code, stderr, _ = idle.run(
        "python3", "tools/dev.py", "run", "touch", str(idle.ran), headless=headless
    )
    assert code == 0, stderr
    assert idle.ran.exists()


def test_a_git_commit_is_refused_through_the_hook_and_passes_after(idle: Idle) -> None:
    idle.repository()
    head = commit(idle.out)
    argv = ("git", "commit", "--quiet", "--allow-empty", "-m", "x")
    idle.marker.touch()
    code, stderr, _ = idle.run(*argv)
    assert code != 0
    assert "the devcontainer is just stopping" in stderr
    assert git(idle.out, "rev-parse", "HEAD").strip() == head
    assert not (idle.bin / "prek.log").exists()
    idle.marker.unlink()
    code, stderr, _ = idle.run(*argv)
    assert code == 0, stderr
    assert git(idle.out, "rev-parse", "HEAD").strip() != head
    assert "hook-impl" in (idle.bin / "prek.log").read_text()


@pytest.mark.parametrize("began", [False, True], ids=["before", "after it began"])
@pytest.mark.parametrize("headless", [True, False], ids=["headless", "typed"])
def test_a_container_that_goes_before_the_command_is_said_so_when_it_had_not_begun(
    idle: Idle, headless: bool, began: bool
) -> None:
    idle.program("devcontainer", GONE_CLI)
    if began:
        (idle.bin / "began").touch()
    code, stderr, _ = idle.run("python3", "tools/dev.py", "run", "true", headless=headless)
    assert code == 1
    said = "the devcontainer stopped before the command could begin" in stderr
    assert said is (not began and not headless)
    assert "Traceback" not in stderr


@pytest.mark.parametrize("marker", [False, True], ids=["free", "stopping"])
def test_make_up_on_a_running_stack_is_use_and_cannot_report_a_stack_that_is_stopping(
    idle: Idle, marker: bool
) -> None:
    if marker:
        idle.marker.touch()
    code, stderr, asked = idle.run("make", "up", headless=False)
    if marker:
        assert code != 0
        assert "the devcontainer is just stopping" in stderr
    else:
        assert code == 0, stderr
    assert any(a.startswith(("docker exec", "devcontainer exec")) for a in asked)


def test_make_up_on_a_stopped_stack_starts_it_once_and_then_runs_the_command(idle: Idle) -> None:
    # A leftover marker is not what a real start finds: it clears /dev/shm, where it lives.
    idle.container("stopped")
    code, stderr, asked = idle.run("make", "up", headless=False)
    assert code == 0, stderr
    (start,) = (i for i, a in enumerate(asked) if a.startswith("devcontainer up"))
    ran = [i for i, a in enumerate(asked) if a.startswith(("docker exec", "devcontainer exec"))]
    assert ran
    assert ran[0] > start
    assert any(a.endswith(" true") for a in asked[start:])


def test_a_headless_make_up_on_a_running_stack_asks_for_readiness_once(idle: Idle) -> None:
    """`make up` is one `dev.py run true`: asking twice would double a headless caller's 3 s."""

    def asks(*argv: str) -> int:
        _, _, asked = idle.run(*argv, headless=True)
        return len([a for a in asked if a.startswith("docker ps")])

    assert asks("make", "up") == asks("python3", "tools/dev.py", "run", "true")


def test_dev_py_up_alone_on_a_running_stack_runs_nothing_in_the_container(idle: Idle) -> None:
    """The commit hook calls it before every commit: it must not cost one."""
    code, stderr, asked = idle.run("python3", "tools/dev.py", "up", headless=False)
    assert code == 0, stderr
    assert not any(a.startswith(("docker exec", "devcontainer exec")) for a in asked)


def test_the_relay_refuses_while_the_stack_stops(idle: Idle) -> None:
    idle.marker.touch()
    done = subprocess.run(
        ["python3", "tools/dev.py", "relay"],
        cwd=idle.out,
        env=idle.env | {"IN_DEVCONTAINER": "1"},
        input=json.dumps({"start": True}) + "\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    (answer,) = (json.loads(line) for line in done.stdout.splitlines())
    assert "the devcontainer is just stopping" in answer["error"]["message"]


def set_project(host: Idle, value: str) -> None:
    answers = host.out / ".copier-answers.yml"
    kept = re.sub(r"^idle_stop_minutes:.*\n", "", answers.read_text(), flags=re.MULTILINE)
    answers.write_text(f"{kept}idle_stop_minutes: {value}\n")


def set_machine(host: Idle, value: str) -> None:
    gitconfig = Path(host.env["HOME"]) / ".gitconfig"
    git(host.out, "config", "--file", str(gitconfig), "template-core.idleStopMinutes", value)


def set_clone(host: Idle, value: str) -> None:
    git(host.out, "config", "template-core.idleStopMinutes", value)


LEVELS = {"project": set_project, "machine": set_machine, "clone": set_clone}


def test_the_default_lands_in_env(idle: Idle) -> None:
    git(idle.out, "init", "--quiet")
    answers = idle.out / ".copier-answers.yml"
    answers.write_text(
        re.sub(r"^idle_stop_minutes:.*\n", "", answers.read_text(), flags=re.MULTILINE)
    )
    code, stderr, _ = idle.run("python3", "tools/dev.py", "env", headless=False)
    assert code == 0, stderr
    assert idle.env_line() == "IDLE_STOP_MINUTES=60"


@pytest.mark.parametrize(
    ("set_to", "expected"),
    [
        ([("project", "23")], 23),
        ([("machine", "15")], 15),
        ([("clone", "7")], 7),
        ([("project", "23"), ("machine", "15")], 15),
        ([("machine", "15"), ("clone", "7")], 7),
        ([("project", "23"), ("machine", "0")], 0),
        ([("project", "0")], 0),
    ],
    ids=[
        "project",
        "machine",
        "clone",
        "machine over project",
        "clone over machine",
        "0",
        "0 at the project",
    ],
)
def test_each_level_of_the_setting_lands_in_env(
    idle: Idle, set_to: list[tuple[str, str]], expected: int
) -> None:
    git(idle.out, "init", "--quiet")
    for level, value in set_to:
        LEVELS[level](idle, value)
    code, stderr, _ = idle.run("python3", "tools/dev.py", "env", headless=False)
    assert code == 0, stderr
    assert idle.env_line() == f"IDLE_STOP_MINUTES={expected}"


@pytest.mark.parametrize("level", list(LEVELS))
@pytest.mark.parametrize("value", ["-1", "ten", "1000000"])
def test_a_bad_setting_stops_env_naming_it_and_leaves_down_and_clean_alone(
    idle: Idle, level: str, value: str
) -> None:
    git(idle.out, "init", "--quiet")
    LEVELS[level](idle, value)
    code, stderr, _ = idle.run("python3", "tools/dev.py", "env", headless=False)
    assert code != 0
    (line,) = (ln for ln in stderr.splitlines() if ln.startswith("dev.py: "))
    assert repr(value) in line
    assert ("idle_stop_minutes" if level == "project" else "template-core.idleStopMinutes") in line
    assert not (idle.out / ".env").exists()
    for target in ("down",):  # `clean` needs an image to inspect: see test_idle_stop.py
        code, stderr, _ = idle.run("python3", "tools/dev.py", target, headless=False)
        assert code == 0, stderr
        assert "IDLE_STOP_MINUTES=" in (idle.out / ".env").read_text()
