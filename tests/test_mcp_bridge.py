"""The MCP bridge that `.mcp.json` runs: `tools/dev.py mcp`, as a client meets it.

https://github.com/Richard-Lynch/template-core/issues/266 and
https://github.com/Richard-Lynch/template-core/issues/280. A rendered app, its own `.mcp.json` and
make targets; stand-ins for Docker, the devcontainer CLI, 1Password's `op` and, as `uv`, the app's
server. A slow step is one that waits while a file is there, so nothing here depends on how fast the
machine is. The real devcontainer and the real app are tests/test_e2e.py's.
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.kit.host import FAKE_OP, RUNNING_DOCKER, Host
from tests.kit.render import git

pytestmark = pytest.mark.skipif(
    not Path("/proc").is_dir(), reason="it looks for what still runs, and for the token, in /proc"
)
DEADLINE_S = 60
# Made up. The pid makes it this worker's own: a test looks for it in every process there is, and
# another worker's test may have it in one (https://github.com/code-is-magic/template-core/issues/475).
TOKEN = f"made-up-{os.getpid()}-$HOME-'q'-\"d\"-token"
# ruff: ignore[hardcoded-password-string] where a token would be, not one
TOKEN_MK = "SECRET_APP_TOKEN := op://vault/item/field\nSECRETS_FOR_mcp := APP_TOKEN\n"

# While `$1` is there, for a minute at most.
WAIT = 'wait_for() { for _ in $(seq 1200); do [ -e "$1" ] || return 0; sleep 0.05; done; }\n'
SLOW_DOCKER = f"""{WAIT}
wait_for docker-waits
case "$*" in exec*relay) wait_for exec-waits; shift 3; exec ./enter "$@" ;; esac
"""
# `docker exec` of the bridge's end: as in the container, no signal here reaches it, and its stdin
# ends when the client is gone, killed too. With a file `cut` it ends in the middle of an answer.
ENTER = f"""#!{sys.executable}
import os, subprocess, sys, threading
from pathlib import Path

env = os.environ | {{"IN_DEVCONTAINER": "1"}}
entered = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, env=env, start_new_session=True)

def pass_on():
    while said := os.read(0, 65536):
        if Path(__file__).with_name("cut").exists():
            os.write(1, b'{{"jsonrpc": "2.0", "id"')
            entered.kill()
            return
        os.write(entered.stdin.fileno(), said)
    entered.stdin.close()

threading.Thread(target=pass_on, daemon=True).start()
os._exit(entered.wait())
"""
DOCKER = RUNNING_DOCKER.replace('case "$*" in\n', f'{SLOW_DOCKER}case "$*" in\n', 1)
CLI = f"""#!/bin/sh
cd "$(dirname "$0")" || exit 99
echo "devcontainer $*" >> log
echo "a line of the CLI's on stdout"
{WAIT}
# In a child: the real one is npm's, and has docker as its own.
[ -e up-waits ] && sh -c 'echo $$ > up.pid; for _ in $(seq 1200); do
    [ -e up-waits ] || break; sleep 0.05
done'
[ -e up-fails ] && exit 1
echo c1 | tee all listed running
"""
# The app: `make serve` runs it as `uv ... uvicorn`. Files beside it say how it behaves, and it
# notes each MCP message that it gets, with the token.
APP = f"""#!{sys.executable}
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).parent
if (here / "app-dies").exists():
    sys.exit(3)

def note(name, what):
    with (here / name).open("a") as log:
        log.write(json.dumps(what) + "\\n")

def wait_for(name):
    deadline = time.monotonic() + 60
    while (here / name).exists() and time.monotonic() < deadline:
        time.sleep(0.05)

class App(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", kind="application/json", **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        note("health", self.path)
        wait_for("health-waits")
        self.reply(503 if (here / "app-sick").exists() else 200)

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        token = self.headers["Authorization"]
        version = self.headers["MCP-Protocol-Version"]
        note("messages", {{"message": message, "token": token, "version": version}})
        if (here / "app-redirects").exists():
            return self.reply(307, Location=(here / "app-redirects").read_text())
        if (here / "app-refuses").exists():
            return self.reply(int((here / "app-refuses").read_text()), f"no: {{token}}".encode())
        if "id" not in message:
            return self.reply(202)
        method, params = message["method"], message.get("params", {{}})
        if method == "tools/list":
            wait_for("list-waits")
        if params.get("name") == "hello_exit":
            os._exit(1)
        result = {{
            "initialize": {{
                "protocolVersion": params.get("protocolVersion"),
                "capabilities": {{"tools": {{"listChanged": True}}}},
                "serverInfo": {{"name": "the-app", "version": "1"}},
                "instructions": "Tools are grouped by module",
            }},
            "tools/list": {{"tools": [{{"name": "hello_echo", "inputSchema": {{}}}}]}},
            "tools/call": {{"content": [{{"type": "text", "text": json.dumps(params)}}]}},
        }}[method]
        answer = {{"jsonrpc": "2.0", "id": message["id"], "result": result}}
        if not (here / "app-streams").exists():
            return self.reply(200, json.dumps(answer).encode())
        progress = {{"jsonrpc": "2.0", "method": "notifications/progress", "params": {{}}}}
        events = ": hi\\n\\ndata:\\n\\n"
        for said in (progress, answer):
            events += f"event: message\\ndata: {{json.dumps(said)}}\\n\\n"
        self.reply(200, events.encode(), "text/event-stream")

port = int((here / "port").read_text())
note("servers", os.getpid())
wait_for("app-waits")
ThreadingHTTPServer(("127.0.0.1", port), App).serve_forever()
"""


def until(done: Callable[[], Any], what: str) -> Any:
    deadline = time.monotonic() + DEADLINE_S
    while not (found := done()):
        assert time.monotonic() < deadline, f"not in {DEADLINE_S}s: {what}"
        time.sleep(0.02)
    return found


def read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def runs(pid: int) -> bool:
    """One that has ended has no command line, or is gone."""
    return bool(read(Path(f"/proc/{pid}/cmdline")))


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Client:
    """An MCP client that has started the command in `.mcp.json`."""

    def __init__(self, bridge: Bridge, **env: str) -> None:
        servers = json.loads((bridge.out / ".mcp.json").read_text())["mcpServers"]
        self.stderr = bridge.bin.parent / "stderr.txt"
        self.said: list[dict[str, Any]] = []
        self.asked = 0
        with self.stderr.open("ab") as stderr:
            self.process = subprocess.Popen(
                [servers["demo-proj"]["command"], *servers["demo-proj"]["args"]],
                cwd=bridge.out,
                env=bridge.env | env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                start_new_session=True,
            )
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self) -> None:
        for line in self.process.stdout or ():
            try:
                message = json.loads(line)
            except ValueError:
                message = {"not JSON-RPC": line}
            self.said.append(message)

    def send(self, line: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def begin(self, method: str, **params: object) -> int:
        self.asked += 1
        self.send(
            json.dumps({"jsonrpc": "2.0", "id": self.asked, "method": method, "params": params})
        )
        return self.asked

    def reply(self, number: int | None) -> dict[str, Any]:
        def found() -> list[dict[str, Any]]:
            return [m for m in self.said if "method" not in m and m.get("id", "") == number]

        until(lambda: found() or self.process.poll() is not None, f"an answer to {number}")
        assert len(found()) == 1, self.stderr.read_text()
        return found()[0]

    def ask(self, method: str, **params: object) -> dict[str, Any]:
        return self.reply(self.begin(method, **params))

    def hello(self) -> dict[str, Any]:
        params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}}
        result = self.ask("initialize", **params)["result"]
        self.send('{"jsonrpc": "2.0", "method": "notifications/initialized"}')
        assert isinstance(result, dict)
        return result

    def tools(self) -> list[str]:
        return [tool["name"] for tool in self.ask("tools/list")["result"]["tools"]]

    def call(self, name: str = "connect_app") -> tuple[bool, str]:
        """Whether it worked, and what the tool said."""
        result = self.ask("tools/call", name=name, arguments={"text": "Ada"})["result"]
        return not result.get("isError"), result["content"][0]["text"]

    def told(self, *parts: str) -> str:
        """Call until the answer has all ``parts``: which step a call meets depends on the time."""

        def answer() -> str:
            _, text = self.call()
            return text if all(part in text for part in parts) else ""

        return str(until(answer, f"an answer with {parts}"))

    def changes(self) -> list[str]:
        return [m["method"] for m in self.said if m.get("method", "").endswith("/list_changed")]

    def leave(self) -> None:
        """Close stdin, as a client that goes does; everything it got was JSON-RPC."""
        assert self.process.stdin is not None
        self.process.stdin.close()
        self.process.wait(DEADLINE_S)
        self.reader.join(DEADLINE_S)
        assert [m for m in self.said if m.get("jsonrpc") != "2.0"] == []
        assert "Traceback" not in self.stderr.read_text()


class Bridge(Host):
    """A host whose app runs once `make serve` does, in the "container"."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        git(self.out, "init", "--quiet")  # `.mcp.json` asks git where dev.py is
        for name, script in {"docker": DOCKER, "devcontainer": CLI, "op": FAKE_OP}.items():
            self.program(name, script)
        self.program("enter", ENTER)
        self.program("uv", APP)
        self.served: subprocess.Popen[bytes] | None = None
        self.port = free_port()
        self.write("port", str(self.port))
        self.write("log")
        self.limit("APP_PORT", self.port)
        self.limit("MCP_LOG", str(tmp / "serve.log"))  # each container has a /tmp of its own
        for name in ("CI", "APP_TOKEN"):
            self.env.pop(name, None)
        self.container("absent")
        self.clients: list[Client] = []

    def write(self, name: str, text: str = "") -> None:
        (self.bin / name).write_text(text)

    def drop(self, name: str) -> None:
        (self.bin / name).unlink()

    def notes(self, name: str) -> list[Any]:
        lines = read(self.bin / name).decode().splitlines(keepends=True)
        return [json.loads(line) for line in lines if line.endswith("\n")]

    def log(self) -> list[str]:
        return (self.bin / "log").read_text().splitlines()

    def client(self, **env: str) -> Client:
        self.clients.append(Client(self, **env))
        return self.clients[-1]

    def relays(self) -> list[int]:
        """The ends in the "container" of this checkout's connections."""
        mark = f"{self.out}/tools/dev.py\0relay".encode()
        found = [p for p in Path("/proc").glob("[0-9]*") if mark in read(p / "cmdline")]
        return [int(p.name) for p in found]

    def serve(self) -> None:
        """Somebody else has started the devcontainer and the app."""
        self.container("running")
        self.served = subprocess.Popen([self.bin / "uv"], start_new_session=True)
        until(lambda: self.notes("servers"), "the app has started")

    def end(self) -> None:
        for client in self.clients:
            if client.process.poll() is None:
                os.killpg(client.process.pid, signal.SIGKILL)
            client.reader.join(DEADLINE_S)
            client.process.communicate(timeout=DEADLINE_S)
        for pid in self.notes("servers"):
            if str(self.bin).encode() in read(Path(f"/proc/{pid}/cmdline")):  # not reused
                os.kill(pid, signal.SIGKILL)
        if self.served:
            self.served.wait(DEADLINE_S)


@pytest.fixture
def bridge(tmp_path: Path) -> Iterator[Bridge]:
    made = Bridge(tmp_path)
    yield made
    made.end()


# --- opening and connecting -----------------------------------------------------------------------


def test_opening_a_session_starts_nothing_and_says_so(bridge: Bridge) -> None:
    client = bridge.client()
    hello = client.hello()
    assert "call `connect_app`" in hello["instructions"]
    assert hello["protocolVersion"] == "2025-06-18"
    assert hello["capabilities"]["tools"] == {"listChanged": True}
    (tool,) = client.ask("tools/list")["result"]["tools"]
    assert tool["name"] == "connect_app"
    assert "Its own tools are missing from this list until then" in tool["description"]
    client.leave()
    assert [line for line in bridge.log() if not line.startswith("docker ps ")] == []
    assert not (bridge.out / ".env").exists()


def test_connecting_starts_the_app_and_shows_its_tools(bridge: Bridge) -> None:
    """Without a token there is no word of 1Password, and no need for it."""
    bridge.drop("op")
    client = bridge.client()
    client.hello()
    assert client.changes() == []
    worked, said = client.call()
    assert worked, said
    assert "`make down` stops it" in said
    assert said.endswith("Tools are grouped by module")
    assert client.changes() == ["notifications/tools/list_changed"]
    assert client.tools() == ["hello_echo"]
    worked, said = client.call("hello_echo")
    assert (worked, json.loads(said)["arguments"]) == (True, {"text": "Ada"})
    assert client.call()[0]  # again: still fine
    assert [line for line in bridge.log() if line.startswith("devcontainer ")] == [
        f"devcontainer up --workspace-folder {bridge.out}"
    ]
    heard = bridge.notes("messages")
    assert [m["message"]["method"] for m in heard[:2]] == [
        "initialize",
        "notifications/initialized",
    ]
    assert {m["token"] for m in heard} == {None}
    assert {m["version"] for m in heard[1:]} == {"2025-06-18"}
    # The client goes: the app stays, as somebody else may use it by now; the connection doesn't.
    client.leave()
    until(lambda: not bridge.relays(), "the connection has ended")
    (server,) = bridge.notes("servers")
    assert runs(server)
    assert "1Password" not in client.stderr.read_text()


def test_an_app_that_is_up_answers_from_the_start(bridge: Bridge) -> None:
    """Nothing is started, and a session that ends doesn't stop what it found."""
    bridge.serve()
    client = bridge.client()
    assert client.hello()["serverInfo"]["name"] == "the-app"
    assert client.tools() == ["hello_echo"]
    assert client.call("hello_echo")[0]
    assert client.changes() == []
    client.leave()
    assert [line for line in bridge.log() if line.startswith("devcontainer ")] == []
    (server,) = bridge.notes("servers")
    assert runs(server)


def test_a_call_of_a_tool_known_from_before_connects_too(bridge: Bridge) -> None:
    client = bridge.client()
    client.hello()
    worked, said = client.call("hello_echo")
    assert (worked, json.loads(said)["name"]) == (True, "hello_echo")


def test_an_app_that_streams_its_answers(bridge: Bridge) -> None:
    """With a notification before each."""
    bridge.write("app-streams")
    client = bridge.client()
    client.hello()
    assert client.call()[0]
    assert client.tools() == ["hello_echo"]
    assert "notifications/progress" in [m.get("method") for m in client.said]
    client.leave()


# --- slow and failing steps -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slow", "step"),
    [
        ("docker-waits", "Docker to list the containers"),
        ("up-waits", "the devcontainer to start (the first time it builds an image"),
        ("exec-waits", "the app to answer (see "),
        ("app-sick", "the app's server to start (see "),
    ],
)
def test_a_slow_step_is_named_in_time_and_a_later_call_finds_it_done(
    bridge: Bridge, slow: str, step: str
) -> None:
    """Every answer comes while the step still waits; no new session is needed after it."""
    if slow == "exec-waits":
        bridge.container("running")
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.write(slow)
    client = bridge.client()
    assert "connect_app" in client.hello()["instructions"]
    assert client.tools() == ["connect_app"]
    client.told(f"Not yet: waiting for {step}", "Call this again in a minute.")
    assert client.tools() == ["connect_app"]
    bridge.drop(slow)
    client.told("Connected: ")
    assert client.tools() == ["hello_echo"]
    assert len(bridge.notes("servers")) == 1
    client.leave()


def test_a_start_that_fails_between_two_calls_is_told(bridge: Bridge) -> None:
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.write("up-waits")
    client = bridge.client()
    client.hello()
    client.told("the devcontainer to start")
    bridge.write("up-fails")
    bridge.drop("up-waits")
    client.told("Not connected: devcontainer up failed (1)", "The next call tries again")
    bridge.drop("up-fails")
    client.told("Connected: ")


def test_a_server_that_cannot_start_leaves_nothing_running(bridge: Bridge) -> None:
    client = bridge.client()
    client.hello()
    bridge.write("app-dies")
    client.told("Not connected: `make serve` ended: see ", "/serve.log in the devcontainer")
    until(lambda: not bridge.relays(), "the connection has ended")
    bridge.drop("app-dies")
    client.told("Connected: ")


def test_a_slow_app_is_waited_for_and_not_started_again(bridge: Bridge) -> None:
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.serve()
    log = bridge.bin.parent / "serve.log"
    log.write_text("what it said\n")
    bridge.write("health-waits")
    client = bridge.client()
    client.hello()
    client.told("Not yet: waiting for the app to answer")
    until(lambda: len(bridge.notes("health")) >= 4, "it was asked again and again")
    bridge.drop("health-waits")
    client.told("Connected: ")
    assert len(bridge.notes("servers")) == 1
    assert log.read_text() == "what it said\n"


def test_two_sessions_start_one_app(bridge: Bridge) -> None:
    """The second finds a server that doesn't listen yet, which is one all the same."""
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.write("app-waits")
    first, second = bridge.client(), bridge.client()
    first.hello()
    second.hello()
    first.told("the app's server to start")
    until(lambda: bridge.notes("servers"), "the app's server runs")
    second.told("the app's server to start")
    until(lambda: len(bridge.relays()) >= 2, "both wait for it")
    bridge.drop("app-waits")
    first.told("Connected: ")
    second.told("Connected: ")
    assert len(bridge.notes("servers")) == 1


def test_a_step_that_never_ends(bridge: Bridge) -> None:
    """An app that doesn't get healthy is given up; a Docker that hangs is said to."""
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.limit("MCP_LIMIT_S", 3)
    bridge.write("docker-waits")
    client = bridge.client()
    client.hello()
    client.told("waiting for Docker to list the containers", "It takes long: tell the user")
    bridge.write("app-sick")
    bridge.drop("docker-waits")
    client.told("Not connected: the app isn't healthy in 3s: see ", "/serve.log in the devc")
    until(lambda: not any(map(runs, bridge.notes("servers"))), "the server was stopped")
    bridge.drop("app-sick")
    client.told("Connected: ")


def test_a_docker_that_gives_no_answer_ends_the_start(bridge: Bridge) -> None:
    """`make`'s limit: https://github.com/Richard-Lynch/template-core/issues/377."""
    bridge.limit("DOCKER_LIMIT_S", 5)
    bridge.write("slow")
    client = bridge.client()
    client.hello()
    client.told("Not connected: Docker gave no answer in 5s: ")
    until(lambda: not bridge.waiting(), "nothing waits for it")
    bridge.drop("slow")
    client.told("Connected: ", "If the tools aren't in your list")


def test_a_log_that_cannot_be_opened(bridge: Bridge) -> None:
    """It keeps nobody from an app that is up, and is named when the app has to be started."""
    log = bridge.bin.parent / "serve.log"
    log.mkdir()
    client = bridge.client()
    client.hello()
    client.told("Not connected: ", "Is a directory", str(log))
    bridge.serve()
    client.told("Connected: ")


def test_a_connection_that_ends_in_the_middle_of_an_answer(bridge: Bridge) -> None:
    client = bridge.client()
    client.hello()
    client.told("Connected: ")
    bridge.write("cut")
    error = client.ask("tools/call", name="hello_echo")["error"]["message"]
    assert "the app's connection ended: the next tool call connects again" in error
    bridge.drop("cut")
    client.told("Connected: ")
    assert client.tools() == ["hello_echo"]
    assert len(bridge.notes("servers")) == 1


def test_every_call_that_waits_for_a_failed_start_hears_why(bridge: Bridge) -> None:
    bridge.write("up-waits")
    client = bridge.client()
    client.hello()
    calls = [client.begin("tools/call", name=name) for name in ("connect_app", "hello_echo")]
    until((bridge.bin / "up.pid").is_file, "it starts")
    client.ask("ping")  # the bridge has read both calls by now
    bridge.write("up-fails")
    bridge.drop("up-waits")
    for call in calls:
        said = client.reply(call)["result"]["content"][0]["text"]
        assert "devcontainer up failed (1)" in said


def test_a_docker_that_is_down_says_so(bridge: Bridge) -> None:
    bridge.container("down")
    client = bridge.client()
    client.hello()
    worked, said = client.call()
    assert not worked
    assert "Cannot connect to the Docker daemon." in said


def test_an_unproven_pin_starts_nothing(bridge: Bridge) -> None:
    dockerfile = bridge.out / ".devcontainer" / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text().replace("DEVKIT_CORE_REF=", "DEVKIT_CORE_REF=x"))
    client = bridge.client()
    client.hello()
    worked, said = client.call()
    assert not worked
    assert "undo the change to it" in said
    assert [line for line in bridge.log() if not line.startswith("docker ps ")] == []


def test_an_app_that_hangs_or_stops_leaves_no_request_unanswered(bridge: Bridge) -> None:
    client = bridge.client()
    client.hello()
    assert client.call()[0]
    client.leave()
    bridge.limit("MCP_ANSWER_S", 3)
    client = bridge.client()
    client.hello()
    client.told("Connected: ")
    bridge.write("list-waits")
    error = client.ask("tools/list")["error"]["message"]
    assert "the app gave no answer in 3s: see " in error
    bridge.drop("list-waits")
    assert client.tools() == ["hello_echo"]
    assert "error" in client.ask("tools/call", name="hello_exit")  # the server is gone with it
    echo = {"name": "hello_echo"}
    until(lambda: "result" in client.ask("tools/call", **echo), "it has been started again")
    assert client.tools() == ["hello_echo"]
    assert len(bridge.notes("servers")) == 2
    client.leave()


def test_what_the_bridge_answers_by_itself(bridge: Bridge) -> None:
    client = bridge.client()
    # A client that knows newer protocols asks this first, and goes on with `initialize`.
    assert client.ask("server/discover")["error"]["code"] == -32601
    client.hello()
    assert client.ask("ping")["result"] == {}
    assert client.ask("prompts/get")["error"]["code"] == -32601
    client.leave()


# --- the end of a session -------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["stdin", "SIGINT", "SIGTERM"])
def test_a_client_that_goes_while_the_devcontainer_starts(bridge: Bridge, how: str) -> None:
    bridge.write("up-waits")
    client = bridge.client()
    client.hello()
    client.begin("tools/call", name="connect_app")
    until((bridge.bin / "up.pid").is_file, "it starts")
    until(lambda: read(bridge.bin / "up.pid").endswith(b"\n"), "its id is written")
    pid = int(read(bridge.bin / "up.pid"))
    if how == "stdin":
        client.leave()
    else:
        os.kill(client.process.pid, signal.Signals[how])
        assert client.process.wait(DEADLINE_S) == -signal.Signals[how]
    until(lambda: not runs(pid), "the start was ended")
    assert bridge.notes("servers") == []


@pytest.mark.parametrize("how", ["stdin", "SIGTERM", "SIGKILL"])
def test_a_client_that_goes_while_the_app_starts(bridge: Bridge, how: str) -> None:
    """SIGKILL too, which the bridge can't notice: its end in the container does."""
    bridge.write("app-sick")
    client = bridge.client()
    client.hello()
    client.begin("tools/call", name="connect_app")
    until(lambda: bridge.notes("health"), "it starts")
    if how == "stdin":
        client.leave()
    else:
        os.kill(client.process.pid, signal.Signals[how])
        client.process.wait(DEADLINE_S)
    until(lambda: not any(map(runs, bridge.notes("servers"))), "the server was stopped")
    until(lambda: not bridge.relays(), "the connection has ended")


def test_a_bridge_that_is_killed_leaves_no_connection(bridge: Bridge) -> None:
    client = bridge.client()
    client.hello()
    assert client.call()[0]
    assert bridge.relays()
    os.kill(client.process.pid, signal.SIGKILL)
    until(lambda: not bridge.relays(), "the connection has ended")
    (server,) = bridge.notes("servers")
    assert runs(server)


# --- the token ------------------------------------------------------------------------------------


def with_token(bridge: Bridge, project_mk: str = TOKEN_MK) -> None:
    (bridge.out / "project.mk").write_text(project_mk)
    bridge.write("op-value", TOKEN)


def tokens(bridge: Bridge) -> set[str | None]:
    return {m["token"] for m in bridge.notes("messages")}


def assert_kept(bridge: Bridge, client: Client) -> None:
    """The token is in no file, no process's arguments or environment, and nothing that was said.

    But for the file that 1Password's stand-in has it in, and the app's notes here.
    """
    secret = TOKEN.encode()
    processes = [(p / "cmdline", p / "environ") for p in Path("/proc").glob("[0-9]*")]
    assert [str(p) for pair in processes for p in pair if secret in read(p)] == []
    files = [p for p in bridge.bin.parent.rglob("*") if p.is_file()]
    assert [p for p in files if secret in read(p) and p.name not in {"op-value", "messages"}] == []
    assert "made-up" not in json.dumps(client.said)


def test_a_token_from_1password_is_asked_for_at_the_first_use(bridge: Bridge) -> None:
    """Never when a session opens, also with the app up. Every request has it, and nothing else."""
    with_token(bridge)
    bridge.serve()
    client = bridge.client()
    client.hello()
    assert client.tools() == ["connect_app"]
    assert not (bridge.bin / "op.log").exists()
    assert bridge.notes("messages") == []
    assert client.call()[0]
    assert client.call("hello_echo")[0]
    assert tokens(bridge) == {f"Bearer {TOKEN}"}
    assert (bridge.bin / "op.log").read_text().splitlines() == [
        "op read --no-newline op://vault/item/field"
    ]
    assert "asking 1Password for APP_TOKEN" in client.stderr.read_text()
    assert_kept(bridge, client)


def test_a_token_that_is_set_is_used_from_the_start(bridge: Bridge) -> None:
    """Without 1Password. Only the bridge, which was given it, has it in its environment."""
    with_token(bridge)
    bridge.drop("op")
    bridge.drop("op-value")
    bridge.serve()
    client = bridge.client(APP_TOKEN=TOKEN)
    assert client.hello()["serverInfo"]["name"] == "the-app"
    assert client.call("hello_echo")[0]
    assert tokens(bridge) == {f"Bearer {TOKEN}"}
    client.leave()
    assert_kept(bridge, client)


def test_a_1password_that_nobody_answers_is_named_and_given_up(bridge: Bridge) -> None:
    with_token(bridge)
    bridge.limit("OP_LIMIT_S", 5)
    bridge.limit("MCP_ANSWER_S", 1)
    bridge.write("op-says-nothing")
    client = bridge.client()
    client.hello()
    client.told("waiting for 1Password to give APP_TOKEN (unlock its app and approve its prompt)")
    client.told("Not connected: 1Password gave no answer in 5s")
    assert [line for line in bridge.log() if line.startswith("devcontainer")] == []
    bridge.drop("op-says-nothing")
    client.told("Connected: ")
    assert client.tools() == ["hello_echo"]


@pytest.mark.parametrize("status", ["401", "403"])
def test_a_refused_token_is_named_and_not_shown(bridge: Bridge, status: str) -> None:
    """When it connects, and for one tool; the app's own words, which may have it, aren't passed."""
    with_token(bridge)
    client = bridge.client()
    client.hello()
    bridge.write("app-refuses", status)
    worked, said = client.call()
    assert not worked
    assert f"the app refused the token in APP_TOKEN, HTTP {status}" in said
    bridge.drop("app-refuses")
    assert client.call()[0]
    bridge.write("app-refuses", status)
    error = client.ask("tools/call", name="hello_echo")["error"]["message"]
    assert "the app refused the token in APP_TOKEN" in error
    assert_kept(bridge, client)


def test_an_app_that_wants_a_token_nobody_declared(bridge: Bridge) -> None:
    bridge.write("app-refuses", "401")
    client = bridge.client()
    client.hello()
    worked, said = client.call()
    assert not worked
    assert "project.mk names none (SECRETS_FOR_mcp), HTTP 401" in said


def test_a_token_goes_to_this_app_alone(bridge: Bridge, tmp_path: Path) -> None:
    """Not to where the app redirects, and not to a proxy."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        other.settimeout(0)
        address = f"http://127.0.0.1:{other.getsockname()[1]}"
        with_token(bridge)
        bridge.write("app-redirects", f"{address}/mcp")
        client = bridge.client(http_proxy=address, HTTP_PROXY=address, ALL_PROXY=address)
        client.hello()
        worked, said = client.call()
        assert not worked
        assert "the app answered HTTP 307" in said
        assert tokens(bridge) == {f"Bearer {TOKEN}"}
        with pytest.raises(BlockingIOError):
            other.accept()


@pytest.mark.parametrize(
    ("project_mk", "value", "why"),
    [
        (TOKEN_MK, f"{TOKEN} x", "APP_TOKEN (SECRETS_FOR_mcp) can't be a Bearer token"),
        (TOKEN_MK, f"{TOKEN}\nx", "APP_TOKEN (SECRETS_FOR_mcp) can't be a Bearer token"),
        (f"SECRET_APP_TOKEN := {TOKEN}\nSECRETS_FOR_mcp := APP_TOKEN\n", TOKEN, "has to be where"),
        (f"{TOKEN_MK}SECRETS_FOR_mcp += B\nSECRET_B := op://a/b/c\n", TOKEN, "that is one word"),
    ],
    ids=["a space", "a line end", "a committed value", "two names"],
)
def test_a_wrong_token_is_an_error_without_its_value(
    bridge: Bridge, project_mk: str, value: str, why: str
) -> None:
    with_token(bridge, project_mk)
    bridge.write("op-value", value)
    client = bridge.client()
    client.hello()
    worked, said = client.call()
    assert not worked
    assert why in said
    assert "made-up" not in json.dumps(client.said) + client.stderr.read_text()
    assert bridge.notes("servers") == []


def test_the_documented_token_works(bridge: Bridge) -> None:
    doc = (bridge.out / "docs" / "template" / "python.md").read_text()
    (example,) = re.findall(r"```make\n(SECRET_.*?)```", doc, re.DOTALL)
    with_token(bridge, example)
    client = bridge.client()
    client.hello()
    assert client.call()[0]
    assert tokens(bridge) == {f"Bearer {TOKEN}"}
