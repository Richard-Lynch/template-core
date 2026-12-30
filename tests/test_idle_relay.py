"""The whole relay, as a process, against a small app that the test starts and ends.

https://github.com/Richard-Lynch/template-core/issues/574: a relay whose app has gone ends by
itself, but not while a request still waits for its answer.
"""

import json
import re
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.kit.render import TEMPLATE

GATE_S = 30
HELLO: dict[str, object] = {"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": "2025-03-26"}}


class App:
    """An app on a free port: /healthz, and /mcp, whose `tools/call` waits for ``gate``."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.notified = threading.Event()  # the relay's `initialized` was served
        self.arrived = threading.Event()  # a tools/call is being served
        app = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, status: int, body: dict[str, object] | None) -> None:
                data = json.dumps(body).encode() if body else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self.reply(200, {"status": "ok"})

            def do_POST(self) -> None:
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if message.get("method") == "tools/call":
                    app.arrived.set()
                    app.gate.wait(GATE_S)
                    self.reply(200, {"jsonrpc": "2.0", "id": message["id"], "result": "late"})
                elif message.get("method") == "initialize":
                    self.reply(200, HELLO)
                else:
                    self.reply(202, None)
                    app.notified.set()

            def log_message(self, format: str, *args: object) -> None:  # ruff: ignore[builtin-argument-shadowing] the parent's name
                pass

        with closing(socket.socket()) as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close_listening_socket(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def app() -> Iterator[App]:
    made = App()
    yield made
    made.gate.set()
    made.close_listening_socket()


@pytest.fixture
def relay(tmp_path: Path, app: App) -> Iterator[subprocess.Popen[str]]:
    """`dev.py relay` in a copy whose port is the app's and whose watch looks every 0.3 s."""
    text = (TEMPLATE / "template/tools/dev.py").read_text()
    text = re.sub(r"^APP_PORT = \d+", f"APP_PORT = {app.port}", text, flags=re.MULTILINE)
    text = re.sub(r"^RELAY_WATCH_S = \d+", "RELAY_WATCH_S = 0.3", text, flags=re.MULTILINE)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "dev.py").write_text(text)
    process = subprocess.Popen(
        [sys.executable, str(tmp_path / "tools" / "dev.py"), "relay"],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "IN_DEVCONTAINER": "1"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdin is not None
    told = {"start": False, "token": "", "hello": {}, "name": ""}
    process.stdin.write(json.dumps(told) + "\n")
    process.stdin.flush()
    assert process.stdout is not None
    assert json.loads(process.stdout.readline())["result"] == HELLO["result"]  # connected
    assert app.notified.wait(20)
    yield process
    process.kill()
    process.wait()
    process.stdin.close()
    process.stdout.close()


def test_a_relay_ends_by_itself_when_the_app_has_gone(
    app: App, relay: subprocess.Popen[str]
) -> None:
    app.close_listening_socket()
    assert relay.wait(20) == 0  # its client is still connected


def test_a_request_that_waits_is_answered_before_the_relay_ends(
    app: App, relay: subprocess.Popen[str]
) -> None:
    """The app closes its port as it shuts down, and still answers."""
    assert relay.stdin is not None
    assert relay.stdout is not None
    call = {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {}}
    relay.stdin.write(json.dumps(call) + "\n")
    relay.stdin.flush()
    assert app.arrived.wait(20)
    app.close_listening_socket()
    with pytest.raises(subprocess.TimeoutExpired):  # several looks, and it waits
        relay.wait(2)
    app.gate.set()
    assert json.loads(relay.stdout.readline())["result"] == "late"
    assert relay.wait(20) == 0
