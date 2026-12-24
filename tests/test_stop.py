"""Stopping a host command stops what it started in the devcontainer.

https://github.com/Richard-Lynch/template-core/issues/282. A rendered repo, the real `make`,
`tools/dev.py` and git hooks. The stand-ins do what matters about the real ones: the devcontainer
CLI runs the command in a session of its own and leaves it running when it is signalled itself, and
`docker exec` runs here. The real devcontainer is tests/test_e2e.py's.
"""

import contextlib
import importlib.util
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tests.kit import docker
from tests.kit.host import FAKE_OP, RUNNING_CLI, RUNNING_DOCKER, Host
from tests.kit.render import TEMPLATE, commit, git

pytestmark = pytest.mark.skipif(
    not Path("/proc").is_dir(), reason="dev.py's part in the container reads Linux's /proc"
)
DEADLINE_S = 60

# A server: it runs until it is told to end, and so does its child, in a session of its own, and
# that one's child, which has no environment. Each notes its start and every signal it gets. With
# a file `stubborn` beside it, signals don't end it. As `uv run fastmcp` it is the MCP bridge.
SERVER = f"""#!{sys.executable}
import os, signal, subprocess, sys, time
from pathlib import Path

def note(what):
    with Path(__file__).with_name("log.txt").open("a") as log:
        log.write(f"{{os.getpid()}} {{what}}\\n")

def told(signum, _):
    note(signum)
    if not Path(__file__).with_name("stubborn").exists():
        os._exit(0)

if "fastmcp" in sys.argv:
    sys.exit()
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
    signal.signal(number, told)
generation = int(sys.argv[2]) if sys.argv[1:2] == ["generation"] else 1
if generation < 3:
    again = [sys.executable, __file__, "generation", str(generation + 1)]
    env = None if generation == 1 else {{}}
    subprocess.Popen(again, env=env, start_new_session=True)
note("start")
while True:
    time.sleep(1)
"""
FAMILY = 3
# The app is healthy once a server runs. A `sick` one never is, and says so, but for the first time,
# only when all three processes run: a start fails then, however long they took.
CURL = f"""#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -e sick ] || {{ [ -s log.txt ]; exit; }}
[ -e asked ] || {{ touch asked; exit 1; }}
for _ in $(seq 1200); do
    [ "$(grep -c start log.txt 2>/dev/null)" = {FAMILY} ] && break
    sleep 0.05
done
exit 1
"""
NEEDS_A_KEY = "SECRET_API_KEY := op://vault/item/field\nSECRETS_FOR_long := API_KEY\n"
PROJECT_MK = "ifeq ($(IN_DEVCONTAINER),1)\n.PHONY: long\nlong: ## run a server\n\t@server\nendif\n"


def until(done: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + DEADLINE_S
    while not done():
        assert time.monotonic() < deadline, f"not in {DEADLINE_S}s: {what}"
        time.sleep(0.02)


def alive(pids: set[int]) -> set[int]:
    """Those still running: one that has ended has no command line, or is gone."""
    running = set()
    for pid in pids:
        try:
            if Path(f"/proc/{pid}/cmdline").read_bytes():
                running.add(pid)
        except OSError:
            continue
    return running


class Bridge(Host):
    """A host whose commands really run, in the "container"."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        scripts = {"docker": RUNNING_DOCKER, "devcontainer": RUNNING_CLI, "curl": CURL}
        for name, script in (scripts | dict.fromkeys(("server", "uv", "prek"), SERVER)).items():
            self.program(name, script)
        (self.out / "project.mk").write_text(PROJECT_MK)
        self.stderr = tmp / "stderr.txt"
        self.processes: list[subprocess.Popen[bytes]] = []

    def notes(self) -> list[list[str]]:
        log = self.bin / "log.txt"
        lines = log.read_text().splitlines(keepends=True) if log.is_file() else []
        return [line.split() for line in lines if line.endswith("\n")]

    def servers(self) -> set[int]:
        """Every server process there ever was."""
        return {int(pid) for pid, what in self.notes() if what == "start"}

    def assert_told(self, pids: set[int], *signals: int) -> None:
        """Each of ``pids`` got these signals and no other."""
        got: dict[int, set[int]] = {pid: set() for pid in pids}
        for pid, what in self.notes():
            if int(pid) in pids and what != "start":
                got[int(pid)].add(int(what))
        assert got == {pid: set(signals) for pid in pids}

    def begin(self, *argv: str) -> subprocess.Popen[bytes]:
        with self.stderr.open("ab") as stderr:
            process = subprocess.Popen(
                argv,
                cwd=self.out,
                env=self.env,
                stdin=subprocess.DEVNULL,
                stdout=stderr,
                stderr=stderr,
                start_new_session=True,
            )
        self.processes.append(process)
        return process

    def serve(self, *argv: str) -> tuple[subprocess.Popen[bytes], set[int]]:
        """Start ``argv``, which runs a server; the servers it started, once all three run."""
        before = self.servers()
        process = self.begin(*argv)
        until(lambda: len(self.servers() - before) == FAMILY, f"{argv} runs a server")
        return process, self.servers() - before

    def end(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(DEADLINE_S)
        for pid in alive(self.servers()):
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):  # ended just now
                if (
                    str(self.bin).encode() in Path(f"/proc/{pid}/cmdline").read_bytes()
                ):  # not reused
                    os.kill(pid, signal.SIGKILL)


@pytest.fixture
def bridge(tmp_path: Path) -> Iterator[Bridge]:
    made = Bridge(tmp_path)
    yield made
    made.end()


@pytest.mark.parametrize(
    ("send", "signum"),
    [
        (os.killpg, signal.SIGINT),  # Ctrl-C
        (os.kill, signal.SIGTERM),  # `kill`: make alone gets it
        (os.killpg, signal.SIGTERM),  # `timeout`
        (os.killpg, signal.SIGHUP),  # a closed terminal
        (os.killpg, signal.SIGQUIT),
    ],
    ids=["ctrl-c", "term", "term-group", "hangup", "quit"],
)
def test_a_stopped_target_stops_all_it_started_and_nothing_else(
    bridge: Bridge, send: Callable[[int, int], None], signum: signal.Signals
) -> None:
    """Asked with the same signal, and ended by the time that make returns."""
    other, others = bridge.serve("make", "long")
    process, servers = bridge.serve("make", "long")
    send(process.pid, signum)
    code = process.wait(DEADLINE_S)
    assert alive(servers) == set()
    # make turns a SIGQUIT into a failure of its own, to dump no core.
    assert code == -signum or (signum == signal.SIGQUIT and code > 0)
    bridge.assert_told(servers, signum)
    assert "Traceback" not in bridge.stderr.read_text()
    assert "may still run" not in bridge.stderr.read_text()
    assert alive(others) == others
    bridge.assert_told(others)
    assert other.poll() is None
    assert len(list(bridge.out.glob("dev-run-*"))) == 1  # the other's


def test_a_stopped_make_run_stops_its_command(bridge: Bridge) -> None:
    process, servers = bridge.serve("make", "run", "ARGS=server | cat")
    os.kill(process.pid, signal.SIGTERM)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive(servers) == set()


def test_a_stopped_target_with_a_secret_stops_all_it_started(bridge: Bridge) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/221: what hands the secret over is in
    nobody's way, during the run or after it."""
    (bridge.out / "project.mk").write_text(NEEDS_A_KEY + PROJECT_MK)
    bridge.program("op", FAKE_OP)
    bridge.env.pop("CI", None)
    process, servers = bridge.serve("make", "long")
    assert " send\n" in (bridge.bin / "log").read_text()  # handed over, by `docker exec`
    os.kill(process.pid, signal.SIGTERM)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive(servers) == set()
    bridge.assert_told(servers, signal.SIGTERM)
    assert "Traceback" not in bridge.stderr.read_text()


def test_a_target_stopped_while_1password_asks_starts_nothing(bridge: Bridge) -> None:
    (bridge.out / "project.mk").write_text(NEEDS_A_KEY + PROJECT_MK)
    bridge.program("op", FAKE_OP)
    bridge.env.pop("CI", None)
    (bridge.bin / "op-says-nothing").touch()
    process = bridge.begin("make", "long")
    until((bridge.bin / "op.pid").is_file, "op is asked")
    until(lambda: (bridge.bin / "op.pid").read_text().endswith("\n"), "op has its id written")
    asking = int((bridge.bin / "op.pid").read_text())
    os.killpg(process.pid, signal.SIGTERM)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive({asking}) == set()
    assert bridge.servers() == set()
    assert "Traceback" not in bridge.stderr.read_text()


def test_what_ignores_the_signal_is_killed_after_a_bounded_wait(bridge: Bridge) -> None:
    bridge.limit("STOP_GRACE_S", 1)
    (bridge.bin / "stubborn").touch()
    process, servers = bridge.serve("make", "long")
    os.kill(process.pid, signal.SIGTERM)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive(servers) == set()
    bridge.assert_told(servers, signal.SIGTERM)


def test_a_signal_the_caller_ignores_stops_nothing(bridge: Bridge) -> None:
    """nohup: the SIGHUP goes unheard, the SIGTERM after it doesn't."""
    process, servers = bridge.serve("nohup", "make", "long")
    os.killpg(process.pid, signal.SIGHUP)
    os.killpg(process.pid, signal.SIGTERM)
    process.wait(DEADLINE_S)
    bridge.assert_told(servers, signal.SIGTERM)


def test_a_command_whose_client_was_killed_is_stopped(bridge: Bridge) -> None:
    process, servers = bridge.serve("make", "long")
    os.kill(int((bridge.bin / "cli.pid").read_text()), signal.SIGKILL)
    assert process.wait(DEADLINE_S) > 0
    assert alive(servers) == set()


def test_a_signal_while_a_lost_command_is_being_stopped_still_stops_it(bridge: Bridge) -> None:
    """The Ctrl-C reaches the stop that is under way too, and ends that."""
    bridge.limit("STOP_GRACE_S", 5)
    (bridge.bin / "stubborn").touch()
    process, servers = bridge.serve("make", "long")
    os.kill(int((bridge.bin / "cli.pid").read_text()), signal.SIGKILL)
    until(lambda: any(what == "15" for _, what in bridge.notes()), "the stop has begun")
    os.killpg(process.pid, signal.SIGINT)
    process.wait(DEADLINE_S)
    assert alive(servers) == set()


# dev.py, signalled at the one moment that nothing outside it can hit: the devcontainer CLI has
# been started and Popen hasn't returned yet. The command runs by then.
SIGNALLED_IN_POPEN = """
import os, runpy, signal, subprocess, sys, time
from pathlib import Path
start, log = subprocess.Popen, Path(sys.argv.pop(1))
def popen(argv, **options):
    process = start(argv, **options)
    if argv[-1] == "server":
        while not log.is_file() or log.read_text().count("start") < 3:
            time.sleep(0.02)
        os.kill(os.getpid(), signal.SIGTERM)
    return process
subprocess.Popen = popen
sys.argv = ["tools/dev.py", "run", "server"]
runpy.run_path("tools/dev.py", run_name="__main__")
"""


def test_a_signal_while_the_client_is_being_started_stops_the_command(bridge: Bridge) -> None:
    log = str(bridge.bin / "log.txt")
    process, servers = bridge.serve(sys.executable, "-c", SIGNALLED_IN_POPEN, log)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive(servers) == set()
    bridge.assert_told(servers, signal.SIGTERM)


def test_a_process_of_another_user_is_reported(bridge: Bridge) -> None:
    """Root's, which ignores the signal that sudo passes on: its environment can't be read and it
    can't be signalled. It was found as sudo's child, and sudo is killed: from then on only its id
    and start time tell. It ends by itself, once told by a file or after 100 seconds."""
    sudo = subprocess.run(["sh", "-c", "sudo -n true"], check=False, timeout=DEADLINE_S)
    assert sudo.returncode == 0, "this test needs passwordless sudo, as the devcontainer has"
    bridge.limit("STOP_GRACE_S", 1)
    pid_file, end = bridge.out.parent / "root.pid", bridge.out.parent / "end"
    wait = f"for _ in $(seq 1000); do [ -e {end} ] && exit; sleep 0.1; done"
    script = f"trap '' TERM; echo $$ > {pid_file}; {wait}"
    try:
        process = bridge.begin("python3", "tools/dev.py", "run", "sudo", "-n", "sh", "-c", script)
        until(lambda: pid_file.is_file() and pid_file.read_text().endswith("\n"), "root's runs")
        root = int(pid_file.read_text())
        os.kill(process.pid, signal.SIGTERM)
        assert process.wait(DEADLINE_S) == -signal.SIGTERM
        assert alive({root}) == {root}
        said = bridge.stderr.read_text()
        assert "may still run in the devcontainer (" in said
        assert "don't end" in said
    finally:
        end.touch()


def test_a_reused_id_is_not_signalled(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The process that was found has ended since, and another one has its id."""
    path = TEMPLATE / "template" / "tools" / "dev.py"
    spec = importlib.util.spec_from_file_location("dev", path)
    assert spec is not None
    assert spec.loader is not None
    dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev)
    with subprocess.Popen(["sleep", "100"]) as other:
        started = int(Path(f"/proc/{other.pid}/stat").read_text().rpartition(")")[2].split()[19])
        found = iter([{other.pid: started - 1}])
        monkeypatch.setattr(dev, "processes", lambda *_: next(found, {}))
        try:
            assert dev.stop_here(str(tmp_path / "gone" / "status"), signal.SIGTERM) == 0
            with pytest.raises(subprocess.TimeoutExpired):
                other.wait(1)
        finally:
            other.kill()


def test_a_command_that_cannot_be_stopped_is_reported(bridge: Bridge) -> None:
    process, servers = bridge.serve("make", "long")
    (bridge.bin / "down").touch()  # Docker is gone
    os.killpg(process.pid, signal.SIGTERM)
    process.wait(DEADLINE_S)
    said = bridge.stderr.read_text()
    assert "may still run in the devcontainer (docker ps " in said
    assert "`make down` stops it" in said
    assert alive(servers) == servers


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("command", ["commit", "push"])
def test_a_stopped_commit_or_push_is_refused_and_stops_its_checks(
    bridge: Bridge, command: str, signum: signal.Signals
) -> None:
    out, remote = bridge.out, bridge.out.parent / "remote.git"
    head = commit(out)
    git(out, "init", "--quiet", "--bare", str(remote))
    git(out, "config", "core.hooksPath", ".githooks")
    git(out, "config", "user.name", "t")
    git(out, "config", "user.email", "t@example.com")
    argv = {
        "commit": ("git", "commit", "--quiet", "--allow-empty", "-m", "x"),
        "push": ("git", "push", "--quiet", str(remote), "HEAD:refs/heads/main"),
    }[command]
    process, checks = bridge.serve(*argv)
    os.killpg(process.pid, signum)
    assert process.wait(DEADLINE_S) != 0
    until(lambda: not alive(checks), "the checks have ended")  # git may not wait for its hook
    bridge.assert_told(checks, signum)
    assert git(out, "rev-parse", "HEAD").strip() == head
    assert git(remote, "for-each-ref") == ""


MCP = ("python3", "tools/dev.py", "mcp")


def test_a_failed_mcp_start_leaves_nothing_running(bridge: Bridge) -> None:
    bridge.limit("MCP_START_TIMEOUT_S", 0)
    (bridge.bin / "sick").touch()
    process, servers = bridge.serve(*MCP)
    assert process.wait(DEADLINE_S) == 1
    assert "dev server not healthy after 0s" in bridge.stderr.read_text()
    assert alive(servers) == set()


def test_a_signal_while_a_failed_mcp_start_is_being_stopped_still_stops_it(bridge: Bridge) -> None:
    bridge.limit("MCP_START_TIMEOUT_S", 0)
    bridge.limit("STOP_GRACE_S", 5)
    (bridge.bin / "sick").touch()
    (bridge.bin / "stubborn").touch()
    process, servers = bridge.serve(*MCP)
    until(lambda: any(what == "15" for _, what in bridge.notes()), "the stop has begun")
    os.killpg(process.pid, signal.SIGINT)
    assert process.wait(DEADLINE_S) == -signal.SIGINT
    assert alive(servers) == set()


def test_an_interrupted_mcp_start_leaves_nothing_running(bridge: Bridge) -> None:
    (bridge.bin / "sick").touch()
    process, servers = bridge.serve(*MCP)
    os.kill(process.pid, signal.SIGTERM)
    assert process.wait(DEADLINE_S) == -signal.SIGTERM
    assert alive(servers) == set()


def test_an_mcp_server_that_started_or_was_found_runs_on(bridge: Bridge) -> None:
    process, servers = bridge.serve(*MCP)
    assert process.wait(DEADLINE_S) == 0
    assert bridge.begin(*MCP).wait(DEADLINE_S) == 0
    assert bridge.servers() == servers
    assert alive(servers) == servers
    bridge.assert_told(servers)


def test_an_e2e_probe_past_its_deadline_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """Also when the CLI itself ended well and only a child of it holds the output open."""
    monkeypatch.setattr(docker, "DEVCONTAINER_CLI", ["sh", "-c", "sleep 100 & exit 0"])
    with pytest.raises(pytest.fail.Exception, match=r"took over 0\.5s"):
        docker.Devcontainer.cli("exec", limit_s=0.5)
