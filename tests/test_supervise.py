"""`supervise.sh` (D221): the services' crash recovery, in place of a restart policy, which Docker
brings back with the engine, without `dev`. These run the real script with a command that records
what happens to it; the rendered services' own real processes are in tests/test_e2e.py."""

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.kit.render import TEMPLATE

SCRIPT = TEMPLATE / "template" / ".devcontainer" / "supervise.sh"
# A command that leaves a child behind (as watchfiles does its worker), and records its own
# start, and on its stop signal a slow, clean shutdown.
COMMAND = """
echo "start $$" >> "$LOG"
trap 'echo "stopping $$" >> "$LOG"; sleep 1; echo "stopped $$" >> "$LOG"; exit 0' TERM
sleep 600.5 &
wait
"""


def start(tmp_path: Path, command: str = COMMAND) -> tuple[subprocess.Popen[bytes], Path]:
    log = tmp_path / "log"
    log.touch()
    env = {**os.environ, "LOG": str(log)}
    argv = ["sh", str(SCRIPT), "sh", "-c", command]
    return subprocess.Popen(argv, env=env, start_new_session=True), log  # test input


def lines(log: Path, count: int, timeout: float = 20) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = log.read_text().splitlines()
        if len(found) >= count:
            return found
        time.sleep(0.1)
    pytest.fail(f"expected {count} lines in {timeout} s, got: {log.read_text()!r}")


def sleepers(nap: str) -> int:
    """Live `sleep <nap>` processes: the command's child, and the old one's if left behind."""
    found = 0
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            found += cmdline.read_bytes().rstrip(b"\0") == f"sleep\0{nap}".encode()
        except OSError:  # it ended while we looked
            continue
    return found


def test_a_stop_waits_for_the_command_to_shut_down_cleanly(tmp_path: Path) -> None:
    """The signal reaches the command and the supervisor waits for its clean shutdown, as a trap
    that exits at once would not: process 1 is Docker's init, which ends with its child."""
    process, log = start(tmp_path)
    lines(log, 1)
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=20) == 0
    found = [line.split()[0] for line in log.read_text().splitlines()]
    assert found == ["start", "stopping", "stopped"]


def test_a_crashed_command_starts_again_and_leaves_none_of_its_tree(tmp_path: Path) -> None:
    """After the command's own process is killed (its child lives on, as watchfiles' worker does),
    one new command runs: the old child is ended first."""
    process, log = start(tmp_path)
    try:
        first = int(lines(log, 1)[0].split()[1])
        os.kill(first, signal.SIGKILL)
        second = int(lines(log, 2)[1].split()[1])
        assert second != first
        time.sleep(0.5)
        assert sleepers("600.5") == 1  # the new command's, not the old one's as well
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=20)


def test_a_command_that_exits_cleanly_ends_the_service(tmp_path: Path) -> None:
    process, log = start(tmp_path, 'echo "start $$" >> "$LOG"')
    assert process.wait(timeout=20) == 0
    assert len(log.read_text().splitlines()) == 1


def test_a_command_that_fails_at_once_does_not_spin(tmp_path: Path) -> None:
    process, log = start(tmp_path, 'echo "start $$" >> "$LOG"; exit 3')
    try:
        time.sleep(5)
        assert 2 <= len(log.read_text().splitlines()) <= 4  # a start every two seconds
    finally:
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) == 0  # a stop in the pause ends it at once
