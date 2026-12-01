#!/usr/bin/env python3
"""Spike S1/S6: host bootstrap (env + staleness guard)."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ["npx", "-y", "@devcontainers/cli@0.91.0"]
HASHED_GLOBS = [".devcontainer/**/*", "compose.yaml", "*/compose.yaml"]


def project_name() -> str:
    digest = hashlib.sha256(str(ROOT).encode()).hexdigest()[:8]
    base = "".join(c for c in ROOT.name.lower() if c.isalnum() or c in "-_") or "repo"
    return f"{base}-{digest}"


def config_hash() -> str:
    h = hashlib.sha256()
    files = sorted({p for g in HASHED_GLOBS for p in ROOT.glob(g) if p.is_file()})
    for p in files:
        h.update(p.relative_to(ROOT).as_posix().encode() + b"\0")
        h.update(p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def env() -> int:
    body = (
        f"COMPOSE_PROJECT_NAME={project_name()}\n"
        f"CONFIG_HASH={config_hash()}\n"
        f"DEV_WORKSPACE={ROOT}\n"
    )
    path = ROOT / ".env"
    if not path.exists() or path.read_text() != body:
        path.write_text(body)
    have = running_hash()
    if have is not None and have != config_hash():
        # stale: drop the project's containers (volumes kept) so the caller's
        # `devcontainer up` (CLI or VS Code) recreates and rebuilds
        print(f"env: stale dev container ({have}); docker compose down --remove-orphans")
        subprocess.run(["docker", "compose", "down", "--remove-orphans"], cwd=ROOT, check=True)
    return 0


def running_hash() -> str | None:
    out = subprocess.run(
        [
            "docker",
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={project_name()}",
            "--filter",
            "label=com.docker.compose.service=dev",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    if not out:
        return None
    return subprocess.run(
        ["docker", "inspect", "-f", '{{index .Config.Labels "config_hash"}}', out[0]],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def check() -> int:
    want, have = config_hash(), running_hash()
    if have is None:
        print(f"guard: no dev container for {project_name()}")
        return 2
    if have != want:
        print(f"guard: STALE (container {have} != config {want})")
        return 1
    print(f"guard: fresh ({have})")
    return 0


def ensure() -> int:
    rc = check()
    if rc == 0:
        return 0
    env()
    cmd = [*CLI, "up", "--workspace-folder", str(ROOT)]
    if rc == 1:
        cmd.append("--remove-existing-container")
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit({"env": env, "check": check, "ensure": ensure}[sys.argv[1]]())
