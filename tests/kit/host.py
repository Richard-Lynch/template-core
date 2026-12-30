"""A rendered repo on a host without Docker: stand-ins answer for `docker` and `devcontainer`."""

import contextlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from tests.kit.docker import host_env
from tests.kit.render import render

# Docker as files next to the script: `all`, `running` and `listed` (paused ones too) are what `ps`
# lists, `inspect` the dev container; with `down`, `slow` or `sluggish` the daemon isn't there,
# doesn't answer (`waiting` gets the id of each process that waits for it), or takes 2 seconds a
# call. Both fakes log.
#
# A command that `tools/dev.py` bridges is a `docker exec` with an environment file (never an
# argument): here it is handed on to the stand-in `devcontainer` beside this script as that CLI's
# `exec` with the same --remote-env, so what the CLI's stand-ins do (log, report a status, really
# run) is the one place for both. The user's shell's environment (the probe) is a fixed answer.
FAKE_DOCKER = """#!/bin/sh
home=$PWD
cd "$(dirname "$0")" || exit 99
echo "docker $*" >> log
[ -e down ] && { echo "Cannot connect to the Docker daemon." >&2; exit 1; }
[ -e slow ] && { echo $$ >> waiting; exec sleep 100; }
[ -e sluggish ] && sleep 2
case "$*" in # the bridged command, and the user's shell's environment
  "exec "*"cat /proc/self/environ"*)
    for arg; do
      mark=$arg
      case "$arg" in --env=*) labelled=${arg#--env=} ;; esac
    done
    # a startup file that never ends, in a process of its own that carries the call's mark
    # The client (this) and the process in the container are two, as the daemon makes them: ending
    # the client leaves that, until `stop` finds it by the mark.
    # The process is Python, which runs no other program: its command line is whole from the start
    # to its end, and it notes its own pid (`setsid` may fork, so the pid of the one started is not
    # it). Whoever finds the pid file can rely on that pid at once, and ending the pid ends it all.
    # The client waits for the file, then for the process to end.
    if [ -e blocked ]; then
      noting='import os, time
open("probe.pid.new", "w").write(f"{os.getpid()}\\n")
os.replace("probe.pid.new", "probe.pid")
time.sleep(100)'
      (setsid env "$labelled" python3 -c "$noting" </dev/null >/dev/null 2>&1 &)
      until [ -s probe.pid ]; do sleep 0.01; done
      while [ -n "$(cat "/proc/$(cat probe.pid)/cmdline" 2>/dev/null)" ]; do sleep 0.05; done
      exit 0
    fi
    printf 'a profile says hello\\n%sPROBED=yes\\0%s' "$mark" "$mark"
    exit 0 ;;
  "exec "*"--env-file "*)
    shift
    while :; do
      case "$1" in
        --interactive|--tty) shift ;;
        --user|--workdir) shift 2 ;;
        --env-file) envfile=$2; shift 2 ;;
        --env) n=$((${n:-0} + 1)); printf '%s' "$2" > "inline.$n"; shift 2 ;;
        *) break ;;
      esac
    done
    shift
    while IFS= read -r line; do set -- "--remote-env=$line" "$@"; done < "$envfile"
    for f in inline.*; do
      [ -e "$f" ] || continue
      value=$(cat "$f"; echo x); value=${value%x}
      set -- "--remote-env=$value" "$@"; rm "$f"
    done
    bin=$PWD
    cd "$home" || exit 99
    exec "$bin/devcontainer" exec --workspace-folder x "$@" ;;
esac
case "$*" in
  "ps --all"*) cat all ;;
  *status=running*) cat running ;;
  ps*) cat listed ;;
  inspect*) cat inspect ;;
esac
"""
# Or `docker exec` really runs its command, here.
RUNNING_DOCKER = FAKE_DOCKER.replace(
    'case "$*" in\n',
    """case "$*" in
  exec*)
    shift
    while :; do
      case "$1" in
        --interactive) shift ;;
        --env=*) export "${1#--env=}"; shift ;;
        *) break ;;
      esac
    done
    shift
    IN_DEVCONTAINER=1 exec "$@" ;;
""",
)
# The bridged command is only logged: it "passes".
FAKE_CLI = """#!/bin/sh
echo "devcontainer $*" >> "$(dirname "$0")/log"
for arg; do
  case "$arg" in --remote-env=DEV_RUN_STATUS=*) echo 0 > "${arg#*STATUS=}" ;; esac
done
"""
# Or it really runs, here, in a session of its own as in the container; signals to the CLI don't
# reach it, and it isn't the CLI's child, as the daemon starts it. It has this host's environment,
# but for the variables that HOST_ONLY names.
RUNNING_CLI = f"""#!{sys.executable}
import os, signal, subprocess, sys
from pathlib import Path
signal.signal(signal.SIGINT, signal.SIG_DFL)
Path(__file__).with_name("cli.pid").write_text(str(os.getpid()))
args = sys.argv[sys.argv.index("--workspace-folder") + 2 :]
env = os.environ | {{"IN_DEVCONTAINER": "1"}}
for name in env.pop("HOST_ONLY", "").split():
    env.pop(name, None)
while args[0].startswith("--remote-env="):
    name, _, value = args.pop(0).removeprefix("--remote-env=").partition("=")
    env[name] = value
result, daemon = os.pipe()
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        code = subprocess.Popen(args, env=env, start_new_session=True).wait()
        os.write(daemon, str(code).encode())
    os._exit(0)
os.close(daemon)
sys.exit(int(os.read(result, 9) or 1))
"""
# `ps -A -o pid=,ppid=`, which every host has and the devcontainer, where these tests run, hasn't.
FAKE_PS = f"""#!{sys.executable}
from pathlib import Path
for process in Path("/proc").glob("[0-9]*"):
    try:
        print(process.name, (process / "stat").read_text().rpartition(")")[2].split()[1])
    except OSError:
        pass  # it has ended
"""


# 1Password's CLI, for tests that name their own with `Host.program`: never the real one. It answers
# `op read` with the file `op-value` beside it, or as 1Password's does when it can't: exit 1, a line
# on stderr. With `op-says-nothing` its prompt is never answered; with `op-lingers` a process that
# it leaves behind keeps its output open.
FAKE_OP = """#!/bin/sh
cd "$(dirname "$0")" || exit 99
echo "op $*" >> op.log
[ -e op-says-nothing ] && { echo $$ > op.pid; exec sleep 100; }
[ -e op-leaks ] && { cat op-value; echo "[ERROR] can't print $(cat op-value)" >&2; exit 1; }
[ -e op-refuses ] && { echo "[ERROR] $(cat op-refuses)" >&2; exit 1; }
[ -e op-lingers ] && sleep 20 &
[ -e op-value ] || printf 'made-up'
[ -e op-value ] && cat op-value
exit 0
"""


class Host:
    """A rendered repo on a host with a proven devkit-core pin and a stand-in for Docker."""

    def __init__(self, tmp: Path) -> None:
        self.out = render(tmp / "demo-proj")
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.program("docker", FAKE_DOCKER)
        self.program("devcontainer", FAKE_CLI)
        if not shutil.which("ps"):
            self.program("ps", FAKE_PS)
        spec = importlib.util.spec_from_file_location("dev", self.out / "tools" / "dev.py")
        assert spec is not None
        assert spec.loader is not None
        dev = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dev)
        self.config_hash = dev.config_hash()
        pin = dev.DEVKIT_PIN.search((self.out / ".devcontainer" / "Dockerfile").read_text())
        proven = tmp / "home" / dev.DEVKIT_VERIFIED
        proven.parent.mkdir(parents=True)
        proven.write_text(f"{dev.DEVKIT_CORE} {pin[1]} {pin[2]}\n")
        self.env = {k: v for k, v in host_env().items() if not k.startswith("GIT_")} | {
            "HOME": str(tmp / "home"),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
        }
        self.container("running")

    def program(self, name: str, script: str) -> None:
        """Put ``script`` first on the host's PATH, as ``name``."""
        (self.bin / name).write_text(script)
        (self.bin / name).chmod(0o755)

    def limit(self, name: str, value: int | str) -> None:
        """Shorten one of dev.py's limits, or change another constant of one line."""
        path = self.out / "tools" / "dev.py"
        lines = path.read_text().splitlines()
        (old,) = (line for line in lines if line.startswith(f"{name} = "))
        path.write_text(path.read_text().replace(old, f"{name} = {value!r}"))

    def container(self, state: str) -> None:
        """The dev container is `running`, `paused`, `stopped`, `absent`, `stale` or `foreign`; or
        it is running and Docker itself is `down`, `slow` or `sluggish`."""
        labels = {
            "config_hash": self.config_hash,
            "devcontainer.local_folder": str(self.out),
            "devcontainer.config_file": str(self.out / ".devcontainer" / "devcontainer.json"),
            "devcontainer.metadata": json.dumps([{"remoteUser": "dev"}]),
        }
        if state == "stale":
            labels["config_hash"] = "old"
        if state == "foreign":
            del labels["devcontainer.local_folder"]
        (self.bin / "inspect").write_text(
            json.dumps(
                [
                    {
                        "Id": "c1",
                        "State": {
                            "Status": {"paused": "paused", "stopped": "exited"}.get(
                                state, "running"
                            )
                        },
                        "Config": {"Labels": labels, "User": "dev", "Env": ["PATH=/bin"]},
                    }
                ]
            )
        )
        (self.bin / "all").write_text("" if state == "absent" else "c1\n")
        gone = state in {"absent", "stopped"}
        (self.bin / "listed").write_text("" if gone else "c1\n")
        (self.bin / "running").write_text("" if gone or state == "paused" else "c1\n")
        if state in {"down", "slow", "sluggish"}:
            (self.bin / state).touch()

    def waiting(self) -> list[int]:
        """The processes that wait for a `slow` Docker, or that a test's own program put there."""
        noted = self.bin / "waiting"
        found = []
        for line in noted.read_text().splitlines(keepends=True) if noted.is_file() else ():
            if not line.endswith("\n"):
                continue  # it is being written
            with contextlib.suppress(OSError):  # it has ended
                os.kill(int(line), 0)
                proc = Path("/proc", line.strip(), "cmdline")
                if not Path("/proc").is_dir() or proc.read_bytes():  # empty: nobody has reaped it
                    found.append(int(line))
        return found

    def run(self, *argv: str, headless: bool = True) -> tuple[int, str, list[str]]:
        """Run ``argv``: its exit code, its stderr, and what it asked of Docker and the CLI.

        A run that waits for `slow` (100 seconds a call) is killed, its children too, and fails.
        """
        log = self.bin / "log"
        log.write_text("")
        env = self.env | ({"IS_HEADLESS_HOOK": "1"} if headless else {})
        pipe = subprocess.PIPE
        with subprocess.Popen(
            argv, cwd=self.out, env=env, stdout=pipe, stderr=pipe, text=True, start_new_session=True
        ) as process:
            try:
                _, stderr = process.communicate(timeout=45)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                raise
        return process.returncode, stderr, log.read_text().splitlines()
