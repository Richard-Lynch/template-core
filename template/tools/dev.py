"""Run things in this checkout's devcontainer: the one bridge from the host.

managed by template-core.

    python3 tools/dev.py env               write .env; recreate a stale dev container (initialize)
    python3 tools/dev.py run <command...>  run a command in the devcontainer (started if needed)
    python3 tools/dev.py up                build/start this checkout's devcontainer
    python3 tools/dev.py down              stop and remove its containers (volumes are kept)
    python3 tools/dev.py clean             remove all it made in Docker: containers, volumes, images
    python3 tools/dev.py urls              host URLs of the dev servers' published ports
    python3 tools/dev.py mcp               MCP over stdio to this checkout's app (`.mcp.json`)
    python3 tools/dev.py dk <args...>      devkit-core's `dk` on the host, at the dev image's pin
    python3 tools/dev.py bootstrap [--local] [--public]
                                           a fresh copy to a green repo on GitHub (L1, resumable)

On the host, `make <target>` is `dev.py run make <target>` (make/bridge.mk), so a person, Claude
Code or a git hook runs exactly what CI runs. Inside the devcontainer (IN_DEVCONTAINER=1) `run`
runs the command directly.

Each checkout, git worktrees included, is its own compose project (compose.yaml), named
`<dir>-<hash of its path>` in .env. `env` also writes CONFIG_HASH, a hash of everything the dev
container is built from; the running container carries it as a label, and when it differs (a
template update, an added stack) `env` takes the project down so the next `devcontainer up`
rebuilds it. The devcontainer CLI runs `env` first (initializeCommand) from the CLI, the editor and
CI alike. Stdlib only; needs docker (with compose) and the devcontainer CLI (or npx) on the host.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEVCONTAINER_CLI_VERSION = "0.91.0"
# What the dev container is built from: a change to any of these rebuilds it (S1).
HASHED = (".devcontainer/**/*", "compose.yaml", "*/services.yaml")
# Container ports the dev servers listen on, in any of this checkout's services; Docker assigns
# the host side (no fixed host ports).
DEV_PORTS = {
    "8000": "app (REST /api, /docs, MCP /mcp)",
    "8001": "docs",
    "5173": "web (Vite; /api and /mcp proxied to the app)",
}
# Images built for a checkout outside compose (the smoke test's) carry this label, valued with the
# checkout's path, so `clean` finds them.
CHECKOUT_LABEL = "template-core.checkout"
SHARED_VOLUMES = ("uv-cache", "pnpm-store")
# `dev.py mcp`: the app's dev server, started in the devcontainer if it is not answering.
APP_URL = "http://127.0.0.1:8000"
# `dk` on the host (`make repo-check|apply`: an admin gh token never enters the container, OD-9),
# at the commit the dev image installs: the pin has one home, .devcontainer/Dockerfile.
DEVKIT_CORE = "https://github.com/Richard-Lynch/devkit-core"
DEVKIT_PIN = re.compile(r"^ARG DEVKIT_CORE_REF=([0-9a-f]{40})$", re.MULTILINE)
# Claude Code waits 30 s for an MCP server (MCP_TIMEOUT); leave room for the bridge itself.
MCP_START_TIMEOUT_S = 25
# `bootstrap`: how long every first CI run may take to appear after the push, and to finish.
CI_APPEAR_TIMEOUT_S = 120
CI_FINISH_TIMEOUT_S = 45 * 60
CI_POLL_S = 10
# The only job bootstrap reruns (once) when it is a run's sole failure: the devcontainer image
# cache push (workflows-python's `image` job), which ghcr can refuse with `denied` on a new repo's
# first push while the package's permissions settle (template-core#222). The check jobs never retry.
CI_RETRY_JOB = "devcontainer image (cache)"
CI_GREEN = {"success", "skipped", "neutral"}
# Git's per-invocation environment, set for hooks: `commit -a` / `commit <paths>` stage into
# index.lock or a temporary index (GIT_INDEX_FILE), and a worktree's GIT_DIR is in the main
# checkout. Forwarded so a hook run in the devcontainer sees the same repository state; the paths
# resolve there (the checkout and, for a worktree, the common .git are mounted at their host paths:
# compose.yaml's DEV_WORKSPACE and DEV_GIT_COMMON). An explicit list: the rest of the host's
# environment stays on the host.
GIT_ENV = (
    "GIT_INDEX_FILE",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_QUARANTINE_PATH",
    "GIT_PREFIX",
)
# A bridged command runs under this wrapper, which writes its exit status to a file in the git dir
# (mounted at its host path; never tracked). Under docker-outside-of-docker's socat proxy the CLI's
# stream can be cut early and `devcontainer exec` still exits 0, with the command unfinished; a
# missing status is that, never a pass (a hook must not pass a check that never ran).
EXIT_STATUS = ["sh", "-c", '"$@"; echo "$?" > "$DEV_RUN_STATUS"', "sh"]


class DevError(Exception):
    """A host-side step failed."""


def in_devcontainer() -> bool:
    return os.environ.get("IN_DEVCONTAINER") == "1"


def cli() -> list[str]:
    """The devcontainer CLI: on PATH, else the pinned version through npx."""
    if shutil.which("devcontainer"):
        return ["devcontainer"]
    if shutil.which("npx"):
        return ["npx", "--yes", f"@devcontainers/cli@{DEVCONTAINER_CLI_VERSION}"]
    msg = "needs the devcontainer CLI or npx (node) on the host"
    raise DevError(msg)


def capture(*argv: str) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=ROOT)
    if result.returncode != 0:
        msg = f"{' '.join(argv)} failed ({result.returncode}): {result.stderr.strip()}"
        raise DevError(msg)
    return result.stdout.strip()


def project_name() -> str:
    """This checkout's compose project: its directory's name plus a hash of its path."""
    base = re.sub(r"[^a-z0-9_-]", "", ROOT.name.lower()).lstrip("-_") or "repo"
    return f"{base}-{hashlib.sha256(str(ROOT).encode()).hexdigest()[:8]}"


def config_hash() -> str:
    """A hash of every file the dev container is built from."""
    digest = hashlib.sha256()
    for path in sorted({p for pattern in HASHED for p in ROOT.glob(pattern) if p.is_file()}):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def git_common_dir() -> Path:
    """The git directory, which for a worktree lives in its main checkout (outside ROOT)."""
    result = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    return Path(result.stdout.strip()) if result.returncode == 0 else ROOT


def env_file() -> str:
    # DEV_WORKSPACE is the path exactly as the devcontainer CLI names it (no symlinks resolved).
    return (
        f"COMPOSE_PROJECT_NAME={project_name()}\n"
        f"CONFIG_HASH={config_hash()}\n"
        f"DEV_WORKSPACE={ROOT}\n"
        f"DEV_GIT_COMMON={git_common_dir()}\n"
    )


def compose(*argv: str) -> list[str]:
    return ["docker", "compose", "--project-directory", str(ROOT), *argv]


def compose_down(*flags: str, quiet: bool = False) -> None:
    """`compose down` this project, then its old default network.

    compose removes only the networks the current compose.yaml declares: a checkout whose `dev` now
    runs on Docker's default bridge (no db or web) would keep the network it made before, and each
    takes one of the daemon's few address pools
    (https://github.com/Richard-Lynch/template-core/issues/193). Best effort: gone already, or
    still in use by a container compose does not know about.
    """
    out = sys.stderr if quiet else None
    subprocess.run(compose("down", *flags), check=True, stdout=out, stderr=out, cwd=ROOT)
    network = f"{project_name()}_default"
    subprocess.run(["docker", "network", "rm", network], capture_output=True, check=False)


def dev_container() -> dict[str, str] | None:
    """The labels of this project's dev container, running or stopped, if there is one."""
    ids = capture(
        "docker",
        "ps",
        "--all",
        "--quiet",
        "--filter",
        f"label=com.docker.compose.project={project_name()}",
        "--filter",
        "label=com.docker.compose.service=dev",
    ).split()
    if not ids:
        return None
    labels = json.loads(capture("docker", "inspect", ids[0]))[0]["Config"]["Labels"]
    return labels or {}


def env() -> None:
    """Write .env, make the shared volumes, and drop a stale dev container so it is rebuilt."""
    path = ROOT / ".env"
    body = env_file()
    if not path.is_file() or path.read_text() != body:
        path.write_text(body)
    for volume in SHARED_VOLUMES:
        capture("docker", "volume", "create", volume)
    labels = dev_container()
    if labels is None:
        return
    stale = labels.get("config_hash") != config_hash()
    # Started by `docker compose up` rather than the devcontainer CLI: `exec` can't find it (S1).
    foreign = "devcontainer.local_folder" not in labels
    if stale or foreign:
        why = "its config changed" if stale else "it was not started by the devcontainer CLI"
        print(f"dev.py: recreating the dev container ({why})", file=sys.stderr)
        compose_down("--remove-orphans", quiet=True)


def container_id() -> str | None:
    """This checkout's running devcontainer, if any."""
    label = f"label=devcontainer.local_folder={ROOT}"
    ids = capture("docker", "ps", "--quiet", "--filter", label)
    return ids.splitlines()[0] if ids else None


def up() -> None:
    """Start the devcontainer if it is not running. Progress goes to stderr: stdout stays clean."""
    env()
    if container_id():
        return
    argv = [*cli(), "up", "--workspace-folder", str(ROOT)]
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=sys.stderr, check=False)
    if result.returncode != 0:
        msg = f"devcontainer up failed ({result.returncode})"
        raise DevError(msg)


def run(command: list[str]) -> int:
    """Run ``command`` in the devcontainer and return its exit code."""
    if not command:
        msg = "nothing to run"
        raise DevError(msg)
    if in_devcontainer():
        return subprocess.run(command, check=False).returncode
    up()
    env = [f"--remote-env={name}={os.environ[name]}" for name in GIT_ENV if name in os.environ]
    with tempfile.TemporaryDirectory(prefix="dev-run-", dir=git_common_dir()) as scratch:
        status = Path(scratch) / "status"
        env.append(f"--remote-env=DEV_RUN_STATUS={status}")
        argv = [*cli(), "exec", "--workspace-folder", str(ROOT), *env, *EXIT_STATUS, *command]
        returncode = subprocess.run(argv, check=False).returncode
        if status.is_file():
            return int(status.read_text())
    if returncode != 0:
        return returncode  # the CLI's own failure: no container, no such command
    msg = f"{command[0]} never reported its exit status: the devcontainer's output was cut short"
    raise DevError(msg)


def down() -> None:
    env()
    compose_down("--remove-orphans")


def clean() -> None:
    """Remove everything this checkout made in Docker.

    Its compose project (containers, network, its volumes, the images it built) and the images
    the devcontainer CLI layered on them, plus images labelled for this checkout. Shared caches (the
    uv-cache and pnpm-store volumes, the build cache) stay.
    """
    env()
    images: set[str] = set()
    project = f"label=com.docker.compose.project={project_name()}"
    for cid in capture("docker", "ps", "--all", "--quiet", "--filter", project).split():
        image = json.loads(capture("docker", "inspect", cid))[0]["Config"]["Image"]
        images |= {image, image.removesuffix("-uid")}
    compose_down("--volumes", "--rmi", "local", "--remove-orphans", quiet=True)
    images.add(f"{project_name()}-dev")
    checkout = f"label={CHECKOUT_LABEL}={ROOT}"
    images |= set(capture("docker", "images", "--quiet", "--filter", checkout).split())
    for name in sorted(images):
        exists = ["docker", "image", "inspect", name]
        if subprocess.run(exists, capture_output=True, check=False).returncode != 0:
            continue  # by name or by id: already gone (or never built)
        # Best effort: an image another container still uses stays, and says so.
        result = subprocess.run(
            ["docker", "image", "rm", name], capture_output=True, text=True, check=False
        )
        note = "removed" if result.returncode == 0 else f"kept ({result.stderr.strip()})"
        print(f"image {name}: {note}")


def urls() -> None:
    """Print where each published dev port of this checkout's services is reachable on the host."""
    project = os.environ.get("CHECKOUT_ID", "") if in_devcontainer() else project_name()
    label = f"label=com.docker.compose.project={project}"
    ids = capture("docker", "ps", "--quiet", "--filter", label).split()
    if not ids:
        msg = "the devcontainer is not running: `make up`"
        raise DevError(msg)
    services = json.loads(capture("docker", "inspect", *ids))
    for port, what in DEV_PORTS.items():
        for service in services:
            for binding in (service["NetworkSettings"]["Ports"] or {}).get(f"{port}/tcp") or []:
                print(f"{what}: http://{binding['HostIp'] or '127.0.0.1'}:{binding['HostPort']}")


def quietly(*command: str) -> bool:
    """Run in the devcontainer with all output on stderr; True on success.

    stdin is /dev/null: it belongs to the MCP client, and a `devcontainer exec` would read it.
    """
    argv = [sys.executable, str(Path(__file__).resolve()), "run", *command]
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=sys.stderr, check=False)
    return result.returncode == 0


def mcp() -> None:
    """Bridge stdio to this checkout's MCP server, starting the devcontainer and server if needed.

    The command in `.mcp.json` is the same in every checkout and worktree; no host port is
    involved, so parallel checkouts never reach each other. stdout carries the MCP protocol only.
    """

    def healthy() -> bool:
        return quietly("curl", "--silent", "--fail", "--output", "/dev/null", f"{APP_URL}/healthz")

    up()
    if not healthy():
        print("starting the dev server (`make serve`) in the devcontainer", file=sys.stderr)
        quietly("bash", "-c", "setsid nohup make serve > /tmp/serve.log 2>&1 < /dev/null &")
        deadline = time.monotonic() + MCP_START_TIMEOUT_S
        while not healthy():
            if time.monotonic() > deadline:
                msg = f"dev server not healthy after {MCP_START_TIMEOUT_S}s: see /tmp/serve.log"
                raise DevError(msg)
            time.sleep(1)
    bridge = ["uv", "--directory", "python", "run", "fastmcp", "run", f"{APP_URL}/mcp"]
    argv = [*cli(), "exec", "--workspace-folder", str(ROOT), *bridge, "--no-banner"]
    os.execvp(argv[0], argv)


def devkit_ref() -> str:
    """The devkit-core commit the dev image installs."""
    found = DEVKIT_PIN.search((ROOT / ".devcontainer" / "Dockerfile").read_text())
    if found is None:
        msg = ".devcontainer/Dockerfile has no `ARG DEVKIT_CORE_REF=<sha>`"
        raise DevError(msg)
    return found.group(1)


def host_dk(args: list[str]) -> None:
    """Run `dk` on the host through uvx, at the dev image's pin (cached after the first run)."""
    if not shutil.which("uvx"):
        msg = "needs uv (uvx) on the host"
        raise DevError(msg)
    source = f"git+{DEVKIT_CORE}@{devkit_ref()}#subdirectory=python"
    os.execvp("uvx", ["uvx", "--from", source, "--python", "3.14", "dk", *args])


def step(what: str, *argv: str) -> None:
    """A bootstrap step on the host: say it, run it, stop on failure."""
    print(f"bootstrap: {what}", file=sys.stderr)
    if subprocess.run(argv, check=False, cwd=ROOT).returncode != 0:
        msg = f"{what} failed: fix it and run `make bootstrap` again (done steps are skipped)"
        raise DevError(msg)


def answer(name: str) -> str:
    """A top-level answer from .copier-answers.yml (a plain `key: value` line; stdlib only)."""
    text = (ROOT / ".copier-answers.yml").read_text()
    found = re.search(rf"^{re.escape(name)}: *(.+)$", text, re.MULTILINE)
    if found is None:
        msg = f".copier-answers.yml has no {name}"
        raise DevError(msg)
    return found.group(1).strip().strip("'\"")


def push_workflows() -> set[str]:
    """The names of the workflows a push to main starts.

    Each `.github/workflows/*.yml` whose `on:` has `push:` and no path filter (stdlib only: the
    rendered files are plain YAML in one layout).
    """
    names: set[str] = set()
    for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        name, block, pushes, filtered = path.stem, None, False, False
        for line in path.read_text().splitlines():
            if top := re.match(r"^([A-Za-z_]+):\s*(.*?)\s*$", line):
                block = top.group(1)
                if block == "name" and top.group(2):
                    name = top.group(2).strip("'\"")
                elif block == "on" and re.search(r"\bpush\b", top.group(2)):
                    pushes = True  # `on: push` or `on: [push, ...]`
            elif block == "on" and re.match(r"^\s+push:", line):
                pushes = True
            elif block == "on" and pushes and re.match(r"^\s+paths(-ignore)?:", line):
                filtered = True
        if pushes and not filtered:
            names.add(name)
    return names


def ci_runs(sha: str, expected: set[str]) -> list[dict[str, Any]]:
    """Every workflow run on ``sha``, once GitHub has started one for each expected workflow."""
    deadline = time.monotonic() + CI_APPEAR_TIMEOUT_S
    fields = "databaseId,workflowName,headSha,status,conclusion,url"
    while True:
        out = capture("gh", "run", "list", "--commit", sha, "--json", fields)
        runs = [r for r in json.loads(out or "[]") if r.get("headSha", sha) == sha]
        missing = expected - {r["workflowName"] for r in runs}
        if runs and not missing:
            return runs
        if time.monotonic() > deadline:
            what = ", ".join(sorted(missing)) if missing else "any workflow"
            msg = f"no CI run started for {sha[:12]} within {CI_APPEAR_TIMEOUT_S}s: {what}"
            raise DevError(msg)
        time.sleep(CI_POLL_S)


def run_state(run_id: str) -> dict[str, Any]:
    """A run's status, conclusion, url and jobs (`gh run view`)."""
    fields = "databaseId,workflowName,headSha,status,conclusion,url,attempt,jobs"
    return json.loads(capture("gh", "run", "view", run_id, "--json", fields))


def finished(run_ids: list[str], attempts: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Wait until every run has completed; a run still going at the deadline is a failure.

    For a rerun, ``attempts`` holds each run's attempt before it: an older one is not done.
    """
    deadline = time.monotonic() + CI_FINISH_TIMEOUT_S
    past = attempts or {}
    while True:
        states = [run_state(i) for i in run_ids]
        going = [
            s
            for s in states
            if s["status"] != "completed"
            or s.get("attempt", 1) <= past.get(str(s["databaseId"]), 0)
        ]
        if not going:
            return states
        if time.monotonic() > deadline:
            names = ", ".join(f"{s['workflowName']} {s['url']}" for s in going)
            msg = f"CI did not finish within {CI_FINISH_TIMEOUT_S}s: {names}"
            raise DevError(msg)
        time.sleep(CI_POLL_S)


def only_cache_failed(state: dict[str, Any]) -> bool:
    """Did this run fail in the image-cache job alone, with every other job green?"""
    jobs = state.get("jobs") or []
    red = [j for j in jobs if j.get("conclusion") not in CI_GREEN]
    return bool(red) and all(j.get("name", "").endswith(CI_RETRY_JOB) for j in red)


def wait_for_ci(sha: str) -> None:
    """Wait for every workflow run on the bootstrap commit; fail naming each one that is not green.

    A run whose only failure is the image-cache push is rerun once (its failed job only), since
    ghcr can refuse a new repo's first push; any other failure, a timeout or a run on another
    commit stays a failure.
    """
    print("bootstrap: wait for every CI run on the first commit", file=sys.stderr)
    runs = ci_runs(sha, push_workflows())
    states = finished([str(r["databaseId"]) for r in runs])
    retried = [s for s in states if s["conclusion"] not in CI_GREEN and only_cache_failed(s)]
    for state in retried:
        print(f"bootstrap: rerun {CI_RETRY_JOB} in {state['url']}", file=sys.stderr)
        capture("gh", "run", "rerun", str(state["databaseId"]), "--failed")
    if retried:
        attempts = {str(s["databaseId"]): s.get("attempt", 1) for s in retried}
        again = {s["databaseId"]: s for s in finished(list(attempts), attempts)}
        states = [again.get(s["databaseId"], s) for s in states]
    red = [s for s in states if s["conclusion"] not in CI_GREEN or s.get("headSha", sha) != sha]
    if red:
        names = "; ".join(f"{s['workflowName']} {s['conclusion']}: {s['url']}" for s in red)
        msg = f"CI is not green for {sha[:12]}: {names}"
        raise DevError(msg)
    names = ", ".join(sorted(s["workflowName"] for s in states))
    print(f"bootstrap: done: CI is green ({names})", file=sys.stderr)


def succeeds(*argv: str) -> bool:
    """A quiet host query: did it exit 0?"""
    return subprocess.run(argv, check=False, capture_output=True, cwd=ROOT).returncode == 0


def bootstrap(args: list[str]) -> None:
    """Lifecycle L1 after `uvx copier copy`: from a fresh copy to a repo on GitHub with green CI.

    git init, `make up` (postCreate `make setup` installs the hooks and writes python/uv.lock), the
    first commit (the hooks run in the devcontainer), then unless --local: `gh repo create` (private
    unless --public) and push, `make repo-apply`, and wait for every CI run on that commit. A step
    already done is skipped, so after a failure `make bootstrap` again resumes.
    """
    if unknown := set(args) - {"--local", "--public"}:
        msg = f"unknown option(s) {sorted(unknown)}: --local (no GitHub), --public"
        raise DevError(msg)
    if not (ROOT / ".git").exists():
        step("git init", "git", "init", "--quiet", "--initial-branch=main")
    up()
    if not succeeds("git", "rev-parse", "--verify", "--quiet", "HEAD"):
        step("stage the copy", "git", "add", "--all")
        message = "chore: generate from template-core"
        step("first commit (the hooks run)", "git", "commit", "--quiet", "--message", message)
    if "--local" in args:
        print("bootstrap: done; `make bootstrap` again publishes to GitHub", file=sys.stderr)
        return
    if succeeds("git", "remote", "get-url", "origin"):
        step("push", "git", "push", "--quiet", "--set-upstream", "origin", "HEAD")
    else:
        visibility = "--public" if "--public" in args else "--private"
        create = ("gh", "repo", "create", answer("project_name"), visibility, "--source", ".")
        step("create the GitHub repo and push", *create, "--push")
    myself = str(Path(__file__).resolve())
    step("apply the repo settings", sys.executable, myself, "dk", "repo", "apply")
    wait_for_ci(capture("git", "rev-parse", "HEAD"))


def main(argv: list[str]) -> int:
    match argv:
        case ["env"]:
            env()
        case ["run", *command]:
            return run(command)
        case ["up"]:
            up()
        case ["down"]:
            down()
        case ["clean"]:
            clean()
        case ["urls"]:
            urls()
        case ["mcp"]:
            mcp()
        case ["dk", *args]:
            host_dk(args)
        case ["bootstrap", *args]:
            bootstrap(args)
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except DevError as error:
        sys.exit(f"dev.py: {error}")
