"""The host bridge (make/bridge.mk): what `make <target>` on the host hands tools/dev.py.

Friction #17's regression test: quoted ARGS (and any variable) reach the devcontainer verbatim.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.kit.docker import host_env
from tests.kit.gate import make
from tests.kit.host import RUNNING_CLI, Host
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
