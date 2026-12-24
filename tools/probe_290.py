"""TEMPORARY (removed before review): how can the web hooks fail with exit code 1 and no output?"""

import subprocess
import sys
from pathlib import Path

DEMO = Path(sys.argv[1])
HOOKS = DEMO / "web/.pre-commit-config.yaml"
NEW = HOOKS.read_text()
OLD = NEW.replace("python3 run_hook.py ", "")
END = '; s=$?; echo "STATUS=$s $(grep -w oom_kill /sys/fs/cgroup/memory.events)"'
END += '; echo "PEAK=$(($(cat /sys/fs/cgroup/memory.peak)/1048576))M"'
BIG = "NODE_OPTIONS=--max-old-space-size=4096"


def docker(script: str, *flags: str) -> str:
    argv = ["docker", "run", "--rm", "--init", "-u", "root", "-v", f"{DEMO}:/w", "-w", "/w", *flags]
    got = subprocess.run(
        [*argv, "probe", "bash", "-c", script], capture_output=True, text=True, check=False
    )
    return (got.stdout + got.stderr).strip()


def show(title: str, text: str) -> None:
    print(f"\n=== {title}\n{text[-3500:]}", flush=True)


def limit(mb: int) -> list[str]:
    return [f"--memory={mb}m", f"--memory-swap={mb}m"]


git = "git init -q . && git add -A && git -c user.name=t -c user.email=t@e.c commit -qm x"
show("setup", docker(f"pnpm --dir web install 2>&1 | tail -5; {git}; git status --short | head"))
for name, config in (("before", OLD), ("after", NEW)):
    HOOKS.write_text(config)
    docker("git add -A")
    lint = "prek run eslint --all-files"
    show(f"{name}: no limit", docker(lint + END))
    for heap in ("", BIG):
        for mb in (250, 350, 450, 550, 650, 800):
            flags = [*limit(mb), *(["-e", heap] if heap else [])]
            show(f"{name}: eslint, {mb} MB, {heap or 'default heap'}", docker(lint + END, *flags))
    show(
        f"{name}: eslint, 350 MB, colour",
        docker(f"prek --color=always run eslint --all-files{END}", *limit(350), "-e", BIG),
    )
    for mb in (150, 250):
        show(
            f"{name}: tsc, {mb} MB",
            docker("prek run tsc --all-files --hook-stage pre-push" + END, *limit(mb), "-e", BIG),
        )
    for mb in (60, 90):
        show(
            f"{name}: prettier, {mb} MB",
            docker("prek run prettier --all-files" + END, *limit(mb), "-e", BIG),
        )
    two = 'for i in 1 2; do (prek run --all-files web/ > /tmp/$i 2>&1; echo "gate $i: $?"'
    two += " >> /tmp/$i) & done; wait; cat /tmp/1 /tmp/2"
    for mb in (700, 900):
        show(f"{name}: two gates in {mb} MB", docker(two + END, *limit(mb), "-e", BIG))

HOOKS.write_text(OLD)
rounds = (
    "for r in 1 2 3 4 5 6; do for i in 1 2 3 4; do (prek run --all-files web/ > /tmp/$r.$i 2>&1"
    " || { echo FAILED $r.$i; cat /tmp/$r.$i; }) & done; wait; done; echo rounds done"
)
show(
    "concurrent: 6 rounds of 4 gates at once on 1 CPU, no memory limit",
    docker(rounds + END, "--cpus=1"),
)
alone = "pnpm --dir web exec eslint --max-warnings 0 ."
show("eslint through pnpm alone, killed", docker(alone + END, *limit(350), "-e", BIG))
for target in ("web-types", "web-test", "web-build"):
    for mb in (150, 250, 400, 600):
        show(f"make {target}, {mb} MB", docker(f"make {target}{END}", *limit(mb), "-e", BIG))
KILL = """
import os, signal, subprocess, time
from pathlib import Path
gate = subprocess.Popen("make web-test > /tmp/o 2>&1; echo make: $? >> /tmp/o", shell=True)
hit = False
while gate.poll() is None:
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = p.read_bytes().replace(b"\\0", b" ").decode()
        except OSError:
            continue
        if not hit and "vitest" in args and ("worker" in args or "fork" in args):
            hit = True
            print("killing", p.parent.name, args)
            os.kill(int(p.parent.name), signal.SIGKILL)
    time.sleep(0.02)
print("killed one:", hit, Path("/tmp/o").read_text())
"""
(DEMO / "kill.py").write_text(KILL)
show("a killed Vitest process", docker("python3 kill.py"))
