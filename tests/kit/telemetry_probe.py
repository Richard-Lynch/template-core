"""What test runs of a generated app send, with everything asking them to (D179).

A script for the project's own environment (standard library alone): run it in the app's `python/`
with the package's name. New test files, pytest runs that a person or CI may start, and a listener
on this machine in place of Logfire and an OTLP collector. It prints each run's exit status and the
paths that arrived, as JSON. `check_telemetry` in tests/test_e2e.py says what they should be.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

LIMIT_S = 120  # for what should take seconds: a stall ends with every process of the run
CHILD = """
import logfire, {package}.module
logfire.configure(console=False)
logfire.info("checked")
logfire.force_flush()
"""
# One way to send each.
TESTS = {
    "plugin": "def test_nothing(): pass",
    "standalone": """
from fastapi import FastAPI
from fastapi.testclient import TestClient

def test_an_app_of_its_own():
    with TestClient(FastAPI()) as client:
        client.get("/")
""",
    "app": """
import logfire
from {package} import observability

def test_the_app():
    observability.configure(service="test", export_telemetry=True)
    logfire.info("checked")
    assert logfire.force_flush()
""",
    "child": f"""
import subprocess, sys

def test_a_process():
    subprocess.run([sys.executable, "-c", '''{CHILD}'''], check=True, timeout={LIMIT_S // 2})
""",
}
BARE = ("-o", "addopts=")
received: set[str] = set()


class Listener(BaseHTTPRequestHandler):
    """Answers as Logfire does, and keeps each request's path."""

    def answer(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        received.add(self.path)
        body = b'{"project_name": "p", "project_url": "http://127.0.0.1"}'
        body = body if self.path == "/v1/info" else b""
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ruff: ignore[mixed-case-variable-in-class-scope] the names http.server calls
    do_GET = do_POST = answer

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        pass


def environment(url: str, package: str) -> dict[str, str]:
    """This one, with every way to send switched on."""
    ours = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(("LOGFIRE_", "OTEL_", "PYTEST_"))
        and not name.upper().endswith(("_PROXY", "_EXPORT_TELEMETRY"))
    }
    exporters = {f"OTEL_{signal_}_EXPORTER": "otlp" for signal_ in ("TRACES", "METRICS", "LOGS")}
    return (
        ours
        | exporters
        | {
            "CI": "true",
            "NO_PROXY": "*",
            "LOGFIRE_TOKEN": "made-up",
            "LOGFIRE_BASE_URL": url,
            "LOGFIRE_SEND_TO_LOGFIRE": "true",
            "OTEL_EXPORTER_OTLP_ENDPOINT": url,
            "FASTAPI_OTEL_AUTO_CONFIGURE": "true",
            f"{package.upper()}_EXPORT_TELEMETRY": "true",
            f"{package}_export_telemetry": "true",  # read in any case
        }
    )


def run(args: list[str], cwd: Path, env: dict[str, str]) -> dict[str, object]:
    """One pytest run: its status, its output's end and what arrived."""
    received.clear()
    with subprocess.Popen(
        [sys.executable, "-m", "pytest", *args],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,  # so that all of it can be killed
    ) as process:
        try:
            output, _ = process.communicate(timeout=LIMIT_S)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
    return {"status": process.returncode, "sent": sorted(received), "output": output[-3000:]}


def main(package: str) -> None:
    """Run them all, and print the results."""
    python = Path.cwd()
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Listener) as server,
        tempfile.TemporaryDirectory(prefix="telemetry_probe_", dir=python) as made,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        env = environment(f"http://127.0.0.1:{server.server_port}", package)
        # Beside tests/, so that the project's own tests/conftest.py has no part in it.
        folder = Path(made)
        for name, text in TESTS.items():
            (folder / f"test_{name}.py").write_text(text.replace("{package}", package))
        worker = ["-n", "1", "--no-cov", "--logfire"]
        bare_env = env | {"PYTEST_ADDOPTS": "-o addopts= --logfire"}
        from_root = str(folder.relative_to(python.parent))
        results = {
            "with a worker": run([*worker, folder.name], python, env),
            "without addopts": run([*BARE, folder.name], python, env),
            "PYTEST_ADDOPTS": run([folder.name], python, bare_env),
            "from the repo's root": run([*worker, from_root], python.parent, env),
        }
        # Without python/conftest.py each of them sends, or the runs above would prove nothing.
        for name in TESTS:
            others = () if name == "plugin" else ("--no-logfire",)
            file = f"{folder.name}/test_{name}.py"
            results[f"control: {name}"] = run([*BARE, "--noconftest", *others, file], python, env)
        server.shutdown()
    sys.stdout.write(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
