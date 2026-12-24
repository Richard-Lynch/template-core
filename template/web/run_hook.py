"""Run one of web/'s hooks and, if it fails, add its exit status and command on stderr.

managed by template-core.

    python3 run_hook.py <command...>    (.pre-commit-config.yaml)

prek reports a hook that a signal ended (as the kernel does when memory runs out) as `exit code: 1`
and names no signal, which looks like a lint error with no message. The command has this process's
own stdin, stdout and stderr, so this can't tell whether it printed a report. Standard library only.
"""

import shlex
import signal
import subprocess
import sys
from pathlib import Path
from types import FrameType


def oom_kills() -> str:
    """The kernel's count of processes it killed for memory in this container, if it has one."""
    try:
        return Path("/sys/fs/cgroup/memory.events").read_text().partition("oom_kill ")[2].split()[0]
    except (OSError, IndexError):
        return ""


def explain(code: int) -> str:
    """What a failed command's return code says (Popen's: negative for a signal)."""
    try:
        name = signal.Signals(-code if code < 0 else code - 128).name
    except ValueError:
        return f"exit status {code}"
    if code < 0:
        return f"ended by {name} (exit status {128 - code}), so it did not finish"
    # An ordinary status, or a signal that pnpm or a shell passes on this way.
    return f"exit status {code}, which usually means {name}"


def main(command: list[str]) -> int:
    before = oom_kills()
    cancelled: list[int] = []
    started: list[subprocess.Popen[bytes]] = []

    def cancel(number: int, _frame: FrameType | None) -> None:
        """Pass it on, and keep waiting: the command is never left running."""
        cancelled.append(number)
        for process in started:
            process.send_signal(number)

    signal.signal(signal.SIGINT, cancel)
    signal.signal(signal.SIGTERM, cancel)
    try:
        started.append(subprocess.Popen(command))
    except OSError as error:
        print(f"run_hook.py: could not start the command: {error}", file=sys.stderr)
        return 127
    if cancelled:  # while it was starting
        started[0].send_signal(cancelled[0])
    code = started[0].wait()
    if cancelled:
        return 128 + cancelled[0]
    if code:
        note = f"run_hook.py: {explain(code)}: {shlex.join(command)[:100]}\n"
        if oom_kills() != before:
            note += "While it ran, the kernel killed a process in this container to free memory.\n"
        note += "If there is no report above, the tool ended without printing one: "
        note += "run it again with less else running."
        print(note, file=sys.stderr)
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
