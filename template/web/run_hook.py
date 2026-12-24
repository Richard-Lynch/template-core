"""Run one of web/'s hooks, and say why when it fails without saying so itself.

managed by template-core.

    python3 run_hook.py <command...>    (.pre-commit-config.yaml)

prek reports a hook that a signal killed as `exit code: 1` and names no signal, so a tool the kernel
killed for memory looked like a lint failure with no message. This passes the command's output on as
it comes and changes nothing in it. After a signal, or a failure with no output, it adds what
happened. It never retries, and a failure stays one: signal N exits with 128 + N, as in a shell.
Standard library only.
"""

import os
import shlex
import signal
import subprocess
import sys
import tty
from pathlib import Path

CGROUP_EVENTS = Path("/sys/fs/cgroup/memory.events")
SHOWN = 300  # characters of the command: prek adds every file's name to it


def oom_kills() -> int:
    """How many processes of this container the kernel has killed for memory (0 if it can't say)."""
    try:
        events = dict(line.split() for line in CGROUP_EVENTS.read_text().splitlines())
        return int(events.get("oom_kill", 0))
    except (OSError, ValueError):
        return 0


def run(command: list[str]) -> tuple[int, bool]:
    """Run it, passing its output on; its exit status (128 + N for signal N), and if it printed."""
    # A terminal gets a terminal, so the tools colour their output as they would without this.
    if sys.stdout.isatty():
        ours, theirs = os.openpty()
        tty.setraw(theirs)  # pass bytes on as they are: the real terminal turns \n into \r\n
    else:
        ours, theirs = os.pipe()
    process = subprocess.Popen(command, stdout=theirs, stderr=theirs)
    os.close(theirs)
    printed = False
    while True:
        try:
            chunk = os.read(ours, 65536)
        except OSError:  # how Linux ends a terminal whose other side has closed
            break
        if not chunk:
            break
        printed = printed or bool(chunk.strip())
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
    status = process.wait()
    return (128 - status if status < 0 else status), printed


def explain(command: list[str], status: int, *, printed: bool, out_of_memory: bool) -> str:
    """What to add to a failed command's output; nothing if it has explained itself."""
    try:
        name = signal.Signals(status - 128).name
    except ValueError:
        name = ""
    if printed and not name:
        return ""
    what = f"was killed by {name}" if name else "failed"
    said = "" if printed else " and printed nothing"
    line = shlex.join(command)
    shown = line if len(line) <= SHOWN else f"{line[:SHOWN]}... ({len(command)} words)"
    lines = [
        f"run_hook.py: the command {what}{said} (exit status {status}).",
        f"  command (in web/): {shown}",
    ]
    if out_of_memory:
        lines.append("  cause: out of memory; the kernel killed a process in this container.")
    elif name == "SIGKILL":
        lines.append("  cause: not known; most often the machine or Docker ran out of memory.")
    if name:
        lines += [
            "  The check did not finish, so this says nothing about your code.",
            "  try: `make web-lint` (tsc: `make web-types`) with less else running; if it happens",
            "  again, give Docker more memory.",
        ]
    else:
        lines.append("  try: run that command by itself in the dev container.")
    return "\n".join(lines)


def main(command: list[str]) -> int:
    before = oom_kills()
    status, printed = run(command)
    if status:
        out_of_memory = oom_kills() > before
        if text := explain(command, status, printed=printed, out_of_memory=out_of_memory):
            print(text, flush=True)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
