"""What a project's targets in the devcontainer get from the host: its settings and secrets.

https://github.com/Richard-Lynch/template-core/issues/279 and
https://github.com/Richard-Lynch/template-core/issues/221. A rendered repo with a project.mk of its
own, the real `make` and `tools/dev.py`; stand-ins for Docker, the devcontainer CLI and 1Password's
`op`, which run what they are given here (tests/kit/host.py). The real devcontainer is
tests/test_e2e.py's.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit.gate import make
from tests.kit.host import FAKE_OP, RUNNING_CLI, RUNNING_DOCKER, Host
from tests.kit.render import TEMPLATE

pytestmark = pytest.mark.skipif(
    not Path("/proc").is_dir(), reason="dev.py's part in the container is Linux's (its sockets)"
)
# ruff: ignore[hardcoded-password-string] made up, with all that a shell or make could change
SECRET = "made-up $(id) $HOME 'q' \"d\" `b` é\nsecond line=\\"
REFERENCE = "op://My Vault/it's api/key?attribute=x"
PROJECT_MK = f"""\
FORWARD_ENV += E2E_PORT EXAMPLE
SECRET_API_KEY := {REFERENCE} # in the project's vault
SECRETS_FOR_sync := API_KEY
SECRETS_FOR_input = $(SECRETS_FOR_sync)

ifeq ($(IN_DEVCONTAINER),1)
E2E_PORT ?= 3000
.PHONY: plain sync all input
plain sync:
	@probe
all: sync
input:
	@cat; echo "$${{#API_KEY}}"; exit 3
endif
"""
# What a target sees, as JSON: its environment, the signals it was started ignoring and, for the
# secret in it, each place it can be read by now: the arguments and the environment of the processes
# (here the host's too), and the files of the checkout, its git directory and the home.
PROBE = f"""#!{sys.executable}
import json, os, subprocess
from pathlib import Path

def read(path):
    try:
        return path.read_bytes()
    except OSError:
        return b""

env = dict(os.environ)
ignored = subprocess.run(["grep", "SigIgn", f"/proc/{{os.getppid()}}/status"], capture_output=True)
seen = {{"env": env, "ignored": ignored.stdout.decode().split()[1]}}
if secret := env.get("API_KEY", "").encode():
    pids = [p for p in Path("/proc").glob("[0-9]*")]
    seen["arguments"] = [str(p) for p in pids if secret in read(p / "cmdline")]
    has = [p for p in pids if secret in read(p / "environ")]
    mark = f"DEV_RUN_STATUS={{env['DEV_RUN_STATUS']}}".encode()
    seen["others"] = [read(p / "cmdline").decode() for p in has if mark not in read(p / "environ")]
    seen["call"] = len(has)
    files = [p for p in Path(__file__).parents[1].rglob("*") if p.is_file()]
    seen["files"] = [str(p) for p in files if secret in read(p) and p.name != "op-value"]
print(json.dumps(seen))
"""


@pytest.fixture
def host(tmp_path: Path) -> Host:
    made = Host(tmp_path)
    scripts = {"docker": RUNNING_DOCKER, "devcontainer": RUNNING_CLI, "op": FAKE_OP, "probe": PROBE}
    for name, script in scripts.items():
        made.program(name, script)
    (made.bin / "op-value").write_text(SECRET)
    (made.out / "project.mk").write_text(PROJECT_MK)
    for name in ("CI", "API_KEY", "E2E_PORT", "EXAMPLE"):
        made.env.pop(name, None)
    return made


def run(host: Host, *argv: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["make", *argv],
        cwd=host.out,
        env=host.env | env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def seen(done: subprocess.CompletedProcess[str]) -> dict[str, object]:
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert isinstance(printed, dict)
    return printed


def environment(done: subprocess.CompletedProcess[str]) -> dict[str, str]:
    env = seen(done)["env"]
    assert isinstance(env, dict)
    return env


def asked(host: Host) -> list[str]:
    log = host.bin / "op.log"
    return log.read_text().splitlines() if log.is_file() else []


def refused(host: Host, done: subprocess.CompletedProcess[str], why: str) -> None:
    """Said why, without the value, and the target never ran."""
    assert done.returncode != 0
    assert why in done.stderr
    assert "Traceback" not in done.stderr
    assert done.stdout == ""
    for value in (SECRET, SECRET.splitlines()[0], "made-up"):
        assert value not in done.stderr


# --- settings -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["", "a  b ", "'q' \"d\" \\ `id`", "$HOME $$ $(id) ${X} #", "two\nlines\n", '[{"a": "b=c"}]'],
    ids=["empty", "spaces", "quotes", "dollars", "lines", "json"],
)
def test_a_declared_setting_arrives_as_it_was_set(host: Host, value: str) -> None:
    env = environment(run(host, "plain", EXAMPLE=value))
    assert env["EXAMPLE"] == value


def test_only_what_is_declared_and_set_arrives(host: Host) -> None:
    """Not a word about the rest: RUNNING_CLI's commands inherit it, so look at what is asked."""
    done = run(host, "plain", EXAMPLE="x", UNDECLARED="y")
    assert done.stderr == ""
    (line,) = (ln for ln in dry(host, EXAMPLE="x", UNDECLARED="y") if "DEV_RUN_STATUS" in ln)
    assert re.findall(r"--remote-env=(\w+)", line) == ["EXAMPLE", "DEV_RUN_STATUS"]


def dry(host: Host, **env: str) -> list[str]:
    """What the devcontainer CLI is given, from a stand-in that logs its arguments."""
    host.program("devcontainer", '#!/bin/sh\necho "$*" >> "$(dirname "$0")/cli.log"\nexit 1\n')
    run(host, "plain", **env)
    return (host.bin / "cli.log").read_text().splitlines()


def test_a_projects_own_make_variable_reaches_its_target(host: Host) -> None:
    """The same list does it, typed before or after `make`; ARGS goes its own way."""
    for done in (run(host, "plain", E2E_PORT="4173"), run(host, "plain", "E2E_PORT=4173")):
        assert environment(done)["E2E_PORT"] == "4173"
    both = environment(run(host, "plain", "ARGS=-x 'y z'", EXAMPLE="x"))
    assert (both["ARGS"], both["EXAMPLE"]) == ("-x 'y z'", "x")


def reserved() -> list[str]:
    """What the image and compose.yaml set in the devcontainer, except the database's address."""
    image = (TEMPLATE / "template/.devcontainer/Dockerfile").read_text()
    blocks = re.findall(r"^ENV ((?:.*\\\n)*.*)$", image, re.MULTILINE)
    compose = (TEMPLATE / "template/compose.yaml.jinja").read_text()
    dev = compose.partition("    environment:\n")[2].partition("    volumes:\n")[0]
    names = [name for block in blocks for name in re.findall(r"(\w+)=", block)]
    names += re.findall(r"^ {6}(\w+): ", dev, re.MULTILINE)
    assert {"IN_DEVCONTAINER", "UV_PYTHON_INSTALL_DIR", "CHECKOUT_ID", "DATABASE_URL"} <= set(names)
    own = ["HOME", "MAKEFLAGS", "GIT_DIR", "IS_HEADLESS_HOOK", "DEV_RUN_STATUS", "1BAD", "A-B"]
    return sorted({*names, *own} - {"DATABASE_URL"})


def test_the_devcontainers_own_variables_cannot_be_replaced(host: Host) -> None:
    dev = [sys.executable, "tools/dev.py", "run"]
    for name in reserved():
        for option in (f"--env={name}", f"--secret={name}=op://a/b/c"):
            done = subprocess.run(
                [*dev, option, "probe"],
                cwd=host.out,
                env=host.env,
                capture_output=True,
                text=True,
                check=False,
            )
            refused(host, done, f"`{name}` can't be passed into the devcontainer")
    (host.out / "project.mk").write_text("FORWARD_ENV += PATH\n" + PROJECT_MK)
    refused(host, run(host, "plain"), "`PATH` can't be passed")
    assert asked(host) == []


# --- secrets --------------------------------------------------------------------------------------


def test_a_target_gets_its_secret_and_nothing_else_does(host: Host) -> None:
    """The value, whatever is in it, is in the environment of the call's processes in the
    devcontainer and nowhere else: no argument, no file, no output, no other process."""
    done = run(host, "sync", EXAMPLE="x")
    found = seen(done)
    env = environment(done)
    assert env["API_KEY"] == SECRET
    assert env["EXAMPLE"] == "x"
    assert found["call"]
    assert (found["arguments"], found["others"], found["files"]) == ([], [], [])
    assert done.stderr == "dev.py: asking 1Password for API_KEY\n"
    logged = (host.bin / "log").read_text()
    assert "docker exec --interactive " in logged
    parts = [line.encode() for line in SECRET.splitlines()]
    assert [part for part in parts if part in logged.encode()] == []
    assert asked(host) == [f"op read --no-newline {REFERENCE}"]
    left = [p for p in host.out.parent.rglob("*") if p.is_file() and p.name != "op-value"]
    assert [p for p in left if any(part in p.read_bytes() for part in parts)] == []


def test_a_target_that_names_no_secret_asks_for_none(host: Host) -> None:
    """Without `op` as well, and whatever the project declares for others."""
    (host.bin / "op").unlink()
    assert "API_KEY" not in environment(run(host, "plain"))
    assert asked(host) == []


def test_a_secret_changes_nothing_else_for_its_target(host: Host) -> None:
    """The environment, the ignored signals, stdin, the output and the failure."""
    plain, sync = seen(run(host, "plain")), seen(run(host, "sync"))
    assert sync["ignored"] == plain["ignored"]
    varies = {"DEV_RUN_STATUS", "API_KEY"}
    before, after = plain["env"], sync["env"]
    assert isinstance(before, dict)
    assert isinstance(after, dict)
    assert {k: v for k, v in after.items() if k not in varies} == {
        k: v for k, v in before.items() if k not in varies
    }
    done = subprocess.run(
        ["make", "input"],
        cwd=host.out,
        env=host.env,
        input="typed\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.stdout.splitlines()[0] == "typed"
    assert int(done.stdout.splitlines()[1]) > 0
    assert "Error 3" in done.stderr


def test_make_run_can_have_one_too(host: Host) -> None:
    """Its recipe is a pattern's, which the check before it must not get in the way of."""
    (host.out / "project.mk").write_text(PROJECT_MK + "SECRETS_FOR_run := API_KEY\n")
    argv = ("run", 'ARGS=printf %s "$API_KEY"')
    done = run(host, *argv)
    assert (done.returncode, done.stdout) == (0, SECRET), done.stderr
    refused(host, run(host, *argv, IN_DEVCONTAINER="1"), "`make run` needs the secret API_KEY")


def test_a_variable_that_is_set_is_used_instead(host: Host) -> None:
    """So that CI, which has its own secrets, never needs `op`. An empty one is not a value."""
    (host.bin / "op").unlink()
    found = seen(run(host, "sync", API_KEY=SECRET, CI="true"))
    assert isinstance(found["env"], dict)
    assert found["env"]["API_KEY"] == SECRET
    assert found["arguments"] == []
    refused(host, run(host, "sync", API_KEY="", CI="true"), "CI doesn't ask 1Password")


def test_a_secret_that_cannot_be_had_stops_the_target(host: Host) -> None:
    """Said in one line of dev.py's, at once or after a limit; never an empty value."""
    (host.bin / "op-refuses").write_text("You are not currently signed in.")
    refused(host, run(host, "sync"), f"({REFERENCE}): [ERROR] You are not currently signed in.")
    (host.bin / "op-refuses").write_text('"api" isn\'t an item in the "My Vault" vault.')
    refused(host, run(host, "sync"), '"api" isn\'t an item')
    (host.bin / "op-refuses").unlink()

    (host.bin / "op-leaks").touch()
    refused(host, run(host, "sync"), "[ERROR] can't print ***")
    (host.bin / "op-leaks").unlink()

    (host.bin / "op-value").write_text("")
    refused(host, run(host, "sync"), "is empty in 1Password")

    host.limit("OP_LIMIT_S", 1)
    (host.bin / "op-says-nothing").touch()
    refused(host, run(host, "sync"), "1Password gave no answer in 1s")


def test_where_nobody_can_be_asked_nothing_is_started(host: Host) -> None:
    log = host.bin / "log"
    log.write_text("")
    done = run(host, "sync", IS_HEADLESS_HOOK="1")
    refused(host, done, "IS_HEADLESS_HOOK=1 doesn't wait for that: run `make sync` yourself")
    refused(host, run(host, "sync", CI="true"), "API_KEY isn't set: CI doesn't ask 1Password")
    (host.bin / "op").unlink()
    refused(host, run(host, "sync"), "its CLI (`op`) isn't installed")
    assert log.read_text() == ""
    assert asked(host) == []


def test_a_secret_that_does_not_arrive_stops_the_target(host: Host) -> None:
    """Docker refuses the second exec."""
    refuse = RUNNING_DOCKER.replace(
        "  exec*)\n", '  *" send") echo "no exec" >&2; exit 1 ;;\n  exec*)\n'
    )
    assert refuse != RUNNING_DOCKER
    host.program("docker", refuse)
    refused(host, run(host, "sync"), "the secrets didn't reach the devcontainer: no exec")


def test_in_the_devcontainer_a_missing_secret_stops_its_target(host: Host) -> None:
    """Also when another target runs it: the host's make only knows the one that was typed."""
    inside = {"IN_DEVCONTAINER": "1"}
    for target in ("sync", "all"):
        refused(host, run(host, target, **inside), "`make sync` needs the secret API_KEY")
    assert environment(run(host, "all", API_KEY=SECRET, **inside))["API_KEY"] == SECRET
    refused(host, run(host, "all"), "`make sync` needs the secret API_KEY")
    assert asked(host) == []


@pytest.mark.parametrize(
    ("project_mk", "why"),
    [
        ("SECRET_K := made-up\nSECRETS_FOR_sync := K\n", "SECRET_K has to be where 1Password"),
        ("SECRETS_FOR_sync := K\n", "SECRET_K has to be where 1Password"),
        ("SECRET_K := op://a/b/c\nSECRETS_FOR_urls := K\n", "host target gets no secrets"),
        (
            "SECRET_K := op://a/b/c\nSECRETS_FOR_sync := K\nFORWARD_ENV += K\n",
            "K is a secret: it can't also be in FORWARD_ENV",
        ),
        ("SECRET_TEXT := op://a/b/c\nSECRETS_FOR_sync := TEXT\n", "TEXT is a secret"),
    ],
    ids=["a value", "no reference", "a host target", "a setting too", "a template variable"],
)
def test_a_wrong_declaration_is_an_error(host: Host, project_mk: str, why: str) -> None:
    (host.out / "project.mk").write_text(project_mk)
    refused(host, run(host, "sync"), why)
    assert asked(host) == []


def test_the_help_stays_the_same(host: Host) -> None:
    declared = make(host.out, "help")
    (host.out / "project.mk").write_text("")
    assert make(host.out, "help") == declared


def test_the_documented_example_works(host: Host) -> None:
    """core.md's two declarations, as they are."""
    doc = (host.out / "docs" / "template" / "core.md").read_text()
    section = doc.partition("### Passing a setting or a secret\n")[2].partition("\n### ")[0]
    examples = re.findall(r"```make\n(.*?)```", section, re.DOTALL)
    assert len(examples) == 2
    targets = "ifeq ($(IN_DEVCONTAINER),1)\n.PHONY: sync\nsync:\n\t@probe\nendif\n"
    (host.out / "project.mk").write_text("".join(examples) + targets)
    env = environment(run(host, "sync", EXAMPLE_TOKENS='["a"]'))
    assert (env["EXAMPLE_TOKENS"], env["GMAIL_REFRESH_TOKEN"]) == ('["a"]', SECRET)
