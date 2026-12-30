"""A command in a running container is a `docker exec` made as `devcontainer exec` makes it.

https://github.com/Richard-Lynch/template-core/issues/570: the CLI is a second of node in front of
a `docker exec` of 0.05 s. `dev.py` reads what the CLI would from the container itself (its
metadata label and config file) and runs the command with Docker; a case it can't match exactly is
the CLI's, and says why. (D221)
"""

import importlib.util
import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from tests.kit.render import TEMPLATE

CONFIG = """\
// a devcontainer.json: comments and trailing commas are fine
{
  "name": "x", /* inline */
  "workspaceFolder": "${localWorkspaceFolder}", // trailing comma follows
  "remoteUser": "dev",
}
"""
STATUS = Path("/call/status")
SECRET = "s3cr3t-value-of-a-forwarded-setting"  # ruff: ignore[hardcoded-password-string] made up


@pytest.fixture
def dev() -> ModuleType:
    path = TEMPLATE / "template" / "tools" / "dev.py"
    spec = importlib.util.spec_from_file_location("dev_direct", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Container:
    """A running container as `docker inspect` and the user's shell describe it."""

    def __init__(self, tmp_path: Path, dev: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        self.config_file = tmp_path / "devcontainer.json"
        self.config_file.write_text(CONFIG)
        self.metadata: Any = [{"remoteUser": "dev"}, {"remoteEnv": {"FROM_CONFIG": "c"}}]
        self.labels: dict[str, str] = {}
        self.env = ["PATH=/bin", "KEPT=same", "WHERE=/in/container"]
        self.user = "dev"
        self.probe: bytes | None = b"PATH=/bin\0KEPT=same\0LS_COLORS=\0SHLVL=1\0"
        self.dev = dev
        self.asked: list[list[str]] = []
        monkeypatch.setattr(dev, "ROOT", tmp_path)
        monkeypatch.setattr(dev, "container_id", lambda *_: "c1")
        monkeypatch.setattr(dev, "ask", self.inspect)
        monkeypatch.setattr(dev.subprocess, "run", self.shell)

    def inspect(self, *argv: str) -> SimpleNamespace:
        self.asked.append(list(argv))
        labels = {
            "devcontainer.config_file": str(self.config_file),
            "devcontainer.metadata": json.dumps(self.metadata),
        } | self.labels
        config = {"Id": "c1", "Config": {"Labels": labels, "User": self.user, "Env": self.env}}
        return SimpleNamespace(returncode=0, stdout=json.dumps([config]))

    def shell(self, argv: list[str], **_: object) -> SimpleNamespace:
        """The probe: `docker exec -u <user> c1 sh -c <script> sh <flags> <mark>`."""
        self.asked.append(argv)
        mark = argv[-1].encode()
        if self.probe is None:
            return SimpleNamespace(returncode=1, stdout=b"")
        return SimpleNamespace(returncode=0, stdout=b"noise" + mark + self.probe + mark)


@pytest.fixture
def container(dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Container:
    monkeypatch.setattr(dev.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    return Container(tmp_path, dev, monkeypatch)


def test_the_command_gets_the_users_workdir_and_environment_the_cli_would_give(
    dev: ModuleType, container: Container, tmp_path: Path
) -> None:
    plan = dev.direct({"GIT_DIR": "/g", "DEV_RUN_STATUS": "/s", "FROM_CONFIG": "remote"}, STATUS)
    assert isinstance(plan, dev.Direct)
    assert plan.prefix == [
        "docker",
        "exec",
        "--interactive",
        "--user",
        "dev",
        "--workdir",
        str(tmp_path),  # ${localWorkspaceFolder}
        "c1",
    ]
    # What differs from the container's own, and no more: the shell's variables, --remote-env, and
    # the config's remoteEnv over --remote-env.
    assert plan.env == {
        "LS_COLORS": "",
        "SHLVL": "1",
        "GIT_DIR": "/g",
        "DEV_RUN_STATUS": "/s",
        "FROM_CONFIG": "c",
    }


def test_the_remote_user_is_the_merged_configs_last_else_the_images(
    dev: ModuleType, container: Container
) -> None:
    container.config_file.write_text(CONFIG.replace('"remoteUser": "dev",', ""))
    container.metadata = [{"remoteUser": "a"}, {}, {"remoteUser": "b"}]
    assert dev.direct({}, STATUS).prefix[dev.direct({}, STATUS).prefix.index("--user") + 1] == "b"
    container.metadata = [{}]
    container.user = "imageuser"
    assert (
        dev.direct({}, STATUS).prefix[dev.direct({}, STATUS).prefix.index("--user") + 1]
        == "imageuser"
    )


def test_a_container_env_variable_in_the_config_is_filled_in(
    dev: ModuleType, container: Container
) -> None:
    container.metadata = [
        {"remoteEnv": {"AT": "${containerEnv:WHERE}/bin", "D": "${containerEnv:NO:dflt}"}}
    ]
    plan = dev.direct({}, STATUS)
    assert plan.env["AT"] == "/in/container/bin"
    assert plan.env["D"] == "dflt"


def test_only_a_terminal_in_and_out_gets_one(
    dev: ModuleType, container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert container is not None
    for stdin, stdout, expected in [(True, True, True), (True, False, False), (False, True, False)]:
        monkeypatch.setattr(dev.sys, "stdin", SimpleNamespace(isatty=lambda s=stdin: s))
        monkeypatch.setattr(dev.sys, "stdout", SimpleNamespace(isatty=lambda o=stdout: o))
        assert ("--tty" in dev.direct({}, STATUS).prefix) is expected


def test_a_probe_of_none_asks_no_shell(dev: ModuleType, container: Container) -> None:
    container.metadata = [{"userEnvProbe": "none"}]
    container.probe = None  # it would fail
    plan = dev.direct({"X": "1"}, STATUS)
    assert plan.env == {"X": "1"}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda c: setattr(c, "metadata", [{"remoteEnv": {"A": "${localEnv:HOME}"}}]), "variable"),
        (lambda c: setattr(c, "metadata", [{"remoteEnv": {"A": None}}]), "variable"),
        (lambda c: setattr(c, "metadata", [{"userEnvProbe": "weird"}]), "userEnvProbe"),
        (lambda c: setattr(c, "labels", {"devcontainer.metadata": "not json"}), "can't be read"),
        (lambda c: setattr(c, "probe", None), "shell"),
        (lambda c: c.config_file.write_text('{"name": "no folder"}'), "workspace folder"),
        (lambda c: c.config_file.write_text("{"), "can't be read"),
        (
            lambda c: setattr(c, "config_file", c.config_file.with_name("none.json")),
            "can't be read",
        ),
    ],
    ids=["local-env", "null", "probe", "metadata", "shell", "no-folder", "bad-json", "no-file"],
)
def test_a_case_that_is_not_matched_exactly_is_the_clis_with_the_reason(
    dev: ModuleType, container: Container, change: Callable[[Container], object], why: str
) -> None:
    change(container)
    got = dev.direct({}, STATUS)
    assert isinstance(got, str)
    assert why in got


def test_a_value_with_a_line_break_is_an_argument_and_the_rest_are_in_a_file(
    dev: ModuleType, container: Container
) -> None:
    plan = dev.direct({"MANY": "a\nb\n", "ONE": SECRET}, STATUS)
    assert plan.inline == {"MANY": "a\nb\n"}
    assert "MANY" not in plan.env
    assert plan.env["ONE"] == SECRET


def test_a_name_an_environment_cannot_have_is_the_clis(
    dev: ModuleType, container: Container
) -> None:
    assert isinstance(dev.direct({"A B": "1"}, STATUS), str)


def test_jsonc_keeps_comment_marks_and_commas_inside_strings(dev: ModuleType) -> None:
    text = '{"a": "x // not a comment, ]", /* c */ "b": [1, 2,], }'
    assert dev.jsonc(text) == {"a": "x // not a comment, ]", "b": [1, 2]}


# --- running it -----------------------------------------------------------------------------------


@pytest.fixture
def popen(dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    """`docker exec` as dev.run starts it: its argv and file, while it runs."""
    monkeypatch.delenv("IN_DEVCONTAINER", raising=False)
    monkeypatch.delenv("IS_HEADLESS_HOOK", raising=False)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path)
    monkeypatch.setattr(dev, "container_id", lambda *_: None)  # nothing to stop
    seen: list[dict[str, Any]] = []
    outcome = {"status": "0\n", "code": 0}

    def start(argv: list[str], **_: object) -> Any:
        file = Path(argv[argv.index("--env-file") + 1])
        env = {k: v for k, _, v in (ln.partition("=") for ln in file.read_text().splitlines())}
        seen.append({"argv": argv, "file": file, "mode": file.stat().st_mode & 0o777})
        if outcome["status"] is not None:
            Path(env["DEV_RUN_STATUS"]).write_text(outcome["status"])
        return SimpleNamespace(wait=lambda *_: outcome["code"], poll=lambda: outcome["code"])

    monkeypatch.setattr(
        dev,
        "direct",
        lambda remote, _status: dev.Direct(["docker", "exec", "c1"], {**remote, "TOKEN": SECRET}),
    )
    monkeypatch.setattr(dev.subprocess, "Popen", start)
    seen.append(outcome)  # the first item is the knobs
    return seen


def test_no_value_is_in_an_argument_and_the_file_is_private_and_gone_afterwards(
    dev: ModuleType, popen: list[dict[str, Any]]
) -> None:
    assert dev.run(["sh", "-c", "exit 3"]) == 0  # the status file says 0
    (_, ran) = popen
    assert SECRET not in " ".join(ran["argv"])
    assert "/status" not in " ".join(ran["argv"])  # the call's own path is a value too
    assert ran["mode"] == 0o600
    assert not ran["file"].exists()
    assert ran["argv"][-3:] == ["sh", "-c", "exit 3"] or ran["argv"][-1] == "exit 3"


def test_a_command_whose_status_never_arrives_does_not_pass(
    dev: ModuleType, popen: list[dict[str, Any]]
) -> None:
    """Docker exits 0 and the command's status is missing (or empty): never a pass."""
    popen[0]["status"] = None
    with pytest.raises(dev.DevError, match="never reported its exit status: the output of docker"):
        dev.run(["prek"])
    popen[0]["status"] = ""
    with pytest.raises(dev.DevError, match="never reported its exit status"):
        dev.run(["prek"])


def test_dockers_own_failure_stands_and_is_named(
    dev: ModuleType, popen: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    popen[0].update(status=None, code=125)
    assert dev.run(["prek"]) == 125
    monkeypatch.setenv("IS_HEADLESS_HOOK", "1")
    assert dev.run(["prek"]) == 125  # not "the devcontainer CLI failed": it isn't involved


def test_the_status_of_the_command_is_the_exit_code(
    dev: ModuleType, popen: list[dict[str, Any]]
) -> None:
    popen[0]["status"] = "7\n"
    assert dev.run(["prek"]) == 7


# --- what a review found (https://github.com/Richard-Lynch/template-core/pull/578) ----------------


def test_the_current_configs_settings_count_as_the_cli_adds_them(
    dev: ModuleType, container: Container
) -> None:
    """A container made without the config's remoteEnv in its metadata still has it at exec."""
    container.metadata = [{"remoteUser": "dev"}]
    container.config_file.write_text(
        CONFIG.replace('"remoteUser": "dev"', '"remoteUser": "other", "remoteEnv": {"CFG": "yes"}')
    )
    plan = dev.direct({}, STATUS)
    assert plan.env["CFG"] == "yes"
    assert plan.prefix[plan.prefix.index("--user") + 1] == "other"


def test_the_probe_carries_the_calls_mark_and_its_timeout_is_an_error(
    dev: ModuleType, container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So `stop` finds it, and the host's timeout ends no more than its client."""
    dev.direct({}, STATUS)
    assert f"--env={dev.STATUS_VAR}={STATUS}" in container.asked[-1]

    def late(argv: list[str], **_: object) -> None:
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(dev.subprocess, "run", late)
    with pytest.raises(dev.DevError, match="didn't start in"):
        dev.direct({}, STATUS)  # never a second try by the CLI


def test_a_headless_caller_asks_docker_nothing_more(
    dev: ModuleType, container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IS_HEADLESS_HOOK", "1")
    monkeypatch.setattr(dev, "container_id", lambda *_: pytest.fail("Docker is not asked again"))
    monkeypatch.setattr(dev, "ask", lambda *_: pytest.fail("Docker is not asked again"))
    assert dev.direct({}, STATUS) == ""  # nothing known: the CLI, as before
    config = json.loads(container.inspect().stdout)[0]
    config["State"] = {"Status": "running"}
    config["Config"]["Labels"]["devcontainer.local_folder"] = str(dev.ROOT)
    dev.INSPECTED.update(config)  # what the readiness check found
    assert isinstance(dev.direct({}, STATUS), dev.Direct)
