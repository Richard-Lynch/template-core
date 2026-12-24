"""The host bridge (make/bridge.mk): what `make <target>` on the host hands tools/dev.py.

Friction #17's regression test: quoted ARGS (and any variable) reach the devcontainer verbatim.
"""

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from tests.kit.docker import host_env
from tests.kit.render import commit, git, render

STUB = """import json, sys
print(json.dumps(sys.argv[1:]))
"""


@pytest.fixture(scope="module")
def host_checkout(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rendered repo whose tools/dev.py only reports the command it was asked to run."""
    out = render(tmp_path_factory.mktemp("bridge") / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    return out


def on_host(out: Path, *argv: str) -> list[str]:
    result = subprocess.run(
        ["make", *argv], cwd=out, env=host_env(), capture_output=True, text=True, check=True
    )
    forwarded = json.loads(result.stdout)
    assert isinstance(forwarded, list)
    return forwarded


@pytest.mark.parametrize(
    "value",
    ["-k 'a and b'", 'x "double" y', "it's $0 $(rm -rf /) `id`", "--flag=a\\b"],
    ids=["single-quotes", "double-quotes", "dollar-and-backticks", "backslash"],
)
def test_variables_reach_the_devcontainer_verbatim(host_checkout: Path, value: str) -> None:
    assert on_host(host_checkout, "test", f"ARGS={value}") == [
        "run",
        "make",
        "test",
        f"ARGS={value}",
    ]


def test_every_forwarded_variable_is_passed(host_checkout: Path) -> None:
    forwarded = on_host(host_checkout, "module", "NAME=notes", "DESCRIPTION=Notes.", "MODULE=x")
    assert forwarded == ["run", "make", "module", "NAME=notes", "DESCRIPTION=Notes.", "MODULE=x"]


def test_host_targets_run_on_the_host(host_checkout: Path) -> None:
    assert on_host(host_checkout, "urls") == ["urls"]
    assert on_host(host_checkout) == ["run", "make", "help"]  # `make` alone


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ARGS", "tests/test_bridge.py -n 0"),
        ("MAKEFLAGS", r" -- ARGS=tests/test_bridge.py\ -n\ 0"),
        ("GNUMAKEFLAGS", "--dry-run"),
        ("PYTHON", "3.13"),
        ("VERSION", "v0.0.0"),
    ],
)
def test_the_make_running_these_tests_is_not_seen(
    host_checkout: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """`make test ARGS=...` leaves these to its children; each alone would change the answer
    (https://github.com/Richard-Lynch/template-core/issues/296)."""
    monkeypatch.setenv(name, value)
    assert on_host(host_checkout, "module", "NAME=x") == ["run", "make", "module", "NAME=x"]


def test_makefiles_the_caller_adds_are_not_read(
    host_checkout: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    extra = tmp_path / "extra.mk"
    extra.write_text("ARGS := extra\n")
    monkeypatch.setenv("MAKEFILES", str(extra))
    assert on_host(host_checkout, "test") == ["run", "make", "test"]


PROJECT_MK = """\
HOST_TARGETS += hello
.PHONY: hello
hello: ## host: say where it runs
	@echo '["hello", "on the host"]'

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: seed
seed: ## load example data
	@echo seeding
endif
"""


def test_a_project_host_target_runs_on_the_host(tmp_path: Path) -> None:
    """project.mk comes before the bridge, so its HOST_TARGETS reach it (L5's `make release`)."""
    out = render(tmp_path / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    (out / "project.mk").write_text(PROJECT_MK)
    assert on_host(out, "hello") == ["hello", "on the host"]
    assert on_host(out, "seed") == ["run", "make", "seed"]  # its devcontainer target is bridged


def test_project_mk_on_the_host_is_warning_free(tmp_path: Path) -> None:
    out = render(tmp_path / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    (out / "project.mk").write_text(PROJECT_MK)
    result = subprocess.run(
        ["make", "seed"], cwd=out, env=host_env(), capture_output=True, text=True, check=True
    )
    assert "warning" not in result.stderr.lower(), result.stderr


# --- IS_HEADLESS_HOOK (https://github.com/Richard-Lynch/template-core/issues/206) -----------------

# Docker as files next to the script: `all` and `running` are what `ps` lists, `inspect` the dev
# container; `down` and `slow` are a daemon that isn't there or doesn't answer. Both fakes log.
FAKE_DOCKER = """#!/bin/sh
cd "$(dirname "$0")" || exit 99
echo "docker $*" >> log
[ -e down ] && { echo "Cannot connect to the Docker daemon." >&2; exit 1; }
[ -e slow ] && exec sleep 60
case "$*" in
  "ps --all"*) cat all ;;
  ps*) cat running ;;
  inspect*) cat inspect ;;
esac
"""
# The bridged command is only logged: it "passes".
FAKE_CLI = """#!/bin/sh
echo "devcontainer $*" >> "$(dirname "$0")/log"
for arg; do
  case "$arg" in --remote-env=DEV_RUN_STATUS=*) echo 0 > "${arg#*STATUS=}" ;; esac
done
"""


class Host:
    """A rendered repo on a host with a proven devkit-core pin and a stand-in for Docker."""

    def __init__(self, tmp: Path) -> None:
        self.out = render(tmp / "demo-proj")
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, script in {"docker": FAKE_DOCKER, "devcontainer": FAKE_CLI}.items():
            (self.bin / name).write_text(script)
            (self.bin / name).chmod(0o755)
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

    def container(self, state: str) -> None:
        """The dev container is `running`, `stopped`, `absent`, `stale` or `foreign`; or Docker
        itself is `down` or `slow`."""
        labels = {"config_hash": self.config_hash, "devcontainer.local_folder": str(self.out)}
        if state == "stale":
            labels["config_hash"] = "old"
        if state == "foreign":
            del labels["devcontainer.local_folder"]
        (self.bin / "inspect").write_text(json.dumps([{"Config": {"Labels": labels}}]))
        (self.bin / "all").write_text("" if state == "absent" else "c1\n")
        (self.bin / "running").write_text("" if state in {"absent", "stopped"} else "c1\n")
        if state in {"down", "slow"}:
            (self.bin / state).touch()

    def run(self, *argv: str, headless: bool = True) -> tuple[int, str, list[str]]:
        """Run ``argv``: its exit code, its stderr, and what it asked of Docker and the CLI."""
        log = self.bin / "log"
        log.write_text("")
        env = self.env | ({"IS_HEADLESS_HOOK": "1"} if headless else {})
        done = subprocess.run(
            argv, cwd=self.out, env=env, capture_output=True, text=True, check=False
        )
        return done.returncode, done.stderr, log.read_text().splitlines()


@pytest.fixture
def fake_host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def assert_refused(result: tuple[int, str, list[str]], why: str) -> None:
    """One line with the reason and the command to run, and Docker was only asked."""
    code, stderr, asked = result
    assert code != 0
    (line,) = (ln for ln in stderr.splitlines() if ln.startswith("dev.py: "))
    assert why in line
    assert "run `make up`" in line
    assert "Traceback" not in stderr
    assert [a for a in asked if not a.startswith(("docker ps ", "docker inspect "))] == []


@pytest.mark.parametrize(
    ("state", "why"),
    [
        ("absent", "isn't running"),
        ("stopped", "isn't running"),
        ("stale", "its config changed"),
        ("foreign", "not started by the devcontainer CLI"),
        ("down", "Cannot connect to the Docker daemon"),
        ("slow", "no answer in 3s"),
    ],
)
def test_a_headless_caller_never_waits_for_a_container(
    fake_host: Host, state: str, why: str
) -> None:
    """Any bridged target, and `make up` itself, fail at once and leave everything as it was."""
    fake_host.container(state)
    for target in ("fix", "a-target-of-the-project", "up"):
        started = time.monotonic()
        assert_refused(fake_host.run("make", target), why)
        assert time.monotonic() - started < 30  # `slow` sleeps for 60; a busy runner is slow too
    assert not (fake_host.out / ".env").exists()


def test_a_headless_caller_uses_a_ready_container(fake_host: Host) -> None:
    code, stderr, asked = fake_host.run("make", "fix")
    assert code == 0, stderr
    assert asked[-1].startswith("devcontainer exec ")
    assert asked[-1].endswith(" make fix")


def test_without_the_variable_the_container_is_started(fake_host: Host) -> None:
    fake_host.container("absent")
    code, stderr, asked = fake_host.run("make", "fix", headless=False)
    assert code == 0, stderr
    assert [a.split()[1] for a in asked if a.startswith("devcontainer ")] == ["up", "exec"]


def test_a_headless_commit_or_push_is_refused_not_unchecked(fake_host: Host) -> None:
    """git's hooks are gates: without a container to check in, nothing gets through."""
    out, remote = fake_host.out, fake_host.out.parent / "remote.git"
    head = commit(out)
    git(out, "init", "--quiet", "--bare", str(remote))
    git(out, "config", "core.hooksPath", ".githooks")
    git(out, "config", "user.name", "t")
    git(out, "config", "user.email", "t@example.com")
    commands = {
        "commit": ("git", "commit", "--quiet", "--allow-empty", "-m", "x"),
        "push": ("git", "push", "--quiet", str(remote), "HEAD:refs/heads/main"),
    }
    fake_host.container("absent")
    for argv in commands.values():
        assert_refused(fake_host.run(*argv), "isn't running")
    assert git(out, "rev-parse", "HEAD").strip() == head
    assert git(remote, "for-each-ref") == ""
    fake_host.container("running")
    for argv in commands.values():
        code, stderr, asked = fake_host.run(*argv)
        assert code == 0, stderr
        assert " prek hook-impl " in asked[-1]


def test_the_documented_claude_hook_never_blocks(fake_host: Host) -> None:
    """A failed make exits 2, which Claude Code takes as "block this call"."""
    doc = (fake_host.out / "docs" / "template" / "core.md").read_text()
    settings = json.loads(doc.partition("```json\n")[2].partition("```")[0])
    ((hook,),) = (entry["hooks"] for entry in settings["hooks"]["PreToolUse"])
    assert hook["timeout"] == 60
    fake_host.env["CLAUDE_PROJECT_DIR"] = str(fake_host.out)
    fake_host.container("absent")
    code, stderr, asked = fake_host.run("sh", "-c", hook["command"], headless=False)
    assert code == 0
    assert_refused((1, stderr, asked), "isn't running")
