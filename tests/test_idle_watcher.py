"""The idle watcher, run whole as a process, on a made-up /proc with a stand-in Docker.

https://github.com/Richard-Lynch/template-core/issues/574

The stand-in `sleep` writes its own pid as the last one in `loadavg`, as a quiet container does,
and ends the sleep in 5 ms: the longer a sleep, the likelier another process takes a pid in it. It
runs no program before its `exec`, which would take a pid. A busy host takes pids too, so the script
may see a process that was never there. That only delays a stop by a round: a test never expects a
stop at a given round, only after one, and has a control that does stop.
"""

import ctypes
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

from tests.kit.render import TEMPLATE

# Every watcher takes pids that another sees as a process that came and went: one at a time.
pytestmark = pytest.mark.xdist_group("idle-watcher")
SCRIPT = TEMPLATE / ".devcontainer/stop-when-idle.sh"
OWN, OTHER = "1", "7"  # the sessions of the watcher and of anything else
DEADLINE_S = 30
REAL_TIMEOUT = shutil.which("timeout") or shutil.which("gtimeout") or "timeout"

SLEEP = """#!/bin/sh
d=${0%/*}/..
read -r n < "$d/count"; n=$((n + 1)); echo "$n" > "$d/count"
read -r rounds < "$d/rounds"
offset=0
[ -r "$d/steps/$n" ] && . "$d/steps/$n"
[ -r "$d/on-round-$rounds" ] && . "$d/on-round-$rounds"
echo "0 0 0 1/1 $(($$ + offset))" > "$IDLE_PROC/loadavg"
exec /bin/sleep 0.005
"""
# `rm` takes a pid too: it is the last one, as it would be in the container.
RM = """#!/bin/sh
echo "0 0 0 1/1 $$" > "$IDLE_PROC/loadavg"
exec /bin/rm "$@"
"""
SUDO = """#!/bin/sh
shift
VIA_SUDO=1
export VIA_SUDO
exec "$@"
"""
TIMEOUT = f"""#!/bin/sh
shift
case " $* " in *" stop "*) limit=1 ;; *) limit=30 ;; esac
exec {REAL_TIMEOUT} "$limit" "$@"
"""
DOCKER = """#!PYTHON
import json, os, sys, time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
state = json.loads((root / "docker.json").read_text())
args = sys.argv[1:]
if args[:1] == ["-H"]:
    args = args[2:]
sudo = os.environ.get("VIA_SUDO") == "1"
entry = {
    "args": args,
    "sudo": sudo,
    "marker": Path(os.environ["IDLE_MARKER"]).exists(),
    "calls": int((root / "count").read_text()),
}
with (root / "docker.log").open("a") as log:
    log.write(json.dumps(entry) + "\\n")
# the last process of a round, so the next `sleep` is the next pid, as in a quiet container
(Path(os.environ["IDLE_PROC"]) / "loadavg").write_text(f"0 0 0 1/1 {os.getpid()}\\n")
if args[0] == "ps" and not sudo:
    rounds = int((root / "rounds").read_text()) + 1
    (root / "rounds").write_text(f"{rounds}\\n")
refuse = state.get("refuse")
if refuse == "all" or (refuse == "plain" and not sudo):
    print("permission denied", file=sys.stderr)
    sys.exit(1)
containers = state["containers"]
stopped = root / "stopped"
if args[0] == "ps" and any(a.startswith("id=") for a in args):  # which of these still run
    done = stopped.read_text().split() if stopped.exists() else []
    for ident in (a[3:] for a in args if a.startswith("id=")):
        if ident not in state.get("gone", []) and ident not in done:
            print(ident)
elif args[0] == "ps":
    (wanted,) = (a for a in args if a.startswith("label=com.docker.compose.project="))
    project = wanted.partition("=com.docker.compose.project=")[2]
    for c in containers:
        if c["project"] == project:
            print(c["id"], c["service"], c.get("oneoff", "False"))
elif args[0] == "inspect":
    for ident in args[3:]:
        print(next(c for c in containers if c["id"] == ident).get("execs", 0))
elif args[0] == "stop":
    tries = (root / "docker.log").read_text().count('"args": ["stop"')
    if state.get("stop") == "hang":
        time.sleep(30)
    if state.get("stop") == "fail" or tries <= state.get("stop_failures", 0):
        sys.exit(1)
    gone = [i for i in args[1:] if i in state.get("gone", [])]
    with stopped.open("a") as f:
        f.writelines(f"{i}\\n" for i in args[1:] if i not in gone)
    sys.exit(1 if gone else 0)
"""
CONTAINERS = [
    {"project": "p1", "id": "dev-id", "service": "dev"},
    {"project": "p1", "id": "db-id", "service": "db"},
    {"project": "p1", "id": "worker-id", "service": "worker"},
    {"project": "other", "id": "theirs-id", "service": "db"},
    {"project": "other", "id": "theirs-dev", "service": "dev"},
]
# The watcher reads its own stat first, then the env file; `read go` waits until its pid has one.
LAUNCH = 'read go; echo "0 0 0 1/1 $$" > "$IDLE_PROC/loadavg"; exec sh "$@"'


def stat_line(pid: int, comm: str, state: str, session: str) -> str:
    return f"{pid} ({comm}) {state} 1 {session} {session} 0 0\n"


def put(path: Path, text: str) -> None:
    """Write ``text`` so that a reader sees all of it or none, as `/proc` does."""
    made = path.with_name(path.name + ".new")
    made.write_text(text)
    made.replace(path)


def until(done: Callable[[], object], what: str | Callable[[], str]) -> None:
    deadline = time.monotonic() + DEADLINE_S
    while not done():
        if time.monotonic() > deadline:
            msg = f"not in {DEADLINE_S}s: {what() if callable(what) else what}"
            raise AssertionError(msg)
        time.sleep(0.005)


class Ask(NamedTuple):
    """One call of the stand-in Docker."""

    args: list[str]
    sudo: bool
    marker: bool  # the marker was there
    calls: int  # the sleeps so far


class Watcher:
    """The script as a process, with one project's containers and a made-up /proc."""

    def __init__(self, tmp: Path, minutes: str = "1") -> None:
        tmp.mkdir()
        self.root, self.bin, self.proc = tmp, tmp / "bin", tmp / "proc"
        self.marker, self.env_file, self.steps = tmp / "marker", tmp / "env", tmp / "steps"
        for folder in (self.bin, self.proc, self.steps):
            folder.mkdir()
        self.env_file.write_text(f"IDLE_STOP_MINUTES={minutes}\n")
        (tmp / "count").write_text("0\n")
        (tmp / "rounds").write_text("0\n")
        for name, text in (("sleep", SLEEP), ("rm", RM), ("sudo", SUDO), ("timeout", TIMEOUT)):
            self.program(name, text)
        self.program("docker", DOCKER.replace("#!PYTHON", f"#!{sys.executable}"))
        self.docker(containers=CONTAINERS)
        self.script = tmp / "stop-when-idle.sh"
        self.script.write_text(SCRIPT.read_text())
        self.process: subprocess.Popen[bytes] | None = None
        self.quiet_processes()

    def program(self, name: str, text: str) -> None:
        (self.bin / name).write_text(text)
        (self.bin / name).chmod(0o755)

    def docker(self, **state: object) -> None:
        path = self.root / "docker.json"
        old = json.loads(path.read_text()) if path.is_file() else {}
        put(path, json.dumps(old | state))

    def step(self, call: int, text: str) -> None:
        """Shell for the stand-in `sleep` to run, with builtins only, at its ``call``th call."""
        (self.steps / str(call)).write_text(text)

    def on_round(self, rounds: int, text: str) -> None:
        """The same, at every call after Docker was asked ``rounds`` times."""
        (self.root / f"on-round-{rounds}").write_text(text)

    def process_at(self, pid: int, session: str, comm: str = "x", state: str = "S") -> None:
        (self.proc / str(pid)).mkdir(exist_ok=True)
        put(self.proc / str(pid) / "stat", stat_line(pid, comm, state, session))

    def quiet_processes(self) -> None:
        """What is there and does not count: the container's own session, a zombie, a process
        that is gone, and a name with spaces and a parenthesis."""
        self.process_at(11, OWN, "docker-init")
        self.process_at(12, OWN, "a b) c (d")
        self.process_at(13, OTHER, "defunct", state="Z")
        (self.proc / "14").mkdir()
        (self.proc / "15").mkdir()
        (self.proc / "15" / "stat").write_text("")

    def start(self, checkout: str | None = "p1") -> None:
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "IDLE_PROC": str(self.proc),
            "IDLE_MARKER": str(self.marker),
            "IDLE_CHECK_SECONDS": "60",
            "DOCKER_HOST": "unix:///nowhere",
        }
        if checkout is not None:
            env["CHECKOUT_ID"] = checkout
        argv = ["sh", "-c", LAUNCH, "sh", str(self.script), str(self.env_file)]
        with (self.root / "out").open("wb") as out, (self.root / "err").open("wb") as err:
            self.process = subprocess.Popen(
                argv,
                env=env,
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=err,
                start_new_session=True,
            )
        assert self.process.stdin is not None
        self.process_at(self.process.pid, OWN, "sh")
        self.process.stdin.write(b"go\n")
        self.process.stdin.close()

    def end(self) -> None:
        if self.process is not None and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
        if self.process is not None:
            self.process.wait()

    def number(self, name: str) -> int:
        """A counter that the stand-ins rewrite in place: empty while they do."""
        deadline = time.monotonic() + DEADLINE_S
        while not (text := (self.root / name).read_text().strip()):
            if time.monotonic() > deadline:
                alive = self.process is not None and self.process.poll() is None
                msg = f"{self.root / name} stayed empty for {DEADLINE_S}s; the watcher is "
                raise AssertionError(msg + ("alive" if alive else "gone"))
            time.sleep(0.001)
        return int(text)

    @property
    def calls(self) -> int:
        return self.number("count")

    def log(self) -> list[Ask]:
        path = self.root / "docker.log"
        text = path.read_text() if path.exists() else ""
        lines = text.splitlines(keepends=True)
        lines = [line for line in lines if line.endswith("\n")]  # one being written is not yet
        return [Ask(**json.loads(line)) for line in lines]

    def asked(self, word: str) -> list[Ask]:
        return [entry for entry in self.log() if entry.args[0] == word]

    def said(self, name: str = "out") -> str:
        return (self.root / name).read_text()

    def exit_code(self) -> int:
        process = self.process
        assert process is not None
        until(lambda: process.poll() is not None, lambda: f"the watcher ends: {self.state()}")
        assert process.returncode is not None
        return process.returncode

    def state(self) -> str:
        rounds = self.number("rounds")
        return f"{self.calls} sleeps, {rounds} rounds, stderr {self.said('err')!r}"

    def stays_up(self, calls: int = 8) -> None:
        """It slept ``calls`` times more and is still there."""
        process = self.process
        assert process is not None
        goal = self.calls + calls
        until(lambda: self.calls >= goal or process.poll() is not None, f"{calls} sleeps")
        assert process.poll() is None, self.said("err")

    def stops_the_others(self) -> None:
        assert self.exit_code() == 0
        assert "stopping the stack" in self.said()
        (stop,) = self.asked("stop")
        assert stop.args == ["stop", "db-id", "worker-id"]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Callable[..., Watcher]]:
    made: list[Watcher] = []

    def new(minutes: str = "1") -> Watcher:
        made.append(Watcher(tmp_path / str(len(made)), minutes))
        return made[-1]

    yield new
    for one in made:
        one.end()


@pytest.fixture
def watcher(make: Callable[..., Watcher]) -> Watcher:
    return make()


def test_an_idle_container_stops_the_others_and_leaves_its_marker(watcher: Watcher) -> None:
    watcher.start()
    watcher.stops_the_others()
    assert watcher.marker.exists()
    assert [entry.marker for entry in watcher.log()] == [True] * len(watcher.log())


def test_a_process_of_another_session_keeps_it_up_until_it_ends(watcher: Watcher) -> None:
    watcher.process_at(70, OTHER, "editor server")
    watcher.start()
    watcher.stays_up()
    assert watcher.log() == []
    watcher.process_at(70, OTHER, "editor server", state="Z")
    watcher.stops_the_others()


def test_a_name_with_spaces_and_a_parenthesis_does_not_hide_its_session(watcher: Watcher) -> None:
    watcher.process_at(70, OTHER, "bash) S 1 1 1 (x")
    watcher.start()
    watcher.stays_up()
    assert watcher.log() == []


@pytest.mark.parametrize(
    "offset", ["5", "-1"], ids=["a process ran during the sleep", "the last pid is behind"]
)
def test_a_pid_taken_since_the_last_look_resets_the_time(watcher: Watcher, offset: str) -> None:
    """A round resets, and the next, which sees the jump from the other end; Docker is not asked."""
    watcher.step(1, f"offset={offset}")
    watcher.start()
    watcher.stops_the_others()
    first = watcher.asked("ps")[0]
    assert first.calls >= 3


Answer = Callable[[bool, int], str]


IN_OPEN = 0x20  # inotify: the file was opened
EVENT = 16  # the size of an inotify event for a file, which has no name


class Fifo:
    """A process whose stat file is a pipe: each look at it waits for the test, which answers and
    notes whether the marker was there.

    The test keeps the pipe open for reading and writing, so that a look never meets a writer that
    is about to close (it would read nothing, and the answer would go to the next look), and learns
    of each look from inotify, which queues one event for every open: none is missed or taken for
    another. The watcher's read waits for the answer, so the marker can't appear first."""

    def __init__(self, watcher: Watcher, answer: Answer) -> None:
        self.watcher, self.answer, self.noted = watcher, answer, []
        (watcher.proc / "80").mkdir()
        self.path = watcher.proc / "80" / "stat"
        os.mkfifo(self.path)
        self.pipe = os.open(self.path, os.O_RDWR)  # does not wait for a reader
        libc = ctypes.CDLL(None, use_errno=True)
        self.looks = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        assert self.looks >= 0, os.strerror(ctypes.get_errno())
        added = libc.inotify_add_watch(self.looks, os.fsencode(self.path), IN_OPEN)
        assert added >= 0, os.strerror(ctypes.get_errno())  # after our own open: that isn't a look
        self.done = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self) -> None:
        while not self.done:
            if not select.select([self.looks], [], [], 0.05)[0]:
                continue
            for _ in range(len(os.read(self.looks, 4096)) // EVENT):
                marker = self.watcher.marker.exists()
                self.noted.append(marker)
                answer = self.answer(marker, len(self.watcher.asked("ps")))
                os.write(self.pipe, answer.encode())

    def end(self) -> None:
        self.done = True
        self.thread.join(5)
        os.close(self.looks)
        os.close(self.pipe)


@pytest.fixture
def fifo(watcher: Watcher) -> Iterator[Callable[[Answer], Fifo]]:
    made: list[Fifo] = []

    def new(answer: Answer) -> Fifo:
        made.append(Fifo(watcher, answer))
        return made[-1]

    yield new
    watcher.end()
    for one in made:
        one.end()


def test_the_marker_is_there_before_the_look_after_it(
    watcher: Watcher, fifo: Callable[[Answer], Fifo]
) -> None:
    """The first look with a marker finds a process: Docker is not asked in that round."""
    seen = {"busy": False}

    def answer(marker: bool, asked: int) -> str:
        if marker and not seen["busy"]:
            seen["busy"] = True
            return stat_line(80, "late", "S", OTHER)
        return stat_line(80, "quiet", "S", OWN)

    fifo(answer)
    watcher.start()
    watcher.stops_the_others()
    assert seen["busy"]
    assert watcher.asked("ps")[0].calls >= 2


def test_a_process_that_appears_while_docker_is_asked_ends_the_stop(
    watcher: Watcher, fifo: Callable[[Answer], Fifo]
) -> None:
    seen = {"busy": False}

    def answer(marker: bool, asked: int) -> str:
        if asked == 1 and not seen["busy"]:
            seen["busy"] = True
            return stat_line(80, "late", "S", OTHER)
        return stat_line(80, "quiet", "S", OWN)

    fifo(answer)
    watcher.start()
    watcher.stops_the_others()
    assert seen["busy"]
    assert len(watcher.asked("ps")) >= 2


def test_a_pid_taken_between_the_two_looks_resets_the_time(
    watcher: Watcher, fifo: Callable[[Answer], Fifo]
) -> None:
    seen: dict[str, int] = {}

    def answer(marker: bool, asked: int) -> str:
        if marker and "at" not in seen:
            seen["at"] = watcher.calls
            put(watcher.proc / "loadavg", "0 0 0 1/1 99999999\n")
        return stat_line(80, "quiet", "S", OWN)

    fifo(answer)
    watcher.start()
    watcher.stops_the_others()
    assert watcher.asked("ps")[0].calls > seen["at"]


@pytest.mark.parametrize("which", ["exec", "one-off"])
def test_use_in_another_container_keeps_it_up_until_it_ends(watcher: Watcher, which: str) -> None:
    busy: list[dict[str, object]] = [dict(c) for c in CONTAINERS]
    if which == "exec":
        busy[1]["execs"] = 1
    else:
        busy.append({"project": "p1", "id": "run-id", "service": "dev", "oneoff": "True"})
    watcher.docker(containers=busy)
    watcher.start()
    until(lambda: len(watcher.asked("ps")) >= 3, f"the {which} is seen more than once")
    assert watcher.asked("stop") == []
    watcher.docker(containers=CONTAINERS)
    watcher.stops_the_others()


def test_another_projects_containers_are_never_named(watcher: Watcher) -> None:
    watcher.start()
    watcher.stops_the_others()
    for entry in watcher.log():
        assert "theirs-id" not in entry.args
        assert "theirs-dev" not in entry.args
    (first,) = (e for e in watcher.asked("ps") if not e.sudo)
    assert "label=com.docker.compose.project=p1" in first.args


@pytest.mark.parametrize("checkout", [None, ""], ids=["unset", "empty"])
def test_without_a_checkout_id_it_stops_nothing_and_says_so_once(
    watcher: Watcher, checkout: str | None
) -> None:
    watcher.start(checkout)
    until(lambda: "CHECKOUT_ID is empty" in watcher.said("err"), "it says so")
    watcher.stays_up(10)
    assert watcher.log() == []
    assert watcher.said("err").count("CHECKOUT_ID is empty") == 1


def test_docker_refused_is_tried_again_through_sudo(watcher: Watcher) -> None:
    watcher.docker(refuse="plain")
    watcher.start()
    watcher.stops_the_others()
    assert [e.sudo for e in watcher.log()][:2] == [False, True]
    assert all(e.sudo for e in watcher.asked("stop"))


@pytest.mark.parametrize("busy", ["a session", "a pid"])
def test_three_failures_to_ask_docker_in_a_row_stop_dev_and_use_between_them_starts_again(
    watcher: Watcher, busy: str
) -> None:
    watcher.docker(refuse="all")
    if busy == "a session":
        watcher.on_round(
            2,
            f'if [ -e "$d/did" ]; then : > "$d/proc/70/stat"; else '
            f'echo "70 (x) S 1 {OTHER} {OTHER} 0" > "$d/proc/70/stat"; : > "$d/did"; fi',
        )
        (watcher.proc / "70").mkdir()
    else:
        watcher.on_round(2, 'if [ -e "$d/did" ]; then :; else offset=5; : > "$d/did"; fi')
    watcher.start()
    assert watcher.exit_code() == 0
    assert "can't ask Docker; stopping dev; run `make down`" in watcher.said("err")
    assert watcher.asked("stop") == []
    assert len([e for e in watcher.asked("ps") if not e.sudo]) >= 5


def test_the_marker_stays_when_dev_is_stopped_for_want_of_docker(watcher: Watcher) -> None:
    """Gone between the failures, there at the end: a command started now would die with dev."""
    notes = watcher.root / "notes"
    watcher.docker(refuse="all")
    watcher.on_round(
        1,
        f'if [ -e "{watcher.marker}" ]; then echo there >> "{notes}";'
        f' else echo gone >> "{notes}"; fi',
    )
    watcher.start()
    assert watcher.exit_code() == 0
    assert "can't ask Docker; stopping dev; run `make down`" in watcher.said("err")
    assert "gone" in notes.read_text().split()
    assert watcher.marker.exists()


def test_a_marker_that_cannot_be_written_stops_nothing_and_it_goes_on_looking(
    watcher: Watcher,
) -> None:
    """A failed redirection on a special builtin ends dash: dev must not end with a command."""
    folder = watcher.root / "later"
    watcher.marker = folder / "marker"
    watcher.start()
    until(lambda: "can't write the marker; stopping nothing" in watcher.said("err"), "it says so")
    assert watcher.log() == []
    watcher.stays_up(3)
    folder.mkdir()
    watcher.stops_the_others()


def test_a_stop_that_fails_once_is_tried_again_and_says_nothing(watcher: Watcher) -> None:
    watcher.docker(stop_failures=1)
    watcher.start()
    assert watcher.exit_code() == 0
    assert [e.args for e in watcher.asked("stop")] == [["stop", "db-id", "worker-id"]] * 2
    assert watcher.said("err") == ""


def test_a_container_that_went_does_not_make_it_try_for_ever(watcher: Watcher) -> None:
    """`docker stop` stops the rest and fails for it: the retry names only those that still run."""
    watcher.docker(gone=["db-id"], stop_failures=0)
    watcher.start()
    assert watcher.exit_code() == 0
    assert [e.args for e in watcher.asked("stop")] == [
        ["stop", "db-id", "worker-id"],
    ]
    assert watcher.said("err") == ""


@pytest.mark.parametrize("how", ["fail", "hang"])
def test_a_stop_that_fails_or_hangs_is_tried_three_times_and_still_ends_the_watcher(
    watcher: Watcher, how: str
) -> None:
    watcher.docker(stop=how)
    watcher.start()
    assert watcher.exit_code() == 0
    assert len(watcher.asked("stop")) == 3
    assert (
        watcher.said("err")
        == "devcontainer idle: can't stop db-id worker-id: they may still run; run `make down`\n"
    )


def test_zero_never_stops(make: Callable[..., Watcher]) -> None:
    watcher = make("0")
    watcher.start()
    watcher.stays_up(10)
    assert watcher.log() == []


def test_a_change_in_the_env_file_is_taken_up_while_it_runs(make: Callable[..., Watcher]) -> None:
    watcher = make("0")
    watcher.step(3, f'echo "IDLE_STOP_MINUTES=1" > "{watcher.env_file}"')
    watcher.start()
    watcher.stops_the_others()
    assert watcher.calls >= 3


def test_the_setting_is_read_before_the_first_sleep(make: Callable[..., Watcher]) -> None:
    """The env file can go before the first sleep ends: the built-in 60 must not take over."""
    watcher = make("0")
    watcher.step(1, f'rm "{watcher.env_file}"')
    watcher.start()
    watcher.stays_up(70)


@pytest.mark.parametrize(
    "now",
    [
        None,
        "",
        "IDLE_STOP_MINUTES=\n",
        "IDLE_STOP_MINUTES=1x\n",
        "IDLE_STOP_MINUTES=9",
        "x\n",
        "IDLE_STOP_MINUTES=08\n",
        "IDLE_STOP_MINUTES=1000000\n",
    ],
    ids=[
        "removed",
        "empty",
        "no value",
        "not a number",
        "cut short",
        "other",
        "leading zero",
        "seven digits",
    ],
)
def test_an_env_file_gone_or_half_written_keeps_the_last_value(
    make: Callable[..., Watcher], now: str | None
) -> None:
    """Two minutes are read at the first round and need a second; the file changes before it."""
    watcher = make("2")
    if now is None:
        watcher.step(2, f'rm "{watcher.env_file}"')
    else:
        watcher.step(2, f"printf '%s' '{now}' > \"{watcher.env_file}\"")
    watcher.start()
    watcher.stops_the_others()


def test_the_script_can_go_while_it_runs(make: Callable[..., Watcher]) -> None:
    watcher = make("2")
    watcher.step(1, f'rm -f "{watcher.script}"')
    watcher.start()
    watcher.stops_the_others()
    assert not watcher.script.exists()
