"""Timing experiment for issue 610, never merged: time the gate's tests at one or more commits.

run.py OUT SEED LABEL=COMMIT[,LABEL=COMMIT...] [pytest args]: runs them in the order given, each in
its own clone, on this one runner. The clone is unmodified, so the experiment's files are not tested.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent


def main(out: str, seed: str, plan: str, *extra: str) -> int:
    results = []
    steps = plan.split(",")
    if int(seed) % 2 == 0:  # half of the runners the other way round
        steps.reverse()
    for number, step in enumerate(steps):
        label, commit = step.split("=")
        clone = Path("/tmp") / f"timing-{label}"
        if not clone.exists():
            subprocess.run(["git", "clone", "--quiet", str(ROOT), str(clone)], check=True)
            subprocess.run(["git", "checkout", "--quiet", "--detach", commit], cwd=clone, check=True)
            refs = ["git", "update-ref", "refs/remotes/origin/main", "cc58fff"]
            subprocess.run(refs, cwd=clone, check=True)
            url = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}.git"
            subprocess.run(["git", "remote", "set-url", "origin", url], cwd=clone, check=True)
        folder = ROOT / out / f"{number}-{label}"
        env = os.environ | {"TIMING_OUT": str(folder), "PYTHONPATH": str(HERE), "UV_NO_SYNC": "1"}
        argv = ["uv", "run", "--project", str(ROOT), "pytest", "-p", "timing_plugin"]
        argv += ["-m", "not e2e", "--combinations=all", "--not-the-gate=timing"]
        argv += [f"--randomly-seed={seed}", "--color=no", *extra]
        begin = time.time()
        done = subprocess.run(argv, cwd=clone, env=env, capture_output=True, text=True, check=False)
        took = time.time() - begin
        tail = done.stdout[-6000:] + done.stderr[-3000:]
        print(f"== {number} {label} {commit}: {took:.1f}s, exit {done.returncode}\n{tail}", flush=True)
        results.append(
            {
                "n": number,
                "label": label,
                "commit": commit,
                "took": took,
                "exit": done.returncode,
                "began": begin,
            }
        )
        (ROOT / out / "runs.json").write_text(json.dumps(results))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
