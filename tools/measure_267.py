"""Temporary (issue 267): run a command and report wall time, peak memory and processes."""

import collections
import subprocess
import sys
import time
from pathlib import Path

CGROUP = Path("/sys/fs/cgroup")


def stat() -> dict[str, int]:
    rows = (line.split() for line in (CGROUP / "memory.stat").read_text().splitlines())
    return {key: int(value) for key, value in rows}


def processes() -> collections.Counter[str]:
    found: collections.Counter[str] = collections.Counter()
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            line = path.read_text().replace("\0", " ")
        except OSError:
            continue
        found["all"] += bool(line)
        found["pytest workers"] += "exec(eval(sys.stdin" in line
        found["eslint"] += "node" in line and "eslint" in line
        found["node"] += line.split(" ")[0].endswith("node")
    return found


def main() -> int:
    idle = stat()["anon"]
    start = time.monotonic()
    child = subprocess.Popen(sys.argv[1:])
    anon, total, most = 0, 0, collections.Counter[str]()
    while child.poll() is None:
        now = stat()
        anon = max(anon, now["anon"] + now["shmem"])
        total = max(total, int((CGROUP / "memory.current").read_text()))
        most |= processes()
        time.sleep(0.5)
    mib = 1024 * 1024
    print(
        f"MEASURED {' '.join(sys.argv[1:])!r}: exit={child.returncode} "
        f"wall={time.monotonic() - start:.0f}s idle={idle // mib}MiB "
        f"peak_process_memory={anon // mib}MiB peak_with_file_cache={total // mib}MiB "
        f"most_at_once={dict(most)}",
        flush=True,
    )
    return child.returncode


if __name__ == "__main__":
    sys.exit(main())
