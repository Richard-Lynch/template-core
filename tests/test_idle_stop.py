"""Idle-stop settings and the bridge's refusal.

https://github.com/Richard-Lynch/template-core/issues/574
"""

import os
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from tests.kit.render import TEMPLATE, render
from tools import dev


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "global"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def config(checkout: Path, scope: str, value: str) -> None:
    subprocess.run(
        ["git", "config", scope, "template-core.idleStopMinutes", value],
        cwd=checkout,
        check=True,
    )


def test_idle_defaults_and_overrides(checkout: Path) -> None:
    questions = yaml.safe_load((TEMPLATE / "template/copier.core.yml").read_text())
    assert dev.idle_stop_minutes() == questions["idle_stop_minutes"]["default"] == 60
    (checkout / ".copier-answers.yml").write_text("idle_stop_minutes: 23\n")
    assert dev.idle_stop_minutes() == 23
    config(checkout, "--global", "15")
    assert dev.idle_stop_minutes() == 15
    config(checkout, "--local", "0")
    assert dev.idle_stop_minutes() == 0


@pytest.mark.parametrize("value", ["-1", "1.5", "no", "", "+1", "1000000", "99999999999999999999"])
@pytest.mark.parametrize("where", ["project", "global", "local"])
def test_invalid_idle_setting_names_value_and_source(
    checkout: Path, value: str, where: str
) -> None:
    if where == "project":
        (checkout / ".copier-answers.yml").write_text(f"idle_stop_minutes: {value}\n")
    else:
        config(checkout, f"--{where}", value)
    with pytest.raises(dev.DevError) as error:
        dev.idle_stop_minutes()
    message = str(error.value)
    wrong, other = (
        ("idle_stop_minutes", "idleStopMinutes")
        if where == "project"
        else ("template-core.idleStopMinutes", "idle_stop_minutes")
    )
    assert message.startswith(f"{wrong} is {value!r}")
    assert other not in message
    assert (".copier-answers.yml" if where == "project" else "file:") in message
    assert "whole number of minutes" in message
    assert "0 to 999999" in message


def test_the_largest_idle_setting_is_accepted(checkout: Path) -> None:
    config(checkout, "--local", "999999")
    assert dev.idle_stop_minutes() == 999999


def test_the_stop_marker_refuses_before_starting_the_command(tmp_path: Path) -> None:
    script = (TEMPLATE / "template/.devcontainer/stop-when-idle.sh").read_text()
    assert f"marker=${{IDLE_MARKER:-{dev.IDLE_MARKER}}}" in script
    marker = tmp_path / "marker"
    marker.touch()
    status = tmp_path / "status"
    ran = tmp_path / "ran"
    wrapper = dev.WRAPPER.replace(dev.IDLE_MARKER, str(marker))
    result = subprocess.run(
        ["sh", "-c", wrapper, "sh", "touch", str(ran)],
        env=os.environ | {"DEV_RUN_STATUS": str(status)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 75
    assert status.read_text().strip() == "75"
    assert dev.IDLE_MESSAGE in result.stderr
    assert not ran.exists()


def test_rendered_project_has_the_setting_and_watcher(tmp_path: Path) -> None:
    out = render(tmp_path / "project", stacks=[], idle_stop_minutes=0)
    answers = yaml.safe_load((out / ".copier-answers.yml").read_text())
    assert answers["idle_stop_minutes"] == 0
    assert (out / ".devcontainer/stop-when-idle.sh").read_bytes() == (
        TEMPLATE / "template/.devcontainer/stop-when-idle.sh"
    ).read_bytes()
    assert "stop-when-idle.sh" in (out / "compose.yaml").read_text()


def watcher_function(
    tmp_path: Path, body: str, *, listing: str = "", counts: str = "0\n"
) -> subprocess.CompletedProcess[str]:
    """Run the watcher's own functions with a stand-in Docker and an isolated proc tree."""
    script = (TEMPLATE / ".devcontainer/stop-when-idle.sh").read_text()
    assert script.endswith('main "$@"\n')
    binary = tmp_path / "bin"
    binary.mkdir()
    docker = binary / "docker"
    docker.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\n'
        'case "$*" in *" ps "*) printf "%s" "$LISTING" ;; '
        '*" inspect "*) printf "%s" "$COUNTS" ;; esac\n'
    )
    docker.chmod(0o755)
    env = os.environ | {
        "PATH": f"{binary}:{os.environ['PATH']}",
        "CHECKOUT_ID": "checkout-123",
        "DOCKER_LOG": str(tmp_path / "docker.log"),
        "LISTING": listing,
        "COUNTS": counts,
    }
    return subprocess.run(
        ["sh", "-c", script.removesuffix('main "$@"\n') + body],
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=1,
    )


def test_watcher_lists_only_the_project_and_inspects_other_services(tmp_path: Path) -> None:
    result = watcher_function(
        tmp_path,
        'other_containers && printf "busy=%s ids=%s\\n" "$other_busy" "$others"',
        listing="dev-id dev False\ndb-id db False\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "busy=no ids= db-id"
    calls = (tmp_path / "docker.log").read_text().splitlines()
    assert len(calls) == 2
    assert "label=com.docker.compose.project=checkout-123" in calls[0]
    assert "label!=" not in calls[0]
    assert "db-id" in calls[1]
    assert "dev-id" not in calls[1]


@pytest.mark.parametrize(
    ("listing", "counts"),
    [("db-id db False\n", "1\n"), ("run-id dev True\n", "0\n")],
    ids=["other-service-exec", "dev-one-off"],
)
def test_watcher_recognises_other_execs_and_oneoffs(
    tmp_path: Path, listing: str, counts: str
) -> None:
    result = watcher_function(
        tmp_path, 'other_containers && printf "%s" "$other_busy"', listing=listing, counts=counts
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "yes"


def test_vanished_proc_stat_is_silent(tmp_path: Path) -> None:
    result = watcher_function(tmp_path, f'proc="{tmp_path}"; read_stat 123 || :')
    assert result.returncode == 0
    assert result.stderr == ""


def test_invalid_idle_value_does_not_prevent_down_or_clean(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(checkout, "--local", "bad")
    calls: list[bool] = []
    monkeypatch.setattr(dev, "refresh", lambda *, validate_idle=True: calls.append(validate_idle))
    monkeypatch.setattr(dev, "compose_down", lambda *args, **kwargs: None)
    monkeypatch.setattr(dev, "capture", lambda *args: "")
    monkeypatch.setattr(dev, "ask", lambda *args: subprocess.CompletedProcess(args, 1))
    dev.down()
    dev.clean()
    assert calls == [False, False]


@pytest.mark.parametrize("began", [True, False], ids=["began", "never began"])
@pytest.mark.parametrize("running", [True, False], ids=["running", "gone"])
def test_docker_failure_without_status_says_the_container_went_only_when_it_did(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    running: bool,
    began: bool,
) -> None:
    """The command's own failure is never put down to the container: it began."""

    @contextmanager
    def call() -> Generator[dev.Call]:
        yield dev.Call(tmp_path / "status", via="docker")

    def execute(*args: object, **kwargs: object) -> int:
        if began:
            (tmp_path / "status").write_text("")
        return 1

    monkeypatch.setattr(dev, "in_devcontainer", lambda: False)
    monkeypatch.setattr(dev, "headless", lambda: False)
    monkeypatch.setattr(dev, "require_op", lambda *args: None)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "call", call)
    monkeypatch.setattr(dev, "resolve", lambda *args: {})
    monkeypatch.setattr(dev, "execute", execute)
    monkeypatch.setattr(dev, "stop", lambda *args: 0)
    monkeypatch.setattr(dev, "container_id", lambda *args: "c1" if running else None)
    assert dev.run(["true"]) == 1
    assert (dev.GONE_MESSAGE in capsys.readouterr().err) is (not running and not began)


def test_headless_docker_failure_does_not_ask_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    @contextmanager
    def call() -> Generator[dev.Call]:
        yield dev.Call(tmp_path / "status", via="docker")

    monkeypatch.setattr(dev, "in_devcontainer", lambda: False)
    monkeypatch.setattr(dev, "headless", lambda: True)
    monkeypatch.setattr(dev, "require_op", lambda *args: None)
    monkeypatch.setattr(dev, "up", lambda: None)
    monkeypatch.setattr(dev, "call", call)
    monkeypatch.setattr(dev, "resolve", lambda *args: {})
    monkeypatch.setattr(dev, "execute", lambda *args, **kwargs: 1)
    monkeypatch.setattr(dev, "stop", lambda *args: 0)
    monkeypatch.setattr(dev, "container_id", lambda *args: pytest.fail("asked Docker again"))
    assert dev.run(["true"]) == 1


class Listening:
    """What the app's port says at each look: True, False, or None (nobody)."""

    def __init__(self, answers: list[bool | None]) -> None:
        self.answers = iter(answers)

    def __call__(self) -> bool | None:
        try:
            return next(self.answers)
        except StopIteration:
            msg = "no more looks"
            raise RuntimeError(msg) from None


@pytest.mark.parametrize(
    ("answers", "ends"),
    [
        ([None, None], True),
        ([True, None, None], True),
        ([None, True, None, True], False),
        ([None, False, None, False], False),
        ([True, True, True], False),
    ],
    ids=[
        "nobody twice",
        "answered, then nobody twice",
        "a refusal between",
        "unhealthy",
        "healthy",
    ],
)
def test_a_relay_ends_when_nobody_listens_twice_in_a_row(
    monkeypatch: pytest.MonkeyPatch, answers: list[bool | None], ends: bool
) -> None:
    monkeypatch.setattr(dev, "app_answers", Listening(answers))
    ended: list[int] = []
    if ends:
        dev.watch_app(0, ended.append)
    else:
        with pytest.raises(RuntimeError, match="no more looks"):
            dev.watch_app(0, ended.append)
    assert ended == ([0] if ends else [])


@pytest.mark.parametrize("current", [None, "15", "0"], ids=["no .env", "15", "0"])
def test_down_keeps_the_idle_value_env_has_and_writes_nothing_it_need_not(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, current: str | None
) -> None:
    """Even with a setting that is invalid, and a .env that can't be written."""
    config(checkout, "--local", "bad")
    for name, value in (("config_hash", "h"), ("project_name", "p"), ("git_common_dir", checkout)):
        monkeypatch.setattr(dev, name, lambda value=value: value)
    monkeypatch.setattr(dev, "make_mount_points", lambda: None)
    monkeypatch.setattr(dev, "outdated", lambda: None)
    path = checkout / ".env"
    if current is not None:
        path.write_text(dev.env_file(validate_idle=False).replace("60", current))
        path.write_text(path.read_text().replace(f"={dev.IDLE_DEFAULT_MINUTES}", f"={current}"))
    expected = current or str(dev.IDLE_DEFAULT_MINUTES)
    writes: list[Path] = []
    real = Path.write_text

    def guarded(self: Path, data: str) -> int:
        writes.append(self)
        if current is not None:
            msg = "read-only file system"
            raise PermissionError(msg)
        return real(self, data)

    monkeypatch.setattr(Path, "write_text", guarded)
    dev.refresh(validate_idle=False)
    assert ("IDLE_STOP_MINUTES=" + expected + "\n") in (checkout / ".env").read_text()
    assert writes == ([] if current is not None else [path])
