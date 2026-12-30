"""The host bridge (make/bridge.mk): what `make <target>` on the host hands tools/dev.py.

Friction #17's regression test: quoted ARGS (and any variable) reach the devcontainer verbatim.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.kit.docker import host_env
from tests.kit.gate import make
from tests.kit.host import FAKE_CLI, FAKE_DOCKER, RUNNING_CLI, Host
from tests.kit.render import commit, git, render
from tests.kit.signals import assert_make_signalled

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


# --- make run (https://github.com/Richard-Lynch/template-core/issues/289) -------------------------

SHOW = "python3 -c 'import sys; print(*sys.argv[1:], sep=\"|\")' "
TYPED = {  # what is in ARGS: what the command prints
    "python3 -c 'print(1)'": "1",
    SHOW + "'a  b' \"it's\" '\"c\"' d\\ e": 'a  b|it\'s|"c"|d e',
    SHOW + "'$HOME $1 $$' '$(' '`id`' 'a\\b' '#'": "$HOME $1 $$|$(|`id`|a\\b|#",
    SHOW + "'$(error make read this)'": "$(error make read this)",
    'x=two; echo "$x $(echo three)"': "two three",
    "printf 'b\\na\\n' | sort | tr '\\n' ' '": "a b ",
    'basename "$PWD"': "demo-proj",
    # A make that the command starts gets nothing of this one's.
    "env | grep -cE '^(ARGS|MAKEFLAGS|MFLAGS)=' || true": "0",
}


@pytest.fixture(scope="module")
def running_host(tmp_path_factory: pytest.TempPathFactory) -> Host:
    """A host whose bridged commands really run."""
    made = Host(tmp_path_factory.mktemp("running"))
    (made.bin / "devcontainer").write_text(RUNNING_CLI)
    return made


@pytest.fixture(params=["on the host", "in the devcontainer"])
def anywhere(request: pytest.FixtureRequest, running_host: Host) -> dict[str, Any]:
    """Where `make run` is typed: subprocess's options."""
    inside = {"IN_DEVCONTAINER": "1"} if request.param == "in the devcontainer" else {}
    return {"cwd": running_host.out, "env": running_host.env | inside, "timeout": 60}


@pytest.mark.parametrize("args", TYPED)
def test_make_run_hands_the_shell_what_was_typed(anywhere: dict[str, Any], args: str) -> None:
    done = subprocess.run(
        ["make", "run", f"ARGS={args}"], capture_output=True, text=True, check=False, **anywhere
    )
    assert (done.returncode, done.stdout.removesuffix("\n")) == (0, TYPED[args]), done.stderr


def test_make_run_passes_on_the_streams_and_the_failure(anywhere: dict[str, Any]) -> None:
    argv = ["make", "run", "ARGS=cat; echo no >&2; exit 3"]
    done = subprocess.run(
        argv, input="in\n", capture_output=True, text=True, check=False, **anywhere
    )
    assert done.stdout == "in\n"
    assert done.stderr.startswith("no\n")
    assert done.returncode == 2  # make's own, for any failure
    assert "Error 3" in done.stderr


def test_make_run_passes_on_the_terminal(anywhere: dict[str, Any]) -> None:
    ours, theirs = os.openpty()
    try:
        argv = ["make", "run", "ARGS=[ -t 0 ] && [ -t 1 ] && [ -t 2 ]"]
        streams = {"stdin": theirs, "stdout": theirs, "stderr": theirs}
        assert subprocess.run(argv, check=False, **streams, **anywhere).returncode == 0
    finally:
        os.close(ours)
        os.close(theirs)


def test_make_run_without_a_command_says_so(anywhere: dict[str, Any]) -> None:
    done = subprocess.run(["make", "run"], capture_output=True, text=True, check=False, **anywhere)
    assert done.returncode == 2
    assert "ARGS is required" in done.stderr


def test_a_file_named_run_does_not_shadow_it(running_host: Host, anywhere: dict[str, Any]) -> None:
    (running_host.out / "run").touch()
    done = subprocess.run(
        ["make", "run", "ARGS=echo ran"], capture_output=True, text=True, check=False, **anywhere
    )
    assert done.stdout == "ran\n", done.stderr


OWN_RUN = ".PHONY: run\nrun: ## play\n\t@echo playing\n"
ALIAS = ".PHONY: run other\nrun: other ## play\nother:\n\t@echo playing\n"


@pytest.mark.parametrize(
    "project_mk",
    [
        f"ifeq ($(IN_DEVCONTAINER),1)\n{OWN_RUN}endif\n",
        f"HOST_TARGETS += run\n{OWN_RUN}",
        f"ifeq ($(IN_DEVCONTAINER),1)\n{ALIAS}endif\n",
    ],
    ids=["devcontainer", "host", "alias"],
)
def test_a_projects_own_run_wins(
    running_host: Host, anywhere: dict[str, Any], project_mk: str
) -> None:
    """Without a word from make, whatever the target; the help is the project's too."""
    path = running_host.out / "project.mk"
    seeded = path.read_text()
    path.write_text(project_mk)
    try:
        for argv in (["make", "run"], ["make", "run", "ARGS=false"]):
            done = subprocess.run(argv, capture_output=True, text=True, check=False, **anywhere)
            assert (done.stdout, done.stderr) == ("playing\n", "")
        listed = make(running_host.out, "help")
        assert "warning" not in listed
        assert [ln.split() for ln in listed.splitlines() if ln.split()[:1] == ["run"]] == [
            ["run", "play"]
        ]
    finally:
        path.write_text(seeded)


# --- make urls (https://github.com/Richard-Lynch/template-core/issues/276) ------------------------


def test_urls_starts_nothing_and_both_it_and_help_name_make_up(fake_host: Host) -> None:
    fake_host.container("absent")
    code, stderr, asked = fake_host.run("make", "urls", headless=False)
    assert code != 0
    assert "`make up`" in stderr
    assert [a for a in asked if not a.startswith("docker ps ")] == []
    (line,) = (ln for ln in make(fake_host.out, "help").splitlines() if ln.split()[:1] == ["urls"])
    assert "`make up` first" in line


# --- IS_HEADLESS_HOOK (https://github.com/Richard-Lynch/template-core/issues/206) -----------------


@pytest.fixture
def fake_host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def assert_refused(result: tuple[int, str, list[str]], why: str, fix: str = "make up") -> None:
    """One line with the reason and the command to run, and Docker was only asked."""
    code, stderr, asked = result
    assert code != 0
    (line,) = (ln for ln in stderr.splitlines() if ln.startswith("dev.py: "))
    assert why in line
    assert f"run `{fix}`" in line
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
        assert_refused(fake_host.run("make", target), why)
    assert not (fake_host.out / ".env").exists()


def test_the_three_seconds_are_for_all_the_docker_calls_together(fake_host: Host) -> None:
    """Each call is within the limit, two of them are not: a slower machine changes neither."""
    fake_host.container("sluggish")
    assert_refused(fake_host.run("make", "fix"), "no answer in 3s")


def test_a_paused_container_is_not_ready(fake_host: Host) -> None:
    """Nothing can run in it, and `make up` alone would leave it paused."""
    fake_host.container("paused")
    for target in ("fix", "up"):
        assert_refused(fake_host.run("make", target), "is paused or restarting", "make down up")


def test_a_headless_caller_uses_a_ready_container(fake_host: Host) -> None:
    code, stderr, asked = fake_host.run("make", "fix")
    assert code == 0, stderr
    assert asked[-2].startswith("docker exec ")  # dev.py's own: no CLI of its own in front of it
    assert asked[-1].startswith("devcontainer exec ")  # the stand-in, which the fake hands on to
    assert asked[-1].endswith(" make fix")


def test_a_headless_caller_asks_docker_nothing_more_for_the_command(fake_host: Host) -> None:
    """Its three seconds are those of the readiness check: the container and its settings are
    what that found, and only the shell's environment and the command itself are `docker exec`."""
    code, stderr, asked = fake_host.run("make", "fix")
    assert code == 0, stderr
    docker = [a.split()[1] for a in asked if a.startswith("docker ")]
    assert docker == ["ps", "inspect", "ps", "exec", "exec"]


def test_a_headless_caller_does_not_wait_for_a_shell_that_does_not_start(fake_host: Host) -> None:
    fake_host.limit("HEADLESS_TIMEOUT_S", 1)
    (fake_host.bin / "blocked").touch()
    code, stderr, _ = fake_host.run("make", "fix")
    pid = (fake_host.bin / "probe.pid").read_text().strip()
    with contextlib.suppress(OSError):  # the stand-in's has no `stop` to do it
        os.kill(int(pid), signal.SIGKILL)
    assert code != 0
    assert "didn't start in 1s" in stderr
    assert "IS_HEADLESS_HOOK=1 doesn't wait for that" in stderr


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


# --- a Docker that doesn't answer (https://github.com/Richard-Lynch/template-core/issues/377) -----

SILENT = "dev.py: Docker gave no answer in "


def until(done: Callable[[], object], what: str) -> None:
    deadline = time.monotonic() + 60
    while not done():
        assert time.monotonic() < deadline, f"not in 60s: {what}"
        time.sleep(0.02)


def with_hooks(host: Host) -> None:
    git(host.out, "init", "--quiet")
    git(host.out, "config", "core.hooksPath", ".githooks")
    git(host.out, "config", "user.name", "t")
    git(host.out, "config", "user.email", "t@example.com")


def start(host: Host, *argv: str) -> subprocess.Popen[bytes]:
    """``argv`` in a group of its own, its output in the file `said`."""
    with (host.bin / "said").open("wb") as said:
        return subprocess.Popen(
            argv,
            cwd=host.out,
            env=host.env,
            stdin=subprocess.DEVNULL,
            stdout=said,
            stderr=said,
            start_new_session=True,
        )


@pytest.mark.parametrize(
    "command",
    ["make fix", "make up", "make down", "make clean", "make urls", "git commit --allow-empty -mx"],
)
def test_a_silent_docker_ends_every_command_with_one_line(fake_host: Host, command: str) -> None:
    with_hooks(fake_host)
    fake_host.limit("DOCKER_LIMIT_S", 1)
    fake_host.container("slow")
    code, stderr, asked = fake_host.run(*command.split(), headless=False)
    assert code != 0
    (line,) = (ln for ln in stderr.splitlines() if ln.startswith("dev.py: "))
    assert line.startswith(f"{SILENT}1s: ")
    assert "restart Docker" in line
    assert "Traceback" not in stderr
    assert len(asked) == 1  # and no other question after it
    until(lambda: not fake_host.waiting(), "nothing waits")


def test_a_quick_docker_is_asked_a_few_times_and_not_mentioned(fake_host: Host) -> None:
    """Three questions to be ready (D191), and for the command's `docker exec` none more: the
    container and its settings are those of the readiness check. Then the shell's environment and
    the command itself: no devcontainer CLI of dev.py's own (the stand-in's `devcontainer exec`
    is what the fake `docker exec` hands on to)."""
    code, stderr, asked = fake_host.run("make", "fix", headless=False)
    assert (code, stderr) == (0, "")
    docker = [a.split() for a in asked if a.startswith("docker ")]
    assert [a[1] for a in docker] == ["ps", "inspect", "ps", "exec", "exec"]
    assert "cat /proc/self/environ" in " ".join(docker[3])  # the user's shell's environment
    bridged = docker[4]
    assert "--env-file" in bridged
    assert not any(a.startswith(("--env", "--remote-env")) and "=" in a for a in bridged)
    assert bridged[bridged.index("--user") + 1] == "dev"


def test_an_answer_that_takes_long_is_waited_for_with_a_word(fake_host: Host) -> None:
    fake_host.limit("DOCKER_NOTICE_S", 1)
    fake_host.container("sluggish")
    code, stderr, _ = fake_host.run("make", "fix", headless=False)
    assert code == 0, stderr
    assert "dev.py: Docker hasn't answered yet: waiting" in stderr


# `up` ends once Docker has been asked twice in the meantime.
SLOW_UP = """#!/bin/sh
cd "$(dirname "$0")" || exit 99
[ "$1" = up ] || exec ./cli "$@"
for _ in $(seq 1000); do
  [ "$(grep -cx 'docker ps -q' log)" -ge 2 ] && exit
  sleep 0.05
done
exit 1
"""


def test_a_slow_start_that_works_is_not_cut_off(fake_host: Host) -> None:
    fake_host.limit("DOCKER_LIMIT_S", 5)  # for the stand-in, which answers at once
    fake_host.program("cli", FAKE_CLI)
    fake_host.program("devcontainer", SLOW_UP)
    fake_host.container("absent")
    code, stderr, _ = fake_host.run("make", "fix", headless=False)
    assert code == 0, stderr
    said = [ln for ln in stderr.splitlines() if ln.startswith("dev.py: ")]
    assert said
    assert all(
        ln.startswith("dev.py: still waiting for the devcontainer to start (") for ln in said
    )


def test_one_question_without_an_answer_does_not_cut_a_slow_start_off(fake_host: Host) -> None:
    """The first that is asked during the start never gets one; those after it do."""
    fake_host.limit("DOCKER_LIMIT_S", 5)
    first = """\
[ "$*" = "ps -q" ] && [ ! -e waiting ] && { echo $$ >> waiting; exec sleep 100; }
case "$*" in
"""
    fake_host.program("docker", FAKE_DOCKER.replace('case "$*" in\n', first))
    fake_host.program("cli", FAKE_CLI)
    fake_host.program("devcontainer", SLOW_UP.replace("-ge 2", "-ge 3"))
    fake_host.container("absent")
    code, stderr, _ = fake_host.run("make", "fix", headless=False)
    assert code == 0, stderr
    assert (fake_host.bin / "waiting").is_file()
    until(lambda: not fake_host.waiting(), "nothing waits")


# From the step that the file `hangs` names, Docker answers nobody. As with the real CLI, it is a
# child's child that waits for it. With `begins`, the command has begun by then, and it ends once
# the file `done` is there.
HANGING_CLI = """#!/bin/sh
cd "$(dirname "$0")" || exit 99
echo "devcontainer $*" >> log
[ "$1" = "$(cat hangs)" ] || exit 0
touch slow
for arg; do
  case "$arg" in --remote-env=DEV_RUN_STATUS=*) status=${arg#*STATUS=} ;; esac
done
if [ -e begins ]; then
  : > "$status"
  for _ in $(seq 1000); do [ -e done ] && { echo 0 > "$status"; exit; }; sleep 0.05; done
fi
sh -c 'echo $$ >> waiting; sh -c "echo \\$\\$ >> waiting; exec sleep 100"; :'
"""


@pytest.fixture(params=["up", "exec"])
def hanging_host(fake_host: Host, request: pytest.FixtureRequest) -> Host:
    fake_host.program("devcontainer", HANGING_CLI)
    (fake_host.bin / "hangs").write_text(request.param)
    fake_host.container("absent")
    return fake_host


def test_a_docker_that_falls_silent_in_a_step_ends_it(hanging_host: Host) -> None:
    hanging_host.limit("DOCKER_LIMIT_S", 5)
    code, stderr, asked = hanging_host.run("make", "fix", headless=False)
    assert code != 0
    said = [ln for ln in stderr.splitlines() if ln.startswith("dev.py: ")]
    assert said[-1].startswith(f"{SILENT}5s: ")
    assert ["still waiting for " in ln for ln in said] == [True, True, False]
    assert "Traceback" not in stderr
    assert asked[-1] == "docker ps -q"  # nothing after it: it would wait too
    until(lambda: not hanging_host.waiting(), "nothing waits")
    assert list(hanging_host.out.glob("dev-run-*")) == []  # so a start that is queued does nothing


def test_a_command_that_has_begun_is_not_cut_off(fake_host: Host) -> None:
    fake_host.limit("DOCKER_LIMIT_S", 5)
    fake_host.program("devcontainer", HANGING_CLI)
    (fake_host.bin / "hangs").write_text("exec")
    (fake_host.bin / "begins").touch()
    process = start(fake_host, "make", "fix")
    said = fake_host.bin / "said"
    until(lambda: "the command may be lost" in said.read_text(), "a word of it")
    assert process.poll() is None
    (fake_host.bin / "done").touch()
    assert process.wait(60) == 0, said.read_text()
    assert SILENT not in said.read_text()
    until(lambda: not fake_host.waiting(), "the question has ended")


@pytest.mark.parametrize(
    ("send", "signum"),
    [(os.kill, signal.SIGTERM), (os.killpg, signal.SIGTERM), (os.killpg, signal.SIGINT)],
    ids=["kill", "timeout", "ctrl-c"],
)
@pytest.mark.parametrize("hangs", ["ps", "up", "exec"])
def test_a_signal_leaves_nothing_that_waits_for_docker(
    fake_host: Host, send: Callable[[int, int], None], signum: int, hangs: str
) -> None:
    fake_host.limit("STOP_LIMIT_S", 1)
    fake_host.program("devcontainer", HANGING_CLI)
    (fake_host.bin / "hangs").write_text(hangs)
    fake_host.container("slow" if hangs == "ps" else "absent")
    process = start(fake_host, "make", "fix")
    until(lambda: len(fake_host.waiting()) >= (1 if hangs == "ps" else 2), "it waits for Docker")
    send(process.pid, signum)
    code = process.wait(60)
    assert_make_signalled(
        code, signum, (fake_host.bin / "said").read_text(), group=send is os.killpg
    )
    until(lambda: not fake_host.waiting(), "nothing waits")
    assert "Traceback" not in (fake_host.bin / "said").read_text()


def test_a_stopped_bootstrap_stops_the_hook_of_its_commit(fake_host: Host) -> None:
    """Docker falls silent once git runs the hook, which has git's variables."""
    with_hooks(fake_host)
    silent = '#!/bin/sh\n[ -n "$GIT_INDEX_FILE" ] && touch "$(dirname "$0")/slow"\n'
    fake_host.program("docker", FAKE_DOCKER.replace("#!/bin/sh\n", silent))
    process = start(fake_host, "make", "bootstrap", "ARGS=--local")
    until(fake_host.waiting, "the hook waits for Docker")
    os.kill(process.pid, signal.SIGTERM)
    assert process.wait(60) == -signal.SIGTERM
    until(lambda: not fake_host.waiting(), "nothing waits")


# --- the host's Python (https://github.com/Richard-Lynch/template-core/issues/269) ----------------

# This Python, which says that it is macOS's own.
OLD_PYTHON = f"""#!{sys.executable}
import runpy, sys
sys.version_info = (3, 9, 6, "final", 0)
sys.executable, sys.argv = __file__, sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


@pytest.mark.parametrize(
    "command",
    ["make fix", "make up", "make bootstrap", "git commit --allow-empty -mx", "git push", "mcp"],
)
def test_an_old_python_is_named(fake_host: Host, tmp_path: Path, command: str) -> None:
    with_hooks(fake_host)
    commit(fake_host.out)
    git(fake_host.out, "init", "--quiet", "--bare", str(tmp_path / "remote.git"))
    git(fake_host.out, "remote", "add", "origin", str(tmp_path / "remote.git"))
    fake_host.program("python3", OLD_PYTHON)
    server = json.loads((fake_host.out / ".mcp.json").read_text())["mcpServers"]["demo-proj"]
    others = {
        "mcp": [server["command"], *server["args"]],
        "git push": ["git", "push", "origin", "HEAD:refs/heads/main"],
    }
    code, stderr, asked = fake_host.run(*others.get(command, command.split()), headless=False)
    assert code != 0
    (line,) = (ln for ln in stderr.splitlines() if ln.startswith("dev.py: "))
    assert "the host needs Python 3.12 or later, and python3 is 3.9.6 (" in line
    assert f"({fake_host.bin / 'python3'})" in line
    assert "Traceback" not in stderr
    assert asked == []


def test_an_old_python_in_the_devcontainer_is_not_called_the_hosts(fake_host: Host) -> None:
    """An app may answer an older `python_version`."""
    fake_host.program("python3", OLD_PYTHON)
    fake_host.env["IN_DEVCONTAINER"] = "1"
    code, stderr, _ = fake_host.run("python3", "tools/dev.py", "run", "true", headless=False)
    assert code != 0
    assert "the devcontainer needs Python 3.12 or later" in stderr


def test_a_host_without_python_says_which_it_needs(fake_host: Host, tmp_path: Path) -> None:
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "sed").symlink_to(shutil.which("sed") or "")
    make_itself = shutil.which("make") or ""
    fake_host.env["PATH"] = str(programs)
    for target in ("fix", "up"):
        code, stderr, _ = fake_host.run(make_itself, target, headless=False)
        assert code != 0
        (line,) = stderr.splitlines()
        assert "no python3 on PATH: the host needs Python 3.12 or later" in line
    # A directory that make can't read in PATH, as its name has a space.
    spaced = tmp_path / "a directory"
    spaced.mkdir()
    (spaced / "python3").symlink_to(sys.executable)
    fake_host.env["PATH"] = f"{programs}:{spaced}:{fake_host.bin}:/usr/bin:/bin"
    code, stderr, _ = fake_host.run(make_itself, "fix", headless=False)
    assert code == 0, stderr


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


@pytest.mark.parametrize(
    ("target", "command", "flag"),
    [
        ("bootstrap-local", "bootstrap", "--local"),
        ("bootstrap-public", "bootstrap", "--public"),
        ("friction-dry-run", "friction", "--dry-run"),
    ],
)
def test_host_mode_targets_forward_the_flag(
    host_checkout: Path, target: str, command: str, flag: str
) -> None:
    args = on_host(host_checkout, target, "FILE=logs/draft.md", "ARGS=--extra")
    assert args[0] == "--with-args"
    assert command in args
    assert flag in args


@pytest.mark.parametrize(
    ("target", "flag"),
    [
        ("release-pr-dry-run", "--dry-run"),
        ("release-dry-run", "--dry-run"),
        ("fleet-status-strict", "--strict"),
        ("fleet-clean-apply", "--apply"),
        ("friction-triage-json", "--json"),
        ("test-plan-json", "--json"),
    ],
)
def test_template_host_modes_share_the_recipe_and_keep_args(target: str, flag: str) -> None:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["make", "--dry-run", target, "VERSION=v1.2.3", "ARGS=--extra"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert flag in result.stdout
    assert "--extra" in result.stdout
    assert "tools/dev.py run" not in result.stdout
    plain = target.removesuffix("-dry-run").removesuffix("-strict").removesuffix("-apply")
    plain = plain.removesuffix("-json")
    old = subprocess.run(
        ["make", "--dry-run", plain, "VERSION=v1.2.3", f"ARGS={flag} --extra"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.split() == old.stdout.split()
