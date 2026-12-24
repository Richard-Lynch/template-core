"""TEMPORARY (removed before review): real web hooks, killed for memory or cancelled."""

import subprocess
import sys
from pathlib import Path

DEMO = Path(sys.argv[1])
END = '; s=$?; echo "STATUS=$s $(grep -w oom_kill /sys/fs/cgroup/memory.events)"'
BIG = ["-e", "NODE_OPTIONS=--max-old-space-size=4096"]
CANCEL = """
import signal, subprocess, sys, time
from pathlib import Path

def running():
    found = []
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().decode().split(chr(0))
        except OSError:
            continue
        if "node" in args[0] and any("eslint" in a for a in args):
            found.append(path.parent.name)
    return found

for number in (signal.SIGINT, signal.SIGTERM):
    argv = ["python3", "run_hook.py", "pnpm", "exec", "eslint", "."]
    helper = subprocess.Popen(argv, cwd="web")
    while not running():
        time.sleep(0.05)
    time.sleep(1)
    print(number.name, "with ESLint running as", running(), flush=True)
    helper.send_signal(number)
    print("helper's status:", helper.wait(), "left running:", running(), flush=True)
"""


def show(title: str, script: str, *flags: str) -> None:
    argv = ["docker", "run", "--rm", "--init", "-u", "root", "-v", f"{DEMO}:/w", "-w", "/w", *flags]
    got = subprocess.run(
        [*argv, "probe", "bash", "-c", script], capture_output=True, text=True, check=False
    )
    print(f"\n=== {title}\n{(got.stdout + got.stderr).strip()[-3500:]}", flush=True)


def limit(mb: int) -> list[str]:
    return [f"--memory={mb}m", f"--memory-swap={mb}m", *BIG]


(DEMO / "cancel.py").write_text(CANCEL)
git = "git init -q . && git add -A && git -c user.name=t -c user.email=t@e.c commit -qm x"
show("setup", f"pnpm --dir web install 2>&1 | tail -5; {git}")
lint = "prek run eslint --all-files"
show("no limit", lint + END)
show("eslint, 250 MB", lint + END, *limit(250))
show("eslint, 350 MB, colour", "prek --color=always run eslint --all-files" + END, *limit(350))
show("eslint, 450 MB, Node's own heap limit", lint + END, "--memory=450m", "--memory-swap=450m")
show("tsc, 250 MB", "prek run tsc --all-files --hook-stage pre-push" + END, *limit(250))
show("prettier, 60 MB", "prek run prettier --all-files" + END, *limit(60))
two = 'for i in 1 2; do (prek run --all-files web/ > /tmp/$i 2>&1; echo "gate $i: $?"'
show("two gates in 700 MB", two + " >> /tmp/$i) & done; wait; cat /tmp/1 /tmp/2" + END, *limit(700))
show("a real lint error", "echo 'export const x: any = 1;' >> web/src/App.tsx; " + lint + END)
show("cancelled", "python3 cancel.py")
