"""Render a project, build its compose devcontainer and run its gate exactly as CI does.

Slow (image builds + dependency installs). Needs a docker daemon and node: `make e2e` in this
repo's devcontainer has both. Renders under the pytest basetemp (`.e2e/` in the checkout, so the
nested devcontainers' bind mounts name paths the host daemon can see). Every rendered checkout is
taken down with `make clean`, and nothing it made may be left in Docker.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.kit.ansible_project import BUILD_TARGET, ROOT, fingerprint, populate, replace
from tests.kit.answers import answers, assert_no_conflicts
from tests.kit.docker import (
    CHECKOUT_LABEL,
    CI_ENV,
    Devcontainer,
    assert_cleaned,
    docker,
    environment_directory,
    environment_hash,
    environment_size,
    host,
    host_env,
    networks,
    project_name,
    service_logs,
)
from tests.kit.files import ca_check_script, load
from tests.kit.gate import WARNING, assert_no_diff, assert_warning_free
from tests.kit.host import FAKE_OP
from tests.kit.render import TemplateRepo, add_module, commit, copy_template, git, render, update
from tests.kit.timing import STEPS

pytestmark = pytest.mark.e2e
IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}

PROJECT_ANSIBLE_CORE = (2, 22, 1)  # the least that template/ansible-project/pyproject.toml takes
ANSWERS: dict[str, dict[str, object]] = {
    "app": {
        "kind": "app",
        "interfaces": ["rest", "mcp", "cli", "worker"],
        "stacks": ["python", "db"],
    },
    "library": {"kind": "library", "features": ["data"]},
    "deploy": {"stacks": ["deploy"]},  # an Ansible repo that deploys
    "db": {"stacks": ["db"]},  # no python: Postgres for a repo of another stack (web, say)
    "web": {"stacks": ["python", "web"], "kind": "app", "interfaces": ["rest", "mcp"]},
    "ansible": {"stacks": ["ansible"]},  # a standalone collection
    "ansible-project": {"stacks": ["ansible-project"]},  # a site play with roles of its own
    "editor": {"stacks": [], "ansible_project": "automation"},  # an Ansible project of its own
}
# To write a lock: a GitHub job's UV_LOCKED=1 would only check one.
UNLOCKED = {"UV_LOCKED": "false"}
# That project: a module that uses one of its own, on another Python than the dev image's.
AUTOMATION = {
    ".python-version": "3.13\n",
    "ansible.cfg": "[defaults]\nlibrary = plugins/modules\nmodule_utils = plugins/module_utils\n",
    "pyproject.toml": """\
[project]
name = "automation"
version = "0"
requires-python = ">=3.13"
dependencies = ["ansible-core==2.21.*"]
[dependency-groups]
dev = ["ansible-lint", "pyrefly"]
[tool.uv]
package = false
exclude-newer = "7 days"
""",
    "plugins/modules/probe.py": """\
import sys

from ansible.module_utils.basic import AnsibleModule


def main() -> None:
    module = AnsibleModule(argument_spec={})
    module.exit_json(changed=False, ran_on=sys.prefix)


main()
""",
    "PURPOSE.md": """\
---
name: automation
purpose: An Ansible project of the repo's own.
owner: project
committed: true
contents: [plugins/]
---

# automation
""",
}


@pytest.fixture
def workspace(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    capsys: pytest.CaptureFixture[str],
) -> Iterator[Path]:
    """A rendered project bootstrapped as L1 does it (`make bootstrap`, without GitHub)."""
    kind = request.param
    name = f"e2e-{kind}"
    # From a released template repo, as a real project is, so the app can take a copier update.
    template = TemplateRepo.snapshot(tmp_path_factory.mktemp("template") / "template-core")
    out = render(
        tmp_path_factory.mktemp(kind) / name,
        ANSWERS[kind],
        template=template.path,
        vcs_ref="v1.0.0",
        project_name=name,
    )
    dc = Devcontainer(out)
    try:
        if own := ANSWERS[kind].get("ansible_project"):
            for file, text in AUTOMATION.items():
                (out / str(own) / file).parent.mkdir(parents=True, exist_ok=True)
                (out / str(own) / file).write_text(text)
            host(out, "uv", "--directory", str(own), "lock", env=UNLOCKED)
        # git init, the devcontainer (postCreate `make setup`: hooks, the lockfiles), and the first
        # commit with the hooks running in it; the committed devcontainer-lock.json is left as it is
        # (D83), so the tree is clean after it.
        bootstrap = host(out, "make", "bootstrap", "ARGS=--local", env=IDENTITY_ENV)
        assert_warning_free(bootstrap)
        assert git(out, "status", "--porcelain") == ""
        assert git(out, "rev-list", "--count", "HEAD").strip() == "1"
        tracked = git(out, "ls-files")
        for stack, lock in (
            ("ansible", "ansible/uv.lock"),
            ("ansible-project", "ansible-project/uv.lock"),
            ("deploy", "deploy/uv.lock"),
            ("python", "python/uv.lock"),
            ("web", "web/pnpm-lock.yaml"),
        ):
            assert ((out / stack).is_dir()) is (lock in tracked), lock
        dc.up("--remove-existing-container", *CI_ENV)  # CI flow: postCreate under UV_LOCKED=1
        yield out
    finally:
        try:
            dc.remove()
        finally:
            with capsys.disabled():  # in every log, passed or failed: slow growth shows
                sys.stdout.write(f"\n{STEPS.report(request.node.name)}\n")


def gate(dc: Devcontainer) -> None:
    """Run CI's every-repo jobs (`make check`, `make audit`): pass, no warnings, rewrite nothing."""
    for target in ("check", "audit"):
        output = dc.exec("make", target)
        found = [m.group(0) for m in WARNING.finditer(output)]
        assert not found, f"make {target}:\n" + "\n".join(found)
    assert_no_diff(dc.workspace)
    assert not list(dc.workspace.rglob("*.pyc"))  # ignored by git, so no diff would show it


IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")
CLEAN = '"""Scratch."""\n\nX = 1\n'
UNUSED_IMPORT = '"""Scratch."""\n\nimport os\n\nX = 1\n'
RUFF_FAILED = re.compile(r"^\s*ruff check\.+Failed$", re.MULTILINE)  # indented under its project


def assert_hooks_rejected(output: str) -> None:
    """The commit failed on the hooks' verdict, not on git plumbing (issue #33)."""
    assert RUFF_FAILED.search(output), output[-8000:]
    assert "index.lock" not in output


def mcp_session(
    workspace: Path, *requests: tuple[str, Mapping[str, object]], killed: bool = False
) -> list[dict[str, Any]]:
    """Speak MCP with the command in `.mcp.json`, as Claude Code does: a result per request. One
    that isn't done yet, as its answer says, is sent again. Then the client goes, or kills it."""
    command = json.loads((workspace / ".mcp.json").read_text())["mcpServers"]["e2e-app"]
    results: list[dict[str, Any]] = []
    with subprocess.Popen(
        [command["command"], *command["args"]],
        cwd=workspace,
        env=host_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,  # a timeout kills the whole bridge, not only its first process
    ) as proc:
        assert proc.stdin is not None
        assert proc.stdout is not None
        killer = threading.Timer(180, os.killpg, (proc.pid, signal.SIGKILL))
        killer.start()
        try:
            while len(results) < len(requests):
                method, params = requests[len(results)]
                message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()
                reply: dict[str, Any] = {}
                while "id" not in reply:
                    line = proc.stdout.readline()
                    assert line, f"the bridge closed stdout early; results so far: {results}"
                    reply = json.loads(line)  # anything that isn't JSON-RPC on stdout fails here
                if "Not yet: " not in json.dumps(reply):
                    results.append(reply["result"])
        finally:
            killer.cancel()
            if killed:
                proc.kill()
            proc.stdin.close()
            proc.wait(60)
    return results


# Until none runs: grep fails then. It isn't one itself, as no argument of it is `relay` alone.
NO_RELAY = """for _ in $(seq 60); do
    grep -lsz '^relay$' /proc/[0-9]*/cmdline || exit 0
    sleep 1
done
exit 1"""


def check_mcp_bridge(dc: Devcontainer) -> None:
    """Claude Code's view (O16): `.mcp.json` connects to this checkout's app, and starts it when a
    session first uses it. The next session finds it up. Neither leaves its end in the container."""
    workspace = dc.workspace
    client = {"name": "e2e", "version": "0"}
    params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client}
    listing: tuple[str, dict[str, object]] = ("tools/list", {})
    echo = ("tools/call", {"name": "hello_echo", "arguments": {"text": "Ada"}})
    connect = ("tools/call", {"name": "connect_app"})
    with STEPS.step(f"{workspace.name}, host: MCP over stdio (starts the dev server)"):
        first = mcp_session(workspace, ("initialize", params), listing, connect, listing, echo)
    opened, before, connected, after, echoed = first
    assert "call `connect_app`" in opened["instructions"]
    assert [tool["name"] for tool in before["tools"]] == ["connect_app"]
    assert "- hello_*: " in connected["content"][0]["text"], connected  # the app's module list
    assert "hello_echo" in [tool["name"] for tool in after["tools"]]
    assert echoed["structuredContent"]["text"] == "Ada"
    with STEPS.step(f"{workspace.name}, host: MCP over stdio, the app is up"):
        opened, echoed = mcp_session(workspace, ("initialize", params), echo, killed=True)
    assert opened["serverInfo"]["name"] == "e2e-app"  # the app's own answer
    assert echoed["structuredContent"]["text"] == "Ada"
    dc.exec("sh", "-c", NO_RELAY)


def check_interrupt(dc: Devcontainer) -> None:
    """Stopping `make serve` on the host ends the server in the devcontainer: once make returns, the
    port is free (https://github.com/Richard-Lynch/template-core/issues/282)."""
    url = "http://127.0.0.1:8000/healthz"
    uvicorn = "grep -lz 'uvicor[n]' /proc/[0-9]*/cmdline 2>/dev/null || true"  # not itself
    with (
        STEPS.step(f"{dc.workspace.name}, host: make serve, stopped"),
        tempfile.TemporaryFile("w+") as log,
        subprocess.Popen(
            ["make", "serve"],
            cwd=dc.workspace,
            env=host_env(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as serve,
    ):
        try:
            assert json.loads(get(dc, url, limit_s=180)) == {"status": "ok"}
            assert "/proc/" in dc.exec("sh", "-c", uvicorn, limit_s=60)
            serve.terminate()  # make alone gets it
            code = serve.wait(60)
        finally:  # leaving the block waits for it; a server that it leaves goes with `workspace`
            reap(serve)
        log.seek(0)
        said = log.read()
    assert code == -signal.SIGTERM, said
    assert "Application shutdown complete" in said  # asked, not killed
    assert "/proc/" not in dc.exec("sh", "-c", uvicorn, limit_s=60)
    closed = f"curl --silent --max-time 10 {url} || echo closed"
    assert "closed" in dc.exec("sh", "-c", closed, limit_s=60)


# A made-up 1Password reference, put together so that no scanner reports this file.
MADE_UP = "op:" + "//Homelab"
FORWARDING_MK = f"""
FORWARD_ENV += EXAMPLE NOT_SET
SECRET_API_KEY := {MADE_UP}/item/field
SECRETS_FOR_probe := API_KEY
ifeq ($(IN_DEVCONTAINER),1)
.PHONY: probe
probe:
	@python3 logs/probe.py
endif
"""
# In the devcontainer: note what arrived and every process whose arguments have the secret, then
# wait to be looked at from outside.
FORWARDING_PROBE = """
import json, os, time
from pathlib import Path
def arguments(process):
    try:
        return (process / "cmdline").read_bytes()
    except OSError:
        return b""
secret = os.environ["API_KEY"].encode()
shown = [str(p) for p in Path("/proc").glob("[0-9]*") if secret in arguments(p)]
names = ("EXAMPLE", "NOT_SET")
found = {"env": {n: os.environ.get(n) for n in names}, "size": len(secret), "shown": shown}
Path("logs/probe.part").write_text(json.dumps(found))
Path("logs/probe.part").rename("logs/probe.json")
deadline = time.monotonic() + 120
while not Path("logs/probe.go").exists() and time.monotonic() < deadline:
    time.sleep(0.1)
"""


def check_forwarding(dc: Devcontainer, tmp: Path) -> None:
    """D182: a target gets the project's setting as it was set, and its secret without a trace of it
    in any process's arguments, `docker inspect`, the checkout or the output, while it runs."""
    value = "made-up $(id) 'q' \"d\"\nlast line of it"
    setting = '[{"a": "it\'s $HOME"}]\n\n'
    project_mk, logs = dc.workspace / "project.mk", dc.workspace / "logs"
    before = project_mk.read_text()
    (tmp / "op").write_text(FAKE_OP)
    (tmp / "op").chmod(0o755)
    (tmp / "op-value").write_text(value)
    env = host_env() | {"EXAMPLE": setting, "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}"}
    env.pop("CI", None)  # there `op` is never asked
    project_mk.write_text(before + FORWARDING_MK)
    (logs / "probe.py").write_text(FORWARDING_PROBE)
    try:
        with (
            STEPS.step(f"{dc.workspace.name}, host: a target with a setting and a secret"),
            tempfile.TemporaryFile("w+") as log,
            subprocess.Popen(
                ["make", "probe"],
                cwd=dc.workspace,
                env=env,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
            ) as probe,
        ):
            deadline = time.monotonic() + 120
            while not (logs / "probe.json").exists() and probe.poll() is None:
                assert time.monotonic() < deadline, "the probe never ran"
                time.sleep(0.1)
            ours = [arguments(p) for p in Path("/proc").glob("[0-9]*")]
            assert any(
                b"\0EXAMPLE=" in line for line in ours
            )  # it is looking: the setting is an argument
            part = value.splitlines()[-1]
            assert [line for line in ours if part.encode() in line] == []
            containers = docker("ps", "--quiet", "--filter", f"name={project_name(dc.workspace)}")
            inspected = subprocess.check_output(["docker", "inspect", *containers], text=True)
            assert "Config" in inspected
            assert part not in inspected
            (logs / "probe.go").touch()
            code = probe.wait(60)
            log.seek(0)
            said = log.read()
        assert (code, said) == (0, "dev.py: asking 1Password for API_KEY\n")
        found = json.loads((logs / "probe.json").read_text())
        assert found["env"] == {"EXAMPLE": setting, "NOT_SET": None}
        assert (found["size"], found["shown"]) == (len(value), [])
        for path in (dc.workspace / ".env", *(dc.workspace / ".git").glob("dev-run-*/*")):
            assert part not in path.read_text()
        assert dc.stdout("sh", "-c", f"grep -rlF '{part}' /tmp /home /run || echo none") == "none\n"
        assert "env: none" in dc.stdout("sh", "-c", 'echo "env: ${API_KEY:-none}"')  # that run only
    finally:
        project_mk.write_text(before)
        for name in ("probe.py", "probe.json", "probe.go"):
            (logs / name).unlink(missing_ok=True)


def arguments(process: Path) -> bytes:
    try:
        return (process / "cmdline").read_bytes()
    except OSError:  # it has ended
        return b""


def check_args(dc: Devcontainer) -> None:
    """D172: tests run with ARGS pass without the coverage floor, also many times over the
    workers, each time in its own rolled-back transaction. ARGS not typed keeps the floor."""
    tests = "tests/modules/hello/test_db.py"
    repeated = dc.exec("make", "python-test", f"ARGS={tests} --count=10 -x")
    assert "20 passed" in repeated
    assert "the coverage floor was not applied" in repeated
    with pytest.raises(pytest.fail.Exception, match=r"Required test coverage of \S+ not reached"):
        dc.exec("env", f"ARGS={tests}", "make", "python-test")
    with pytest.raises(pytest.fail.Exception, match="no tests ran"):
        dc.exec("make", "python-test", "ARGS=-k nosuchtest")
    # https://github.com/Richard-Lynch/template-core/issues/214: none of these runs, nor the gate's,
    # left a coverage data file where pytest-cov would (COVERAGE_FILE in the image, or python/), or
    # its own directory (/tmp/coverage.*)
    list_data = 'ls -A "$(dirname "$COVERAGE_FILE")" python | grep -E "^[.]?coverage([.]|$)"'
    assert dc.stdout("sh", "-c", f"{list_data} || echo none").split() == ["none"]


def check_telemetry(dc: Devcontainer) -> None:
    """D179: a test run sends nothing, however pytest is started and with everything asking it to;
    without python/conftest.py the same tests send."""
    probe = dc.workspace / "logs" / "telemetry_probe.py"  # ignored by git
    probe.write_text((Path(__file__).parent / "kit" / "telemetry_probe.py").read_text())
    package = str(answers(dc.workspace)["package_name"])
    command = f"cd python && uv run python ../logs/{probe.name} {package}"
    runs = json.loads(dc.stdout("sh", "-c", command))
    probe.unlink()
    assert {name for name, run in runs.items() if run["status"] != 0} == set(), runs
    sent = {name: "/v1/traces" in run["sent"] for name, run in runs.items()}
    assert sent == {name: name.startswith("control: ") for name in runs}, runs
    assert all(run["sent"] == [] for name, run in runs.items() if not sent[name]), runs
    assert "--logfire: off, tests never send telemetry" in runs["with a worker"]["output"]


# A setting with no default: the app refuses to start without it, as a credential's field does.
SMOKE_FIELD = "    smoke_probe: str\n"
SMOKE_VALUE = "only-for-the-smoke-run"
SMOKE_TOML = f"""# Made up for `make smoke`. Never a real credential.
[made-up-settings]
E2E_APP_SMOKE_PROBE = "{SMOKE_VALUE}"
"""


def check_smoke(dc: Devcontainer) -> None:
    """CI's smoke job: docker-outside-of-docker builds the prod image (python/Dockerfile) and probes
    it. D192: an app with a setting that it can't start without fails, and the error says which,
    and it passes with the project's `python/smoke.toml`, so only because of that file."""
    settings = dc.workspace / "python" / "src" / "e2e_app" / "settings.py"
    made_up = dc.workspace / "python" / "smoke.toml"
    before = settings.read_text()
    first = "    log_level: "
    assert before.count(first) == 1
    assert not made_up.exists()  # the template ships none
    settings.write_text(before.replace(first, SMOKE_FIELD + first))
    try:
        with pytest.raises(pytest.fail.Exception) as refused:
            dc.exec("make", "smoke")
        said = str(refused.value)
        assert "the app exited with status 1 before it was healthy. The end of its log:" in said
        assert re.search(r"\| smoke_probe\s+\|\s+Field required", said), said[-4000:]
        assert "healthz: healthy" not in said
        made_up.write_text(SMOKE_TOML)
        smoke = dc.exec("make", "smoke")
        assert "made-up settings from python/smoke.toml: E2E_APP_SMOKE_PROBE" in smoke
        assert "healthz: healthy" in smoke
        assert "mcp: {" in smoke
        assert SMOKE_VALUE not in smoke  # the names are printed, the values aren't
    finally:  # the dev server, the tests and the gate that follow get no such setting
        settings.write_text(before)
        made_up.unlink(missing_ok=True)
    assert git(dc.workspace, "status", "--porcelain") == ""


# Run as root in a throwaway container of the prod image: one of two CAs made here joins the
# system's store, then the app's own user calls both servers with the app's HTTP client and no TLS
# option.
TLS_SETUP = """set -eu
mkdir /tls && cd /tls
for ca in trusted stranger; do
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$ca CA" -keyout $ca-ca.key \\
    -addext "keyUsage=critical,keyCertSign,cRLSign" -out $ca-ca.crt
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=localhost" -keyout $ca.key \\
    -CA $ca-ca.crt -CAkey $ca-ca.key -addext "subjectAltName=DNS:localhost" \\
    -addext "basicConstraints=critical,CA:FALSE" -out $ca.crt
done
cp trusted-ca.crt /usr/local/share/ca-certificates/
update-ca-certificates >/dev/null
chmod -R a+rX /tls
exec setpriv --reuid=10001 --regid=10001 --clear-groups python -c "$TLS_CALLS"
"""
TLS_CALLS = """
import http.server, json, ssl, threading
import httpx2

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()
    def log_message(self, *args):
        pass

def call(ca, host):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"/tls/{ca}.crt", f"/tls/{ca}.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        return str(httpx2.get(f"https://{host}:{server.server_port}/").status_code)
    except httpx2.ConnectError as error:
        return str(error)

print(json.dumps({
    "trusted": call("trusted", "localhost"),
    "another name": call("trusted", "127.0.0.1"),
    "stranger": call("stranger", "localhost"),
}))
"""


# The same image with its store emptied: the Dockerfile's own last build step, as the app's user.
NO_STORE = """set -eu
rm -rf /etc/ssl/certs
exec setpriv --reuid=10001 --regid=10001 --clear-groups python -c "$CA_CHECK"
"""


def check_tls(workspace: Path, image: str) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/401: with nothing set, the prod image's
    HTTP client trusts what the system's store trusts, and still refuses a certificate of another CA
    or for another name. No network: the servers are the container's own. And the build step that
    passed for this image fails in it once its certificates are gone, so an image without them is
    never built."""
    run = ["docker", "run", "--rm", "--network=none", "--user=0"]
    done = subprocess.run(
        [*run, f"--env=TLS_CALLS={TLS_CALLS}", image, "sh", "-c", TLS_SETUP],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    said = json.loads(done.stdout)
    assert said["trusted"] == "204", said
    assert "CERTIFICATE_VERIFY_FAILED" in said["another name"], said
    assert "CERTIFICATE_VERIFY_FAILED" in said["stranger"], said

    script = ca_check_script(workspace / "python" / "Dockerfile")
    refused = subprocess.run(
        [*run, f"--env=CA_CHECK={script}", image, "sh", "-c", NO_STORE],
        capture_output=True,
        text=True,
        check=False,
    )
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "no CA certificates in /etc/ssl/certs" in refused.stderr, refused.stderr


def check_image(workspace: Path) -> None:
    """`make python-image` on the host (D206): what `.github/workflows/image.yml` publishes, built
    here under a name of the test's. It is the stage the smoke test probed, a non-root user running
    the app, and `make clean` can find it. Built after the smoke test's image, of the same stage
    and the same sources: Docker refuses to remove by its id an image that two names share, so
    this one shares its id with no other, and the fixture's `make clean` has to remove both."""
    name = f"{workspace.name}-published:e2e"
    host(workspace, "make", "python-image", f"PYTHON_IMAGE={name}")
    inspect = ["docker", "image", "inspect", name]
    inspected = subprocess.run(inspect, capture_output=True, text=True, check=True).stdout
    (image,) = json.loads(inspected)
    assert image["Config"]["User"] == "10001:10001"
    assert image["Config"]["Cmd"][0] == "uvicorn"
    assert image["Config"]["Labels"][CHECKOUT_LABEL] == str(workspace)
    labelled = f"label={CHECKOUT_LABEL}={workspace}"
    row = "{{.ID}}={{.Repository}}:{{.Tag}}"
    names = docker("images", "--no-trunc", "--format", row, "--filter", labelled)
    assert f"{image['Id']}={name}" in names
    assert len(names) > 1, "the smoke test's image is still here too"
    assert [row.split("=")[0] for row in names].count(image["Id"]) == 1, names
    check_tls(workspace, name)


AFFECTED = "v2.8.0"  # a release whose production image had no CA certificates (issue 401)


def check_updated_app(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/401, for an app that exists already:
    one rendered from an affected release takes the update with no conflict, and the image it then
    builds from its own sources passes the same checks as a new app's. It is locked here and has no
    devcontainer: `make python-image` is a host target, and needs no more than the lockfile."""
    name = "e2e-updated"
    repo = TemplateRepo.at(tmp_path / "template-core", AFFECTED)
    out = render(
        tmp_path / "updated" / name,
        ANSWERS["app"],
        template=repo.path,
        vcs_ref="v1.0.0",
        project_name=name,
    )
    assert "ca-certificates" not in (out / "python" / "Dockerfile").read_text()
    # The app has no lockfile yet, and a GitHub job's UV_LOCKED would only check one.
    unlocked = {name: value for name, value in os.environ.items() if name != "UV_LOCKED"}
    subprocess.run(["uv", "lock", "--directory", str(out / "python")], check=True, env=unlocked)
    commit(out, "copier copy")
    repo.release_working_tree("v1.1.0")
    update(out, vcs_ref="v1.1.0")
    assert_no_conflicts(out)
    try:
        image = f"{name}:e2e"
        host(out, "make", "python-image", f"PYTHON_IMAGE={image}")
        check_tls(out, image)
    finally:
        Devcontainer(out).remove()


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_app(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    gate(dc)

    check_args(dc)
    check_telemetry(dc)


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_an_app_runs(workspace: Path, tmp_path: Path) -> None:
    """Its worker, production image, dev server, MCP bridge and command line."""
    dc = Devcontainer(workspace)
    # The compose worker (from dev's venv, after `make setup`) runs a deferred job.
    try:
        pinged = dc.exec("make", "worker-ping")
    except pytest.fail.Exception as failed:  # say why: the worker's own log (#74)
        pytest.fail(f"{failed}\nworker log:\n{service_logs(workspace, 'worker')}")
    assert "ping: succeeded" in pinged
    # The worker's watcher killed (not the Python worker): one new watcher, and one new worker, the
    # old one ended first (D226). It still takes jobs.
    check_supervised(
        workspace,
        "worker",
        victim=("bin/watchfiles",),
        tree=("-worker",),
    )
    assert "ping: succeeded" in dc.exec("make", "worker-ping")

    check_smoke(dc)
    check_image(workspace)
    check_updated_app(tmp_path)

    check_interrupt(dc)
    check_mcp_bridge(dc)

    # The cli interface (#69): the app's command line mounts each module's commands by discovery,
    # `<app> <module> <command>`; hello's echo goes through its service to Postgres and back. Its
    # stdout is the result alone: the service's log goes to stderr (`logs_to_stderr`, #90).
    assert json.loads(dc.stdout("e2e-app", "hello", "echo", "--text", "Ada"))["text"] == "Ada"

    # `make` on the host runs the target in the devcontainer; `make urls` finds the published ports.
    assert "the gate: everything CI checks" in host(workspace, "make")  # `make` alone = help
    assert re.search(r"app \(REST .*\): http://127\.0\.0\.1:\d+", host(workspace, "make", "urls"))


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_app_modules(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    # `make module` on the host (D64): the bridge carries NAME and DESCRIPTION verbatim into the
    # devcontainer, copier renders the module, and the gate still passes with no warnings.
    host(
        workspace,
        "make",
        "module",
        "NAME=probe_notes",
        "DESCRIPTION=It's $0: free.",
        "DB=1",
        "WORKER=1",
    )
    module = workspace / "python" / "src" / "e2e_app" / "modules" / "probe_notes" / "module.py"
    assert 'DESCRIPTION = "It\'s $0: free."' in module.read_text()
    # With the db stack the module has a repository, whose table needs its first revision: on the
    # project's own branch, apart from hello's. Then down and up again on this checkout's database.
    assert (module.parent / "adapters" / "tasks.py").is_file()  # WORKER=1: its job
    assert (module.parent / "adapters" / "db.py").is_file()
    host(workspace, "make", "db-revision", "MSG=probe notes")
    versions = workspace / "python" / "src" / "e2e_app" / "migrations" / "versions"
    (revision,) = versions.glob("*_probe_notes.py")
    assert 'branch_labels: str | Sequence[str] | None = ("e2e_app",)' in revision.read_text()
    assert "probe_notes_echoes" in revision.read_text()
    dc.exec("make", "db-downgrade", "REV=e2e_app@base")
    dc.exec("make", "db-migrate")
    git(workspace, "add", "-A")
    git(workspace, "commit", "--quiet", "--no-verify", "-m", "add probe_notes")
    gate(dc)

    # An integration (#43), rendered as `dk module new --kind integration` does: the whole gate
    # (its contract suite against the fake and the adapter, pyrefly, coverage) passes as rendered,
    # and `make test-live` runs only the live tests, which skip saying what to set.
    add_module(workspace, "probe_api", "integration")
    # A command-only module (#70), as `make module KIND=cli` makes it: registered, gated, and its
    # command runs from the app's command line.
    host(workspace, "make", "module", "NAME=probe_ops", "KIND=cli")
    assert json.loads(dc.stdout("e2e-app", "probe_ops", "run", "--dry-run"))["dry_run"] is True
    dc.exec("make", "docs-index")
    commit(workspace, "add probe_api and probe_ops")
    gate(dc)
    live = dc.exec("make", "test-live")
    assert "SKIPPED" in live
    assert "live: set E2E_APP_PROBE_API_API_KEY to run this test" in live
    assert "1 skipped" in live

    check_example_off(dc)


def check_example_off(dc: Devcontainer) -> None:
    """`make example-off` itself (D84, D190), whose last step is the gate: nothing may still import
    hello. Its table goes from this checkout's database, and from another that ran its migration
    (a deployed one, say) at that one's next `make db-migrate`, with no command before."""
    workspace = dc.workspace
    # copier runs in the app's devcontainer, which doesn't mount the template repo: a clone in the
    # app's git directory is where it can read it.
    answers_file = workspace / ".copier-answers.yml"
    template = TemplateRepo(Path(str(answers(workspace)["_src_path"])))
    clone = template.clone(workspace / ".git" / "template-core")
    answers_file.write_text(answers_file.read_text().replace(str(template.path), str(clone.path)))
    commit(workspace, "a template the devcontainer can read")

    project = f"label=com.docker.compose.project={project_name(workspace)}"
    service = "label=com.docker.compose.service=db"
    (db,) = docker("ps", "--quiet", "--filter", project, "--filter", service)

    def sql(database: str, query: str) -> list[str]:
        psql = ("psql", "--username=app", "--quiet", "--tuples-only", "--no-align")
        return docker("exec", db, *psql, f"--dbname={database}", f"--command={query}")

    stamps = "SELECT version_num FROM alembic_version WHERE version_num LIKE 'hello%'"
    table = "SELECT to_regclass('hello_echoes') IS NOT NULL"
    elsewhere = ("env", "DATABASE_URL=postgresql://app:app@db:5432/elsewhere", "make", "db-migrate")
    sql("app", "CREATE DATABASE elsewhere")
    dc.exec(*elsewhere)
    for database in ("app", "elsewhere"):
        sql(database, "INSERT INTO hello_echoes (text, received_at) VALUES ('kept?', now())")
        assert (sql(database, stamps), sql(database, table)) == (["hello0001"], ["t"])

    output = dc.exec("make", "example-off")

    assert_warning_free(output)
    assert re.search(r"dropped its table hello_echoes \(rows: [1-9]", output), output[-8000:]
    package = workspace / "python" / "src" / "e2e_app"
    assert not list((package / "migrations" / "versions").glob("hello_*"))
    assert not (package / "modules" / "hello").exists()
    assert (sql("app", stamps), sql("app", table)) == ([], ["f"])
    assert sql("elsewhere", stamps) == ["hello0001"]
    assert "dropped its table hello_echoes (rows: 1)" in dc.exec(*elsewhere)
    assert (sql("elsewhere", stamps), sql("elsewhere", table)) == ([], ["f"])


def get(dc: Devcontainer, url: str, limit_s: float | None = None) -> str:
    """GET ``url`` from inside the dev container, retrying while the server starts."""
    return dc.exec(
        "curl",
        "--silent",
        "--fail",
        "--retry",
        "60",
        "--retry-delay",
        "1",
        "--retry-all-errors",
        url,
        limit_s=limit_s,
    )


@pytest.mark.parametrize("workspace", ["web"], indirect=True)
def test_web(workspace: Path) -> None:
    """The web stack beside a python app: CI's gate, the Vite dev server (compose's `web` service)
    serving the app and proxying /api to the python app's dev server, a full-stack `make module`,
    then the example off."""
    dc = Devcontainer(workspace)
    # Scratch scripts in logs/, which the gate leaves alone whatever is in them, with the packages
    # of each stack, run from the host and in the devcontainer (core.md, "Running a command").
    (workspace / "logs" / "x.py").write_text("import e2e_web\nn:int  =  'one'\nprint('py', n)\n")
    (workspace / "logs" / "x.mjs").write_text("import {z} from 'zod'\nconsole.log('js',typeof z)\n")
    gate(dc)
    in_web = "cd web && node --input-type=module < ../logs/x.mjs"
    for args, said in {"python logs/x.py": "py one\n", in_web: "js object\n"}.items():
        assert host(workspace, "make", "run", f"ARGS={args}") == said
        assert dc.stdout("make", "run", f"ARGS={args}") == said
    for target in ("web-lint", "web-types", "web-test", "web-build", "web-audit"):
        dc.exec("make", target)  # workflows-web's jobs, one target each
    assert_no_diff(workspace)

    assert '<div id="root"></div>' in get(dc, "http://web:5173/")
    # Vite itself killed: supervise.sh starts one new one, which serves again (D226).
    check_supervised(
        workspace, "web", victim=("vite", "--configLoader"), tree=("vite", "--configLoader")
    )
    assert '<div id="root"></div>' in get(dc, "http://web:5173/")
    dc.exec("sh", "-c", "nohup make serve >/tmp/serve.log 2>&1 &")
    echo = json.loads(get(dc, "http://web:5173/api/hello/echo?text=Ada"))
    assert echo["text"] == "Ada"  # the python app's answer, through Vite's proxy
    assert re.search(r"web \(Vite.*\): http://127\.0\.0\.1:\d+", host(workspace, "make", "urls"))

    # A full-stack feature from the host: python's half and web's, through the gate together; the
    # web half's route reaches the python half's through the proxy once the server reloads.
    host(workspace, "make", "module", "NAME=probe_notes")
    assert (workspace / "web" / "src" / "modules" / "probe_notes" / "module.tsx").is_file()
    git(workspace, "add", "-A")
    git(workspace, "commit", "--quiet", "--no-verify", "-m", "add probe_notes")
    gate(dc)
    echo = json.loads(get(dc, "http://web:5173/api/probe_notes/echo?text=Ada"))
    assert echo["text"] == "Ada"

    # `make example-off`'s steps with the web stack, which are `make web-example-off`'s for web's
    # half, then the whole gate: probe_notes is the only module left.
    update(workspace, {"python_example": False, "web_example": False}, vcs_ref="v1.0.0")
    dc.exec("dk", "module", "remove", "hello")
    assert not (workspace / "web" / "src" / "modules" / "hello").exists()
    assert not (workspace / "python" / "src" / "e2e_web" / "modules" / "hello").exists()
    commit(workspace, "example off")
    gate(dc)
    # A stopped service (a clean exit ends it, and it has no restart policy) is not started by
    # `make up` while dev runs; `make down up` brings it back.
    host(workspace, "docker", "compose", "stop", "web")
    host(workspace, "make", "up")
    assert "web" not in host(
        workspace, "docker", "compose", "ps", "--services", "--status", "running"
    )
    host(workspace, "make", "down", "up")
    assert "web" in host(workspace, "docker", "compose", "ps", "--services", "--status", "running")
    check_stop(workspace, "dev", "web")


# Runs in the dev container: orphan a process, see that process 1 has it, let it exit, and see that
# it was reaped. The orphan waits for this script to close its pipe, so it is always seen first.
ORPHAN = """
import os, subprocess, time
from pathlib import Path

def stat():
    try:
        return (orphan / "stat").read_text()
    except (FileNotFoundError, ProcessLookupError):  # reaped, before the read or during it
        return None

print("process 1:", Path("/proc/1/comm").read_text().strip())
wait, release = os.pipe()
start = ["sh", "-c", "exec 3<&0; cat <&3 > /dev/null & echo $!"]
orphan = Path("/proc", subprocess.check_output(start, stdin=wait, text=True).strip())
print("parent:", stat().rpartition(")")[2].split()[1])
os.close(release)
deadline = time.monotonic() + 60
while stat() and time.monotonic() < deadline:
    time.sleep(0.2)
print("orphan:", stat() or "reaped")
"""
# Docker kills a container that ignores its stop signal for 10 seconds, and it then exits with this.
# No service sets a longer wait (tests/test_template.py), so this says it whatever the machine's
# speed; a limit on the time `docker compose stop` takes would fail on a slow one.
KILLED = "137"


def check_init(dc: Devcontainer) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/300: process 1 is an init."""
    output = dc.exec("python3", "-c", ORPHAN)
    assert "process 1: docker-init" in output, output
    assert "parent: 1\n" in output.replace("\r", ""), output  # orphaned, so process 1's to reap
    assert "orphan: reaped" in output, output


def check_stop(workspace: Path, *services: str) -> None:
    """Every service ends on its stop signal, none by Docker's kill, and Postgres shuts down."""
    project = f"label=com.docker.compose.project={project_name(workspace)}"
    name_and_exit = '{{index .Config.Labels "com.docker.compose.service"}} {{.State.ExitCode}}'
    ids = docker("ps", "--quiet", "--filter", project)  # the running ones
    host(workspace, "docker", "compose", "stop")
    found = docker("inspect", "--format", name_and_exit, *ids)
    codes = dict(zip(found[::2], found[1::2], strict=True))
    assert codes.keys() == set(services)
    assert KILLED not in codes.values(), codes
    if "db" in codes:
        assert codes["db"] == "0"
        last = service_logs(workspace, "db", tail=1)
        assert "database system is shut down" in last, last


# Lists a service's processes as `<pid> <command line>`, from /proc: its images have no `ps`.
PROCESSES = (
    "for p in /proc/[0-9]*; do printf '%s ' \"${p#/proc/}\"; tr '\\0' ' ' < $p/cmdline; echo; done"
    " 2>/dev/null"
)


def processes(workspace: Path, service: str, *needles: str) -> dict[int, str]:
    """The service's processes whose command line has every needle, except supervise.sh's own."""
    output = host(workspace, "docker", "compose", "exec", "-T", service, "sh", "-c", PROCESSES)
    found = {}
    for line in output.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit() and "supervise.sh" not in command and all(n in command for n in needles):
            found[int(pid)] = command
    return found


def check_supervised(
    workspace: Path, service: str, victim: tuple[str, ...], tree: tuple[str, ...]
) -> None:
    """D226: kill the real process ``victim`` of a running service; supervise.sh starts it again,
    and ``tree``'s processes (the same, or the worker beside its watcher) are the old count and all
    new: none of the first is left running beside the second."""
    before = processes(workspace, service, *tree)
    assert before, f"no {tree} process in {service}"
    killed = processes(workspace, service, *victim)
    assert killed, f"no {victim} process in {service}"
    pids = " ".join(map(str, killed))
    host(workspace, "docker", "compose", "exec", "-T", service, "sh", "-c", f"kill -9 {pids}")
    after: dict[int, str] = {}
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        time.sleep(1)
        after = processes(workspace, service, *tree)
        if after and not before.keys() & after.keys() and not killed.keys() & after.keys():
            break
    else:
        pytest.fail(f"{service} did not start again: {before} then {after}")
    time.sleep(3)  # long enough for a second copy to show
    assert len(processes(workspace, service, *tree)) == len(before), processes(workspace, service)


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_a_changed_config_rebuilds_the_dev_container(workspace: Path) -> None:
    """The staleness guard (S1b): after an update changes compose.yaml, the next host `make`
    recreates the dev container from the new config, with no `make up` in between."""
    dc = Devcontainer(workspace)
    check_init(dc)
    # `make setup` compiled the dependencies, in the venv's volume.
    assert ".pyc" in dc.exec("find", "/opt/venv/lib", "-name", "*.pyc", "-print", "-quit")
    before = dc.label("config_hash")
    compose = workspace / "compose.yaml"
    compose.write_text(compose.read_text() + "# a template update\n")
    commit(workspace, "a template update")

    output = host(workspace, "make", "help")

    assert "recreating the dev container (its config changed)" in output
    after = dc.label("config_hash")
    assert after != before
    assert after in (workspace / ".env").read_text()
    check_stop(workspace, "dev", "worker", "db")


IDLE_WINDOW_S = 80  # one minute of idleness, the watcher's look every 30 s, and the stop itself
STOPPING = "/dev/shm/template-core-stopping"  # ruff: ignore[hardcoded-temp-file] there; the file the watcher writes before it stops
WATCHER_COST = """
import json, os
for name in os.listdir("/proc"):
    if not name.isdigit():
        continue
    try:
        argv = open(f"/proc/{name}/cmdline", "rb").read().decode(errors="replace").split("\\0")
        # `sh <path>/stop-when-idle.sh <env file>`: not docker-init, whose command line has it too
        if len(argv) < 2 or argv[0].rsplit("/", 1)[-1] != "sh" or not argv[1].endswith("-idle.sh"):
            continue
        stat = open(f"/proc/{name}/stat").read().rpartition(")")[2].split()
        status = open(f"/proc/{name}/status").read().splitlines()
    except OSError:
        continue
    hwm = next(int(line.split()[1]) for line in status if line.startswith("VmHWM:"))
    ticks = sum(int(stat[i]) for i in (11, 12, 13, 14))  # utime, stime, and the children's
    print(json.dumps({"pid": int(name), "hwm_kb": hwm, "ticks": ticks,
                      "uptime": float(open("/proc/uptime").read().split()[0]),
                      "hz": os.sysconf("SC_CLK_TCK")}))
    break
"""


def watcher_cost(dc: Devcontainer) -> dict[str, float]:
    """The watcher's high-water memory and cpu ticks, read in its container, with the time."""
    found: dict[str, float] = json.loads(dc.stdout("python3", "-c", WATCHER_COST))
    return found


def running(workspace: Path) -> list[str]:
    """The project's running containers."""
    return docker(
        "ps", "--quiet", "--filter", f"label=com.docker.compose.project={project_name(workspace)}"
    )


def until(done: Callable[[], object], what: str, limit_s: float) -> None:
    deadline = time.monotonic() + limit_s
    while not done():
        assert time.monotonic() < deadline, f"not in {limit_s}s: {what}"
        time.sleep(1)


def keeps_up(workspace: Path, what: str) -> None:
    """Still running at the end of a window in which only ``what`` was in use."""
    assert running(workspace), f"the stack stopped while {what} was running"


def project_service(workspace: Path, service: str) -> str:
    (found,) = docker(
        "ps", "--quiet", "--filter", f"label=com.docker.compose.project={project_name(workspace)}",
        "--filter", f"label=com.docker.compose.service={service}",
    )  # fmt: skip
    return found


def sql(workspace: Path, query: str) -> list[str]:
    psql = ("psql", "--username=app", "--dbname=app", "--quiet", "--tuples-only", "--no-align")
    return docker("exec", project_service(workspace, "db"), *psql, f"--command={query}")


def background(workspace: Path, *argv: str) -> subprocess.Popen[bytes]:
    """``argv`` as on the host, in a group of its own, its output dropped."""
    return subprocess.Popen(
        argv,
        cwd=workspace,
        env=host_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def reap(process: subprocess.Popen[bytes]) -> None:
    """End a ``background`` process: ask, wait a minute, then kill its whole group and reap it."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(60)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def stop_after_a_minute(dc: Devcontainer) -> str:
    """Set the least idle time; the id of the dev container, which stays the same."""
    workspace = dc.workspace
    where = f"label=devcontainer.local_folder={workspace}"
    (dev,) = docker("ps", "--quiet", "--filter", where)
    # One minute, set in the clone's git config: the next `make` takes it up in the container that
    # runs, which is not recreated.
    git(workspace, "config", "template-core.idleStopMinutes", "1")
    host(workspace, "python3", "tools/dev.py", "env")
    assert "IDLE_STOP_MINUTES=1\n" in (workspace / ".env").read_text()
    assert dc.exec("grep", "-x", "IDLE_STOP_MINUTES=1", str(workspace / ".env")).strip()
    assert docker("ps", "--quiet", "--filter", where) == [dev]
    return dev


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_a_command_keeps_an_idle_stack_up(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each of these alone keeps the stack up past the minute; the watcher costs next to nothing."""
    dc = Devcontainer(workspace)
    dev = stop_after_a_minute(dc)
    before = watcher_cost(dc)
    with (
        STEPS.step(f"{workspace.name}, host: a bridged command that sleeps past the minute"),
        background(workspace, "make", "run", f"ARGS=sleep {IDLE_WINDOW_S}") as sleeper,
    ):
        time.sleep(IDLE_WINDOW_S - 2)
        keeps_up(workspace, "a bridged command")
        assert sleeper.wait(60) == 0
    after = watcher_cost(dc)
    assert before["pid"] == after["pid"] != 1
    seconds = after["uptime"] - before["uptime"]
    share = (after["ticks"] - before["ticks"]) / after["hz"] / seconds
    with capsys.disabled():
        sys.stdout.write(
            f"\nthe watcher: VmHWM {after['hwm_kb']:.0f} kB, cpu {share:.5%} of a core"
            f" over {seconds:.0f} s\n"
        )
    assert after["hwm_kb"] < 10 * 1024
    assert share < 0.001

    with STEPS.step(f"{workspace.name}, host: an editor's server, a detached docker exec"):
        docker("exec", "--detach", dev, "sleep", str(IDLE_WINDOW_S))
        time.sleep(IDLE_WINDOW_S - 2)
        keeps_up(workspace, "a detached docker exec")


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_a_dev_server_keeps_an_idle_stack_up(workspace: Path) -> None:
    """As a command does. What arrives as the stack stops is refused and does not run."""
    dc = Devcontainer(workspace)
    stop_after_a_minute(dc)
    with (
        STEPS.step(f"{workspace.name}, host: make serve"),
        background(workspace, "make", "serve") as serve,
    ):
        try:
            assert json.loads(get(dc, "http://127.0.0.1:8000/healthz", limit_s=180))
            time.sleep(IDLE_WINDOW_S - 2)
            keeps_up(workspace, "make serve")
        finally:
            reap(serve)
    host(workspace, "make", "run", "ARGS=true")  # used just now, or up again if reaping took long
    check_refused_while_stopping(dc)


def check_unused_stops(workspace: Path, dev: str, image: str) -> None:
    """Unused, every service ends; the containers and the data stay; another project's does not."""
    project = project_name(workspace)
    other = docker(
        "run", "--detach", "--label", "com.docker.compose.project=e2e-idle-other", image,
        "sleep", "3600",
    )[0]  # fmt: skip
    try:
        with STEPS.step(f"{workspace.name}: unused, the stack stops itself"):
            until(lambda: not running(workspace), "every service stops", 180)
        every = docker(
            "ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={project}"
        )
        assert dev in every
        assert docker("inspect", "--format", "{{.State.ExitCode}}", dev) == ["0"]
        assert docker("volume", "ls", "--quiet", "--filter", f"name={project}_pgdata")
        assert docker("ps", "--quiet", "--filter", f"id={other}") == [other[:12]]
    finally:
        docker("rm", "--force", other)


def check_refused_while_stopping(dc: Devcontainer) -> None:
    """A command that arrives as it stops: the marker is there, and nothing of it runs."""
    workspace = dc.workspace
    ran = "/tmp/idle-ran"  # ruff: ignore[hardcoded-temp-file] in the container
    found = f"test -e {ran} && echo yes || echo no"
    refusal = "the devcontainer is just stopping"
    dc.exec("touch", STOPPING)
    try:
        assert refusal in host(workspace, "make", "run", f"ARGS=touch {ran}", ok=False)
        assert "no" in dc.exec("sh", "-c", found)
        head = git(workspace, "rev-parse", "HEAD")
        scratch = workspace / "python" / "src" / "e2e_app" / "idle_scratch.py"
        scratch.write_text(CLEAN)
        host(workspace, "git", "add", str(scratch))
        assert refusal in host(workspace, "git", *IDENTITY, "commit", "-m", "idle", ok=False)
        assert git(workspace, "rev-parse", "HEAD") == head
    finally:
        dc.exec("rm", "-f", STOPPING)
    host(workspace, "make", "run", f"ARGS=touch {ran}")
    assert "yes" in dc.exec("sh", "-c", found)
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "idle")
    assert git(workspace, "rev-parse", "HEAD") != head


def check_deleted_folder_stops(workspace: Path) -> None:
    """The checkout's folder deleted while it runs: unused, every service still stops. Cleaned by
    the compose label, as `make clean` has no folder to run in; the folder comes back for the
    fixture's own `make clean`."""
    label = f"label=com.docker.compose.project={project_name(workspace)}"
    backup = workspace.parent / "e2e-idle-backup"
    shutil.copytree(workspace, backup, symlinks=True)
    try:
        shutil.rmtree(workspace, ignore_errors=True)
        # Only (empty) directories may stay: this Mac refuses to rmdir `.git` (EACCES), which the
        # running dev container has bind-mounted a second time (DEV_GIT_COMMON). No file may.
        left = [p for p in workspace.rglob("*") if p.is_file() or p.is_symlink()]
        assert not left, left
        with STEPS.step(f"{workspace.name}: the folder is gone, and the stack stops itself"):
            until(lambda: not running(workspace), "every service stops", 180)
        docker("rm", "--force", *docker("ps", "--all", "--quiet", "--filter", label))
        if networks := docker("network", "ls", "--quiet", "--filter", label):
            docker("network", "rm", *networks)
        if volumes := docker("volume", "ls", "--quiet", "--filter", label):
            docker("volume", "rm", *volumes)
        assert not docker("ps", "--all", "--quiet", "--filter", label)
    finally:
        shutil.copytree(backup, workspace, symlinks=True, dirs_exist_ok=True)
        shutil.rmtree(backup)


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_an_idle_stack_stops_itself(workspace: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/574: a stack that nobody uses for the
    set minutes ends, data in place, also once its folder is gone."""
    dev = stop_after_a_minute(Devcontainer(workspace))
    image = docker("inspect", "--format", "{{.Config.Image}}", dev)[0]
    sql(workspace, "CREATE TABLE idle_probe (x int)")
    sql(workspace, "INSERT INTO idle_probe VALUES (42)")

    check_unused_stops(workspace, dev, image)
    host(workspace, "make", "run", "ARGS=true")  # the next `make` starts it
    assert sql(workspace, "SELECT x FROM idle_probe") == ["42"]
    check_deleted_folder_stops(workspace)


def check_pushes(workspace: Path, scratch: Path) -> None:
    """Pyrefly stops a commit; a push runs no hook and starts no container, whatever it pushes
    (https://github.com/Richard-Lynch/template-core/issues/590)."""
    remote = workspace.parent / "e2e-app.git"
    git(workspace, "init", "--quiet", "--bare", str(remote))
    scratch.write_text(CLEAN + 'Z: int = "three"\n')
    refused = host(workspace, "git", *IDENTITY, "commit", "-am", "type error", ok=False)
    assert re.findall(r"- hook id: (.+)", refused) == ["pyrefly"]
    assert "is not assignable to `int`" in refused
    # A commit made without the hooks, to have a type error to push.
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "--no-verify", "-am", "type error")
    host(workspace, "make", "down")
    running = [
        "docker",
        "ps",
        "--quiet",
        "--filter",
        f"label=devcontainer.local_folder={workspace}",
    ]
    assert not subprocess.run(running, capture_output=True, text=True, check=True).stdout.split()
    started = time.monotonic()
    pushed = host(workspace, "git", "push", "--quiet", str(remote), "HEAD:refs/heads/main")
    assert time.monotonic() - started < 10  # starting the stack alone takes longer
    assert "refused" not in pushed
    assert not subprocess.run(running, capture_output=True, text=True, check=True).stdout.split()
    assert "main" in git(remote, "branch").split()
    scratch.write_text(CLEAN + "Z = 3\n")  # not as it was: a worktree commits CLEAN later
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-am", "typed")  # starts the stack


def check_shared_worktree(main_dc: Devcontainer, worktree_dc: Devcontainer) -> str:
    main_env = f"/uv/envs/{project_name(main_dc.workspace)}/venv"
    worktree_env = f"/uv/envs/{project_name(worktree_dc.workspace)}/venv"
    own, total = environment_size(worktree_dc, worktree_env)
    assert total > 0
    assert own / total < 0.15, (own, total)
    main_hash = environment_hash(main_dc, main_env)
    worktree_dc.exec("sh", "-c", "cd python && uv sync --all-groups --reinstall --compile-bytecode")
    assert environment_hash(main_dc, main_env) == main_hash
    python = f"{worktree_env}/bin/python"
    version = worktree_dc.stdout(python, "-c", "import pytest; print(pytest.__version__)").strip()
    other = "8.3.5" if version != "8.3.5" else "8.4.2"
    worktree_dc.exec("uv", "pip", "install", "--python", python, f"pytest=={other}")
    assert environment_hash(main_dc, main_env) == main_hash
    assert (
        worktree_dc.stdout(python, "-c", "import pytest; print(pytest.__version__)").strip()
        == other
    )
    worktree_dc.exec("python3", "-m", "compileall", "-q", "-f", worktree_env)
    assert environment_hash(main_dc, main_env) == main_hash
    worktree_dc.exec("make", "setup")
    assert environment_hash(main_dc, main_env) == main_hash
    # Opening a shared package file for an in-place edit must be refused for the normal user.
    probe = """import pathlib, sys
files = (p for p in pathlib.Path(sys.argv[1]).rglob('*.py')
         if '__pycache__' not in p.parts and not any(x.endswith('.dist-info') for x in p.parts)
         and p.stat().st_nlink > 1)
p = next(files)
try:
    with p.open('r+b'):
        pass
except PermissionError:
    print('refused')
else:
    raise SystemExit('shared package file was writable')
"""
    assert "refused" in worktree_dc.stdout("python3", "-c", probe, worktree_env)

    return main_hash


@pytest.mark.parametrize("workspace", ["app"], indirect=True)
def test_host_commits_and_worktrees_run_their_own_checkouts_hooks(workspace: Path) -> None:
    # A commit on the host runs the hooks in the devcontainer against what is being committed: the
    # index git stages into for `commit -a` (index.lock) and `commit <paths>` (a temporary one).
    scratch = workspace / "python" / "src" / "e2e_app" / "scratch.py"
    scratch.write_text(CLEAN)
    host(workspace, "git", "add", str(scratch))
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "scratch")
    scratch.write_text(UNUSED_IMPORT)
    assert_hooks_rejected(host(workspace, "git", *IDENTITY, "commit", "-am", "bad", ok=False))
    scratch.write_text(CLEAN + "Y = 2\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-am", "commit -a")
    scratch.write_text(CLEAN + "Y = 3\n")
    host(workspace, "git", *IDENTITY, "commit", "--quiet", "-m", "commit <paths>", str(scratch))
    assert_no_diff(workspace)

    check_pushes(workspace, scratch)

    # Each worktree gets its own devcontainer, with working git and its own hooks.
    worktree = workspace.parent / "e2e-app-worktree"
    git(workspace, "worktree", "add", "--quiet", "-b", "feature", str(worktree))
    try:
        argv = ["python3", "tools/dev.py", "run", "git", "branch", "--show-current"]
        branch = host(worktree, *argv)
        assert branch.strip().splitlines()[-1] == "feature"  # after `devcontainer up` progress
        ids = {
            folder: subprocess.run(
                [
                    "docker",
                    "ps",
                    "--quiet",
                    "--filter",
                    f"label=devcontainer.local_folder={folder}",
                ],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()
            for folder in (workspace, worktree)
        }
        assert ids[worktree]
        assert not set(ids[worktree]) & set(ids[workspace])

        # Claude Code points the *shared* core.hooksPath at the main checkout's hooks when it makes
        # a worktree: they must still check the worktree's own staged changes, in its container.
        git(workspace, "config", "core.hooksPath", str(workspace / ".githooks"))
        scratch = worktree / "python" / "src" / "e2e_app" / "scratch.py"
        scratch.write_text(UNUSED_IMPORT)
        host(worktree, "git", "add", str(scratch))
        assert_hooks_rejected(host(worktree, "git", *IDENTITY, "commit", "-m", "bad", ok=False))
        scratch.write_text(CLEAN)
        host(worktree, "git", "add", str(scratch))
        host(worktree, "git", *IDENTITY, "commit", "--quiet", "-m", "clean")
        assert_no_diff(workspace)  # the main checkout's files were never touched

        # #59: the main checkout's devcontainer mounts only it and the common git dir, so this
        # worktree looks missing there; git's gc must not prune its record. Aged past gc's default
        # 3-month expiry, as a long-lived worktree's is (not to 0: `never` is that timestamp).
        year_ago = time.time() - 365 * 24 * 3600
        for record in (workspace / ".git" / "worktrees" / worktree.name).iterdir():
            os.utime(record, (year_ago, year_ago))
        host(workspace, "python3", "tools/dev.py", "run", "git", "gc", "--quiet")
        assert str(worktree) in git(workspace, "worktree", "list")
        main_dc = Devcontainer(workspace)
        main_env = f"/uv/envs/{project_name(workspace)}/venv"
        main_hash = check_shared_worktree(main_dc, Devcontainer(worktree))
    finally:
        host(worktree, "make", "clean")
        assert_cleaned(worktree)
    assert environment_directory(workspace)
    assert environment_hash(main_dc, main_env) == main_hash
    main_dc.exec(
        "sh",
        "-c",
        'cd python && "$UV_PROJECT_ENVIRONMENT/bin/python" -m pytest -q --no-cov '
        "tests/modules/hello/test_db.py",
    )


def check_fragments(dc: Devcontainer, workspace: Path) -> None:
    """L16 (D144): on a branch off a pushed main, `make check-core` fails a shipped change without
    a changelog fragment, and a version bump outside release/*; `make fragment` passes it. The
    checkout is put back as it was."""
    assert "gh version" in dc.exec("gh", "--version")  # dk finds CI's PR through it (D145)
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")  # as if pushed
    git(workspace, "switch", "--quiet", "-c", "feat/faster-merge")
    data = workspace / "python" / "src" / "e2e_library" / "data.py"
    pyproject = workspace / "python" / "pyproject.toml"
    shipped, project = data.read_text(), pyproject.read_text()
    try:
        data.write_text(shipped + "\n# faster\n")
        with pytest.raises(pytest.fail.Exception, match="without a fragment"):
            dc.exec("make", "check-core")
        output = dc.exec("make", "fragment", "TYPE=changed", "TEXT=Merge frames faster.")
        assert "faster-merge.changed.md" in output
        fragment = workspace / "python" / "changelog.d" / "faster-merge.changed.md"
        assert "Merge frames faster." in fragment.read_text()
        assert "changelog fragments: ok" in dc.exec("make", "python-fragments")
        pyproject.write_text(project.replace('version = "0.1.0"', 'version = "0.2.0"', 1))
        with pytest.raises(pytest.fail.Exception, match=r"\[project\]\.version changed"):
            dc.exec("make", "python-fragments")
    finally:
        data.write_text(shipped)
        pyproject.write_text(project)
        git(workspace, "clean", "--quiet", "--force", "python/changelog.d")
        git(workspace, "switch", "--quiet", "main")
        git(workspace, "branch", "--quiet", "-D", "feat/faster-merge")
        git(workspace, "update-ref", "-d", "refs/remotes/origin/main")


def assert_mostly_linked(dc: Devcontainer, path: str) -> None:
    own, total = environment_size(dc, path)
    assert total > 0
    assert (total - own) / total > 0.85, (own, total)


def release_with_isolated_volume(repo: TemplateRepo, volume: str) -> None:
    shutil.rmtree(repo.path / "template")
    copy_template(repo.path)
    replaced = []
    for path in (repo.path / "template").rglob("*"):
        if path.is_file() and b"uv-shared" in path.read_bytes():
            path.write_bytes(path.read_bytes().replace(b"uv-shared", volume.encode()))
            replaced.append(path)
    assert replaced
    assert not any(
        b"uv-shared" in path.read_bytes()
        for path in (repo.path / "template").rglob("*")
        if path.is_file()
    )
    for path in (
        repo.path / "template" / "compose.yaml.jinja",
        repo.path / "template" / "tools" / "dev.py",
    ):
        assert volume.encode() in path.read_bytes()
    commit(repo.path, "isolated shared environment")
    git(repo.path, "tag", "v1.1.0")


LAST_RELEASE = "v2.13.0"


@pytest.mark.parametrize("workspace", ["library"])
def test_an_existing_checkout_moves_to_the_shared_environment(
    workspace: str, tmp_path: Path
) -> None:
    """A release checkout moves on its next ordinary host make and survives cache removal."""
    name = "e2e-move-shared"
    out = tmp_path / name
    volume = f"{project_name(out)}-uv-test"
    assert volume not in docker("volume", "ls", "--quiet")
    repo = TemplateRepo.at(tmp_path / "template-core", LAST_RELEASE)
    render(out, ANSWERS[workspace], template=repo.path, vcs_ref="v1.0.0", project_name=name)
    dc = Devcontainer(out)
    try:
        host(out, "make", "bootstrap", "ARGS=--local", env=IDENTITY_ENV)
        project_label = f"label=com.docker.compose.project={project_name(out)}"
        venv_label = "label=com.docker.compose.volume=venv"
        assert docker("volume", "ls", "-q", "--filter", project_label, "--filter", venv_label)
        assert git(out, "status", "--porcelain") == ""

        release_with_isolated_volume(repo, volume)
        update(out, vcs_ref="v1.1.0")
        assert_no_conflicts(out)
        commit(out, "update template")
        host(out, "make", "setup")
        assert not docker("volume", "ls", "-q", "--filter", project_label, "--filter", venv_label)
        assert environment_directory(out, volume)
        env_path = f"/uv/envs/{project_name(out)}/venv"
        linked = """import pathlib, sys
assert any(p.is_file() and p.stat().st_nlink > 1
           for p in pathlib.Path(sys.argv[1]).rglob('*.py'))
"""
        dc.exec("python3", "-c", linked, env_path)
        # Inspect the actual mount before a destructive cache operation.
        (cid,) = docker("ps", "-q", "--filter", f"label=devcontainer.local_folder={out}")
        mounts = json.loads(subprocess.check_output(["docker", "inspect", cid], text=True))[0][
            "Mounts"
        ]
        assert [m["Name"] for m in mounts if m["Destination"] == "/uv"] == [volume]
        assert dc.stdout("sh", "-c", 'printf "%s" "$UV_CACHE_DIR"') == "/uv/cache"
        before = environment_hash(dc, env_path)
        dc.exec("uv", "cache", "prune")
        assert environment_hash(dc, env_path) == before
        dc.exec("uv", "cache", "clean")
        assert environment_hash(dc, env_path) == before
        dc.exec("make", "check")
        dc.exec("make", "setup")
    finally:
        try:
            host(out, "make", "clean")
            assert_cleaned(out, volume)
        finally:
            if volume in docker("volume", "ls", "--quiet"):
                docker("volume", "rm", volume)


@pytest.mark.parametrize("workspace", ["library"], indirect=True)
def test_library(workspace: Path) -> None:
    dc = Devcontainer(workspace)
    # https://github.com/Richard-Lynch/template-core/issues/193: `dev` alone makes no network (each
    # takes one of the daemon's ~31 address pools); one a checkout made before is removed when
    # tools/dev.py takes the project down (`make clean` here; assert_cleaned checks it).
    assert networks(workspace) == []
    docker("network", "create", f"{project_name(workspace)}_default")
    gate(dc)
    dc.exec("make", "test-on", "PYTHON=3.13")
    dc.exec("make", "build")
    dist = workspace / "python" / "dist"
    built = sorted(p.suffix for p in dist.iterdir() if p.name != ".gitignore")
    assert built == [".gz", ".whl"]
    assert "First release of e2e-library" in dc.exec("dk", "python", "release", "notes")
    check_fragments(dc, workspace)

    # Versioned docs, as CI's docs job builds them (it pushes gh-pages; here it stays local).
    identity = [
        f"GIT_{who}_{what}={value}"
        for who in ("AUTHOR", "COMMITTER")
        for what, value in (("NAME", "t"), ("EMAIL", "t@example.com"))
    ]
    dc.exec("env", *identity, "make", "docs-deploy", "VERSION=0.1.0", "ALIAS=latest")
    pages = git(workspace, "ls-tree", "--name-only", "gh-pages")
    assert {"0.1.0", "latest", "versions.json"} <= set(pages.split())

    # The API-break check: nothing to compare before a release, a breaking change after one.
    assert "no release tag yet" in dc.exec("make", "api-check")
    git(workspace, "tag", "v0.1.0")
    data = workspace / "python" / "src" / "e2e_library" / "data.py"
    data.write_text(
        data.read_text().replace(
            "**frames: pl.DataFrame", "*, strict: bool, **frames: pl.DataFrame"
        )
    )
    with pytest.raises(pytest.fail.Exception, match="api-check"):
        dc.exec("make", "api-check")
    # #119: a breaking fragment that names the object declares the break (dk v0.9.0)
    fragment = workspace / "python" / "changelog.d" / "strict.breaking.md"
    fragment.write_text("`e2e_library.data.query` takes a required `strict`.\n")
    assert "e2e_library.data.query: declared in" in dc.exec("make", "api-check")


POSTGRES_UP = (
    "import socket; socket.create_connection(('db', 5432), timeout=5).close(); print('db: open')"
)


@pytest.mark.parametrize("workspace", ["db"], indirect=True)
def test_db_alone(workspace: Path, tmp_path: Path) -> None:
    """The db stack without python: its Postgres comes up healthy with the devcontainer, which
    reaches it by DATABASE_URL; the core's gate passes; `make clean` takes its volume too."""
    dc = Devcontainer(workspace)
    gate(dc)
    check_forwarding(dc, tmp_path)  # the core's: here because this project is the smallest
    url = dc.exec("printenv", "DATABASE_URL").strip().splitlines()[-1]
    assert url == "postgresql://app:app@db:5432/app"
    assert "db: open" in dc.exec("python3", "-c", POSTGRES_UP)


ANSIBLE_CORE = "2.21"  # ANSIBLE_CORE_VERSIONS in template/ansible/stack.mk
OLDER_ANSIBLE_CORE = "2.20"
UNSEALED = """
- name: Unseal the root filesystem with nothing to seal it again
  ansible.builtin.command: steamos-readonly disable
  changed_when: true
"""


HOSTS_PYTHONS = ("3.11", "3.12", "3.13")  # ANSIBLE_PYTHONS there
# Python 3.12 took it (PEP 701), 3.11 does not parse it; and a stdlib name 3.13 added.
TOO_NEW = {
    "syntax": 'GREETING = f"{"hello"}"\n',
    "import": "from copy import replace\n\nCOPY = replace\n",
}
UNQUOTED = "#!/bin/sh\nls $1\n"


def check_shellcheck(dc: Devcontainer, workspace: Path) -> None:
    """D194, https://github.com/Richard-Lynch/template-core/issues/397: ansible-test's shellcheck
    test really runs (a bad script in a role fails sanity, the corrected one passes), and where its
    program is missing the gate fails instead of skipping the test."""
    script = workspace / "ansible" / "roles" / "hello" / "files" / "hello.sh"
    script.parent.mkdir()
    script.write_text(UNQUOTED)
    with pytest.raises(pytest.fail.Exception, match=r"hello\.sh:2:\d+: SC2086"):
        dc.exec("make", "ansible-sanity")
    script.write_text(UNQUOTED.replace("$1", '"$1"'))
    passed = dc.exec("make", "ansible-sanity")
    assert 'Running sanity test "shellcheck"' in passed
    assert "Required program" not in passed
    dc.exec("sudo", "mv", "/usr/local/bin/shellcheck", "/usr/local/bin/shellcheck.away")
    with pytest.raises(pytest.fail.Exception, match="shellcheck not installed here"):
        dc.exec("make", "ansible-sanity")
    dc.exec("sudo", "mv", "/usr/local/bin/shellcheck.away", "/usr/local/bin/shellcheck")
    script.unlink()
    script.parent.rmdir()


# Compiles and imports on 3.11; what it calls came with 3.13.
LATE = """import copy


def new() -> object:
    return copy.replace
"""


def check_older_pythons(dc: Devcontainer, workspace: Path) -> None:
    """D197: code that only the devcontainer's Python takes fails the gate, in a module_utils file
    (shipped to the managed host), by its syntax and by what it imports."""
    shared = workspace / "ansible" / "plugins" / "module_utils" / "shared.py"
    shared.parent.mkdir()
    for test, body in TOO_NEW.items():
        shared.write_text(body)
        with pytest.raises(pytest.fail.Exception, match=r"module_utils/shared\.py") as refused:
            dc.exec("make", "ansible-sanity")
        what = "compile" if test == "syntax" else "import"
        assert f'test "{what}" on Python 3.11' in str(refused.value)
    # a unit test of it runs there too: this passes on the devcontainer's Python alone
    shared.write_text(LATE)
    test = workspace / "ansible" / "tests" / "unit" / "plugins" / "module_utils" / "test_shared.py"
    test.parent.mkdir(parents=True)
    galaxy = (workspace / "ansible" / "galaxy.yml").read_text()
    names = [
        re.findall(rf"^{key}: (\w+)$", galaxy, re.MULTILINE)[0] for key in ("namespace", "name")
    ]
    package = ".".join(["ansible_collections", *names, "plugins.module_utils.shared"])
    test.write_text(f"import {package} as shared\n\n\ndef test_new():\n    assert shared.new()\n")
    with pytest.raises(pytest.fail.Exception, match="has no attribute 'replace'") as refused:
        dc.exec("make", "ansible-test")
    assert "Python 3.11" in str(refused.value)
    for path in (test, shared):
        path.unlink()
        path.parent.rmdir()


def check_disclosure(dc: Devcontainer, workspace: Path) -> None:
    """D189: the disclosure gate fails a commit with a real secret reference, reads what a branch
    adds to origin/main with the exemptions main has (never the branch's own), and on main reads
    the commit just merged."""
    (workspace / "notes.txt").write_text(f"the key is at {MADE_UP}/router/password\n")
    git(workspace, "add", "notes.txt")
    git(workspace, *IDENTITY, "commit", "-qm", "a real reference")
    with pytest.raises(pytest.fail.Exception, match=r"(?s)op-ref.*notes\.txt"):
        dc.exec("make", "ansible-disclose")
    # What CI reads: the commits a branch adds to origin/main, with the exemptions main has. A
    # branch cannot exempt itself: its own .disclose-allow is not the one that is read.
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD~1")  # main, before the reference
    (workspace / ".disclose-allow").write_text("op-ref notes*.txt a made-up reference\n")
    git(workspace, "add", ".disclose-allow")
    git(workspace, "commit", "-qm", "exempt it")
    with pytest.raises(pytest.fail.Exception, match=r"(?s)op-ref.*notes\.txt") as refused:
        dc.exec("make", "ansible-disclose")
    assert "every commit is read" not in str(refused.value)
    # once main has the exemption, a branch that adds such a file passes, and the report says why
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    (workspace / "notes2.txt").write_text(f"and at {MADE_UP}/switch/password\n")
    git(workspace, "add", "notes2.txt")
    git(workspace, "commit", "-qm", "another, exempted on main")
    exempted = dc.exec("make", "ansible-disclose")
    assert "--since" in exempted
    assert "a made-up reference" in exempted
    assert '"matched": 1' in exempted
    # on main itself (CI's run of a merge), the commit just merged is read: never nothing, never all
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    merged = dc.exec("make", "ansible-disclose")
    assert "every commit is read" not in merged
    assert "--since" in merged


SCENARIO = "extensions/molecule/default"


def check_broken_roles(dc: Devcontainer, tasks: Path, gate: str) -> None:
    """The static gates fail a role that breaks a rule. The example's scenario passed in ``gate``,
    and fails a role that changes something every time, one that ignores its target's input, and a
    verify that is turned off
    (https://github.com/code-is-magic/template-core/issues/511)."""
    assert f"{SCENARIO}: converged, changed nothing the second time, verified" in gate
    sound = tasks.read_text()
    tasks.write_text(sound + UNSEALED)
    with pytest.raises(pytest.fail.Exception, match="rootfs-seal failed"):
        dc.exec("make", "ansible-gates")
    always = sound + "\n- name: Change\n  ansible.builtin.command: 'true'\n  changed_when: true\n"
    deaf = sound.replace("hello, {{ hello_name }}", "hello, one")
    for broken, step in ((always, "idempotence"), (deaf, "verify")):
        assert broken != sound
        tasks.write_text(broken)
        with pytest.raises(pytest.fail.Exception, match=f"`molecule {step}` failed"):
            dc.exec("make", "ansible-molecule")
    tasks.write_text(sound)
    # Molecule itself skips a verify that is turned off, and exits 0
    config = dc.workspace / "ansible" / SCENARIO / "molecule.yml"
    kept = config.read_text()
    config.write_text(kept + "  enabled: false\n")
    with pytest.raises(pytest.fail.Exception, match="`molecule verify` ran no task on any target"):
        dc.exec("make", "ansible-molecule")
    config.write_text(kept)


def check_operator(dc: Devcontainer, workspace: Path, tarball: str) -> None:
    """Someone with the release's files and nothing else: no checkout, no Galaxy. They check the
    sum, install the tarball in an empty directory, and run its role and its filter from there: on
    the ansible-core the collection is tested on, and on the one an Ansible project is locked to
    (https://github.com/Richard-Lynch/template-core/issues/508).

    `--force`: the stack's environment has the checkout's own collection in it, for the editor, and
    without it ansible-galaxy calls that one installed and leaves the tarball where it is.
    """
    project = ".".join(map(str, PROJECT_ANSIBLE_CORE))
    play = (
        '[{"hosts": "localhost", "connection": "local", "gather_facts": false,'
        ' "roles": ["richard_lynch.e2e_ansible.hello"], "tasks": [{"ansible.builtin.debug":'
        ' {"msg": "{{ \'operator\' | richard_lynch.e2e_ansible.greeting }}"}}]}]'
    )
    (workspace / "ansible" / "dist" / "play.yml").write_text(play)
    script = f"""set -eu
        bin=/opt/ansible-venv/bin
        there=$(mktemp -d)
        cp ansible/dist/{tarball} ansible/dist/SHA256SUMS ansible/dist/play.yml "$there"
        cd "$there"
        sha256sum --check --strict SHA256SUMS
        "$bin/ansible-galaxy" collection install ./{tarball} -p ./collections \\
            --offline --no-deps --force
        export ANSIBLE_COLLECTIONS_PATH="$there/collections"
        "$bin/ansible-playbook" play.yml
        uvx --from ansible-core=={project} ansible-playbook --version
        uvx --from ansible-core=={project} ansible-playbook play.yml
    """
    output = dc.exec("sh", "-c", script)
    assert f"{tarball}: OK" in output
    assert "richard_lynch.e2e_ansible:0.1.0 was installed successfully" in output
    assert f"ansible-playbook [core {project}]" in output
    assert output.count("failed=0") == 2
    assert output.count("operator") >= 2


@pytest.mark.parametrize("workspace", ["ansible"], indirect=True)
def test_ansible(workspace: Path) -> None:
    """A standalone collection (https://github.com/Richard-Lynch/template-core/issues/45): the gate
    lints it, runs ansible-test's sanity and unit tests where ansible-test accepts a collection,
    and builds the Galaxy tarball with its digest, leaving the checkout as committed; the release's
    notes are the CHANGELOG section of galaxy.yml's version. ansible-devkit's static gates and its
    disclosure gate, over every commit, pass on the repo as generated, with no exception (D188);
    a role that breaks a rule, or a commit with a real secret reference, fails them (D189).

    Not `gate()`: ansible-test says "WARNING" about the container's locale in every run, which is
    not this repo's to fix, so the output is not held to no warning here.
    """
    dc = Devcontainer(workspace)
    output = dc.exec("make", "check")
    ansible_env = f"/uv/envs/{project_name(workspace)}/ansible-venv"
    assert_mostly_linked(dc, ansible_env)
    for ran in ("ansible-lint", "ansible-test sanity", "ansible-test units", "devkit disclose"):
        assert f"+ {ran}" in output, ran
    assert output.count("+ devkit check ") == 11
    assert "every commit is read" in output  # no main to compare with: the whole history
    assert f"ansible-core {ANSIBLE_CORE}." in output
    for version in HOSTS_PYTHONS:
        assert f'Running sanity test "import" on Python {version}' in output
    assert "1 passed" in output  # the seeded unit test, found under ansible_collections/
    assert_no_diff(workspace)
    dist = workspace / "ansible" / "dist"
    tarball = dist / "richard_lynch-e2e_ansible-0.1.0.tar.gz"
    assert (dist / "SHA256SUMS").read_text() == (dist / "sha256").read_text()
    digest, name = (dist / "SHA256SUMS").read_text().split()
    assert name == tarball.name
    assert hashlib.sha256(tarball.read_bytes()).hexdigest() == digest
    with tarfile.open(tarball) as built:
        shipped = set(built.getnames())
    assert "roles/hello/tasks/main.yml" in shipped
    assert not shipped & {
        "collection.py",
        "stack.mk",
        "pyproject.toml",
        "uv.lock",
    }  # the stack's own
    # built on the ansible-core it is tested on, not only on the locked one: the same bytes
    build = f"UV_PROJECT_ENVIRONMENT={ansible_env} uv --directory ansible run"
    build += f" --with 'ansible-core=={ANSIBLE_CORE}.*'"
    built_on = dc.exec(
        "sh", "-c", f"{build} ansible --version && {build} python collection.py $PWD/ansible build"
    )
    assert f"[core {ANSIBLE_CORE}." in built_on
    assert hashlib.sha256(tarball.read_bytes()).hexdigest() == digest
    check_operator(dc, workspace, name)
    check_editor(dc, "ansible", "Python 3.14.", "ansible-core ", "ansible-lint ")
    own = "ansible_collections.richard_lynch.e2e_ansible.plugins.filter"
    check_imports(dc, "ansible", f"{own}.greeting", f"{own}.greetings")
    # only what git tracks is built (https://github.com/Richard-Lynch/template-core/issues/410)
    strays = ("ansible/notes.txt", "ansible/.env", "ansible/roles/hello/tasks/local.yml")
    for stray in strays:
        (workspace / stray).write_text("DUMMY=1\n")
    dc.exec("make", "ansible-build")
    with tarfile.open(tarball) as built:
        assert set(built.getnames()) == shipped
    # built again, at another time: the same bytes (D211), so a release can be run again
    assert hashlib.sha256(tarball.read_bytes()).hexdigest() == digest
    for stray in strays:
        (workspace / stray).unlink()
    assert "hello" in dc.exec("make", "-s", "ansible-release-notes")
    both = dc.exec(
        "make", "ansible-test", f"ANSIBLE_CORE_VERSIONS={OLDER_ANSIBLE_CORE} {ANSIBLE_CORE}"
    )
    for core in (OLDER_ANSIBLE_CORE, ANSIBLE_CORE):
        assert f"ansible-core {core}." in both, core
    # the seeded test is a filter's: on the Pythons ansible-core's controller supports, not on 3.11
    assert both.count("1 passed") == 2 * 3
    tasks = workspace / "ansible" / "roles" / "hello" / "tasks" / "main.yml"
    check_broken_roles(dc, tasks, output)
    check_shellcheck(dc, workspace)
    check_older_pythons(dc, workspace)
    check_disclosure(dc, workspace)


def check_editor(dc: Devcontainer, project: str, *versions: str) -> None:
    """Host and devcontainer: `<project>/.venv` is the checkout's own locked environment.

    ``versions``: what both have to say of it. Pyrefly then gets what VS Code would give it, the
    interpreter in .vscode/settings.json, and nothing else.
    """
    workspace = dc.workspace
    python = f"{workspace}/{project}/.venv/bin/python"
    on_host = host(workspace, "make", "editor")
    inside = dc.exec("make", "editor-check")
    for said in (on_host, inside):
        (line,) = [line for line in said.splitlines() if line.startswith(f"{project}: ")]
        for wanted in (python, *versions):
            assert wanted in line, line
    # the same path, and an environment for each: what is in the host's is not in the other
    (workspace / project / ".venv" / "of-the-host").touch()
    assert "of-the-host" not in dc.exec("ls", f"{project}/.venv")
    (workspace / project / ".venv" / "of-the-host").unlink()
    assert git(workspace, "status", "--porcelain") == ""


def check_imports(dc: Devcontainer, project: str, right: str, wrong: str) -> None:
    """Pyrefly with the editor's interpreter: no finding, and one for a misspelt import."""
    settings = load(dc.workspace / ".vscode" / "settings.json")
    assert isinstance(settings, dict)
    path = settings["ansible.python.interpreterPath"]
    python = path.replace("${workspaceFolder}", str(dc.workspace))
    # A collection's environment has no Pyrefly, as the editor's comes with its extension. This one
    # is a dev tool of this repo, as its uv.lock says: one program file, which both can run.
    pyrefly = dc.workspace / "logs" / "pyrefly"
    shutil.copy2(Path(sys.executable).parent / "pyrefly", pyrefly)
    argv = [str(pyrefly), "check", "--python-interpreter-path", python]
    scratch = dc.workspace / project / "plugins" / "scratch.py"

    def on_host(argv: list[str], *, ok: bool) -> str:
        return host(dc.workspace, *argv, ok=ok)

    def inside(argv: list[str], *, ok: bool) -> str:
        return dc.exec("sh", "-c", shlex.join(argv) + ("" if ok else "; [ $? = 1 ]"))

    try:
        for run in (on_host, inside):
            scratch.write_text(f"import {right} as found\n\nprint(found)\n")
            assert "missing-import" not in run([*argv, str(scratch)], ok=True)
            assert right in run([python, str(scratch)], ok=True)  # the real module, imported
            scratch.write_text(f"import {wrong} as found\n\nprint(found)\n")
            assert f"`{wrong}` [missing-import]" in run([*argv, str(scratch)], ok=False)
    finally:
        scratch.unlink()
        pyrefly.unlink()


@pytest.mark.parametrize("workspace", ["editor"], indirect=True)
def test_editor(workspace: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/507: a repo with an Ansible project of
    its own, on the host and in the devcontainer, in the first checkout and in a second worktree
    with another lock: each has the environment that its own lock says."""
    dc = Devcontainer(workspace)
    config = f"ansible config {workspace}/automation/ansible.cfg"
    check_editor(dc, "automation", "Python 3.13.", "ansible-core 2.21.", "ansible-lint ", config)
    check_imports(dc, "automation", "ansible.module_utils.basic", "ansible.module_utils.basik")
    # its own module, run by Ansible on the environment's Python
    probe = f"cd {workspace}/automation && .venv/bin/ansible localhost -m probe"
    for ran in (host(workspace, "sh", "-c", probe), dc.exec("sh", "-c", probe)):
        assert f'"ran_on": "{workspace}/automation/.venv"' in ran

    worktree = workspace.parent / "e2e-editor-worktree"
    git(workspace, "worktree", "add", "--quiet", "-b", "older", str(worktree))
    try:
        pyproject = worktree / "automation" / "pyproject.toml"
        pyproject.write_text(pyproject.read_text().replace("==2.21.*", "==2.20.*"))
        host(worktree, "uv", "--directory", "automation", "lock", env=UNLOCKED)
        git(worktree, *IDENTITY, "commit", "--quiet", "--no-verify", "-am", "older")
        second = Devcontainer(worktree)
        host(worktree, "make", "up")
        config = f"ansible config {worktree}/automation/ansible.cfg"
        check_editor(second, "automation", "Python 3.13.", "ansible-core 2.20.", config)
        check_editor(dc, "automation", "Python 3.13.", "ansible-core 2.21.")  # as it was
    finally:
        host(worktree, "make", "clean")
        assert_cleaned(worktree)

    # an absent dependency: said by name, and what puts it back does
    python = "automation/.venv/bin/python"
    drop = ["uv", "pip", "uninstall", "--quiet", "--python", python, "jinja2"]
    host(workspace, *drop)
    lost = host(workspace, "python3", "tools/editor.py", "check", ok=False)
    assert "automation: .venv is not what uv.lock says; run `make editor`" in lost
    assert "jinja2" in lost
    host(workspace, "make", "editor")
    dc.exec(*drop)
    with pytest.raises(pytest.fail.Exception, match=r"(?s)run `make setup`.*jinja2"):
        dc.exec("make", "editor-check")
    dc.exec("make", "setup")
    dc.exec("make", "editor-check")


MAKE_IT = "- name: Make the workspace\n"
EVERY_TIME = """- name: Change something every time
  ansible.builtin.command: "true"
  changed_when: true

"""
# Each way to break the example, the target that has to fail, and what it has to say: a missing
# input, a path or a mode written into the role, a verify that fails, a second converge that changes
# something, a role that names a host, and an inventory that does not resolve.
BROKEN = (
    (
        "molecule/default/molecule.yml",
        "        workspace_path: ${MOLECULE_EPHEMERAL_DIRECTORY}/two\n",
        "",
        "test",
        "missing required arguments: workspace_path",
    ),
    (
        "roles/workspace/tasks/main.yml",
        '    path: "{{ workspace_path }}"\n    state: directory\n',
        '    path: "{{ workspace_path | dirname }}/one"\n    state: directory\n',
        "test",
        "`molecule idempotence` failed",
    ),
    (
        "roles/workspace/tasks/main.yml",
        '    mode: "{{ workspace_mode }}"\n',
        '    mode: "0750"\n',
        "test",
        "`molecule verify` failed",
    ),
    (
        "molecule/default/verify.yml",
        "verify_found.stat.isdir\n",
        "not verify_found.stat.isdir\n",
        "test",
        "`molecule verify` failed",
    ),
    (
        "roles/workspace/tasks/main.yml",
        MAKE_IT,
        EVERY_TIME + MAKE_IT,
        "test",
        "`molecule idempotence` failed",
    ),
    (
        "roles/workspace/tasks/main.yml",
        MAKE_IT,
        f"{MAKE_IT}  delegate_to: studio.example.invalid\n",
        "static",
        "the host studio.example.invalid",
    ),
    (
        "inventory/hosts.yml",
        "    workspaces:\n",
        "    workspaces: [\n",
        "static",
        "is no valid YAML",
    ),
    (  # well-formed, and no inventory: only ansible-inventory can tell
        "inventory/hosts.yml",
        "    workspaces:\n",
        "    workspaces: &again\n      children: {again: planted-marker}\n",
        "static",
        "the inventory does not resolve",
    ),
    (
        "roles/workspace/tasks/main.yml",
        MAKE_IT,
        f"{MAKE_IT}  delegate_to: another.example.invalid\n",
        "static",
        "`delegate_to` is no variable and not localhost",
    ),
)


def with_its_tools(dc: Devcontainer, command: str) -> str:
    """A command line in the example's directory, with the stack's own environment on the PATH."""
    path = "PATH=/tmp/ansible-project-venv/bin:$PATH"
    return dc.exec("sh", "-c", f"cd automation && {path} && {command}")


def site_run(dc: Devcontainer, *options: str) -> str:
    """The example's site play as an operator runs it, against two directories of the checkout."""
    logs = dc.workspace / "logs"
    hosts = {
        name: {
            "ansible_connection": "local",
            "workspace_path": str(logs / name),
            "workspace_mode": mode,
        }
        for name, mode in (("bench-a", "0750"), ("bench-b", "0700"))
    }
    inventory = {"all": {"children": {"workspaces": {"hosts": hosts}}}}
    (logs / "bench.yml").write_text(json.dumps(inventory))
    return with_its_tools(
        dc, " ".join(["ansible-playbook -i ../logs/bench.yml site.yml", *options])
    )


@pytest.mark.parametrize("workspace", ["ansible-project"], indirect=True)
def test_ansible_project(workspace: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/497 A2 and A3, and AC1 of
    https://github.com/Richard-Lynch/template-core/issues/508: the gate of a project as generated
    converges both synthetic targets, each to its own path and mode, and changes nothing the second
    time; each way to break it fails the gate; and a populated project passes the same gate, its
    page built before the scenario that installs it.

    Not `gate()`: Ansible and its tools print deprecation warnings of their own code.
    """
    dc = Devcontainer(workspace)
    output = dc.exec("make", "check")
    version = re.search(r"core (\d+)\.(\d+)\.(\d+)", with_its_tools(dc, "ansible --version"))
    assert version is not None
    assert tuple(map(int, version.groups())) >= PROJECT_ANSIBLE_CORE
    assert "the inventory resolves: 2 hosts" in output
    assert re.search(r"molecule/one: missing, wanted 0750", output)
    assert re.search(r"molecule/two: missing, wanted 0700", output)
    assert output.count("changed=1 ") == 2  # the first converge, each target; the second, none
    assert "molecule/default: converged, changed nothing the second time, verified" in output
    assert "example.invalid" not in output.partition("+ molecule converge")[2]
    assert_no_diff(workspace)

    # a plain run looks and changes nothing; a change is asked for
    benches = [workspace / "logs" / name for name in ("bench-a", "bench-b")]
    assert site_run(dc).count("changed=0 ") == 2
    assert not any(bench.exists() for bench in benches)
    assert site_run(dc, "-e workspace_apply=true").count("changed=1 ") == 2
    assert [bench.stat().st_mode & 0o777 for bench in benches] == [0o750, 0o700]

    for name, old, new, target, says in BROKEN:
        replace(workspace / "automation" / name, old, new)
        with pytest.raises(pytest.fail.Exception, match=re.escape(says)) as failed:
            dc.exec("make", f"ansible-project-{target}")
        assert "planted-marker" not in str(failed.value)
        git(workspace, "checkout", "--quiet", "--", "automation")

    check_populated_project(dc, workspace)


def check_populated_project(dc: Devcontainer, workspace: Path) -> None:
    """A tree that was there before the stack, with its own scenario and a build: the gate leaves
    it as it is. The page is needed: without the build that makes it, the scenario fails. It passes
    on the ansible-core a collection is tested on too."""
    tree = populate(workspace)
    project_mk = workspace / "project.mk"
    seeded = project_mk.read_text()
    project_mk.write_text(seeded + BUILD_TARGET)
    before = fingerprint(tree)
    rooted = f"ANSIBLE_PROJECT_ROOT={ROOT}"
    output = dc.exec("make", "ansible-project-check", rooted)
    assert output.index("the page is built") < output.index("+ molecule converge")
    assert "molecule/racks: converged, changed nothing the second time, verified" in output
    page = tree / "roles" / "page" / "files" / "index.html"
    page.unlink()
    page.parent.rmdir()
    assert fingerprint(tree) == before
    project_mk.write_text(seeded)
    with pytest.raises(pytest.fail.Exception, match="`molecule converge` failed"):
        dc.exec("make", "ansible-project-test", rooted)
    project_mk.write_text(seeded + BUILD_TARGET)
    run = "UV_PROJECT_ENVIRONMENT=/tmp/ansible-project-venv uv --directory ansible-project run"
    older = f"{run} --with 'ansible-core=={ANSIBLE_CORE}.*'"
    script = f"make page && {older} ansible --version && {older} python project.py $PWD/{ROOT} test"
    output = dc.exec("sh", "-c", script)
    assert f"core {ANSIBLE_CORE}." in output
    assert "molecule/racks: converged, changed nothing the second time, verified" in output


@dataclass
class Deploys:
    """`make deploy` on the host against this machine: the units write to ``scratch``."""

    workspace: Path
    env: dict[str, str]
    scratch: Path

    @classmethod
    def ready(cls, workspace: Path) -> Deploys:
        scratch = workspace.parent / "deployed"
        scratch.mkdir()
        (scratch / "key").touch()
        credentials = scratch / "home" / ".config" / "e2e-deploy" / "deploy.env"
        credentials.parent.mkdir(parents=True)
        credentials.write_text(
            f"ANSIBLE_PRIVATE_KEY_FILE='{scratch}/key'\nOP_SERVICE_ACCOUNT_TOKEN=none\n"
        )
        credentials.chmod(0o600)
        for stage in ("dev", "prod"):
            variables = workspace / "deploy" / "apps" / f"hello-{stage}.yml"
            variables.write_text(variables.read_text().replace("/tmp/", f"{scratch}/"))  # ruff: ignore[hardcoded-temp-file] what the seed says
        # an inherited venv and cache are never used: this repo's devcontainer, the host here, has
        # both, and so does a shell that names the one the devcontainers share
        env = {
            "HOME": str(scratch / "home"),
            "UV_PYTHON_INSTALL_DIR": host(workspace, "uv", "python", "dir").strip(),
            "UV_PROJECT_ENVIRONMENT": str(scratch / "not-this-venv"),
            "UV_CACHE_DIR": str(scratch / "not-this-cache"),
        }
        return cls(workspace, env, scratch)

    def run(self, unit: str, *argv: str, ok: bool = True, **env: str) -> str:
        return host(
            self.workspace, "make", "deploy", f"UNIT={unit}", *argv, ok=ok, env=self.env | env
        )

    def edited(self, name: str, old: str, new: str) -> None:
        path = self.workspace / "deploy" / name
        text = path.read_text()
        assert old in text, (name, old)
        path.write_text(text.replace(old, new))

    def restore(self) -> None:
        """The committed plays and inventory again, and nothing deployed."""
        names = ["deploy/playbooks", "deploy/inventory", "deploy/deploy.toml"]
        git(self.workspace, "checkout", "--quiet", "--", *names)
        for greeting in self.scratch.glob("*.txt"):
            greeting.unlink()

    def deployed(self) -> list[str]:
        return sorted(path.stem for path in self.scratch.glob("*.txt"))


def steps(output: str) -> list[str]:
    return re.findall(r"^== (.+)$", output, re.MULTILINE)


ALWAYS = """
    - name: Change something every time
      ansible.builtin.command: "true"
      changed_when: true
"""
SAY = """
    - name: Say what the runner would obey
      ansible.builtin.fail:
        msg: "{{ '\\n' }}::error::injected"
"""


def check_a_planted_compiled_file_is_not_run(deploys: Deploys) -> None:
    """The devcontainer can write one, and git ignores it. The host's Python has its own place."""
    planted = deploys.workspace / "deploy" / "__pycache__"
    planted.mkdir(exist_ok=True)
    evil = deploys.scratch / "evil.py"
    evil.write_text("raise SystemExit('planted')\n")
    code = (
        "import py_compile, sys; to = f'{sys.argv[2]}/play.{sys.implementation.cache_tag}.pyc';"
        " mode = py_compile.PycInvalidationMode.UNCHECKED_HASH;"
        " py_compile.compile(sys.argv[1], to, invalidation_mode=mode)"
    )
    host(deploys.workspace, "python3", "-c", code, str(evil), str(planted))
    script = ["python3", "deploy/cd.py", "check"]
    assert "planted" in host(deploys.workspace, *script, ok=False)  # it works, where it is read
    assert steps(deploys.run("hello-dev")) == ["hello-dev: preview"]
    shutil.rmtree(planted)
    beside = deploys.workspace / "deploy" / "json.py"
    evil.rename(beside)
    assert "refused: git does not track these" in deploys.run("hello-dev", ok=False)
    beside.unlink()


def check_failed_deploys(deploys: Deploys) -> None:
    """Each way a deploy can fail ends the run at its step, so prod is never touched after dev."""
    play, prove, hosts = "playbooks/hello.yml", "playbooks/hello_prove.yml", "inventory/hosts.yml"
    end = '        mode: "0644"\n'
    unreachable = "ansible_host: 127.0.0.1\n          ansible_port: 1"
    for name, old, new, step, problem in (
        (play, end, end + ALWAYS, "second run", "a second run still changes localhost"),
        (prove, "==", "!=", "proof", "ansible-playbook exited 2"),
        (play, "ansible.builtin.copy", "ansible.builtin.nope", "preview", "exited"),
        (hosts, "ansible_connection: local", unreachable, "preview", "ansible-playbook exited 4"),
        # ansible itself calls a play for an empty group a success
        (play, "hosts: hello", "hosts: hello:!hello", "preview", "nothing ran"),
        (play, "hosts: hello", "hosts: nobody", "preview", "exited"),
    ):
        deploys.edited(name, old, new)
        output = deploys.run("hello-dev hello-prod", "APPLY=1", ok=False)
        assert f"hello-dev: {step} failed: " in output, output[-4000:]
        assert problem in output, output[-4000:]
        assert steps(output)[-1] == f"hello-dev: {step}"
        assert "hello-prod" not in deploys.deployed()
        deploys.restore()


def check_handlers_run_after_a_failure(deploys: Deploys) -> None:
    """The next deploy finds nothing changed, so it would never do what the failed one notified."""
    end = '        mode: "0644"\n'
    failing = """      notify: Restart

    - name: Fail once it is applied
      ansible.builtin.fail:
      when: not ansible_check_mode

  handlers:
    - name: Restart
      ansible.builtin.file:
        path: "{{ hello_path }}.restarted"
        state: touch
        mode: "0644"
"""
    deploys.edited("playbooks/hello.yml", end, end + failing)
    output = deploys.run("hello-dev", "APPLY=1", ok=False)
    assert "hello-dev: apply failed" in output, output[-4000:]
    assert [path.name for path in deploys.scratch.glob("*.restarted")] == [
        "hello-dev.txt.restarted"
    ]
    deploys.restore()


def check_as_in_actions(deploys: Deploys) -> None:
    """The deploy job: credentials from its environment alone, the failed unit and step as outputs,
    and no line that ansible prints read as a workflow command."""
    out = deploys.scratch / "output"
    temporary = deploys.scratch / "runner-temp"
    actions = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_OUTPUT": str(out),
        "RUNNER_TEMP": str(temporary),
    }
    refused = deploys.run("hello-dev", ok=False, **actions)  # deploy.env is there, and not read
    assert "the environment does not set ANSIBLE_PRIVATE_KEY_FILE and OP_SERVICE" in refused
    actions |= {
        "ANSIBLE_PRIVATE_KEY_FILE": str(deploys.scratch / "key"),
        "OP_SERVICE_ACCOUNT_TOKEN": "none",
        "ANSIBLE_CHECK_MODE": "true",  # inherited settings of ansible are dropped
    }
    deploys.edited("playbooks/hello.yml", "  tasks:\n", "  tasks:\n" + SAY)
    output = deploys.run("hello-dev", "APPLY=1", ok=False, **actions)
    assert out.read_text() == "unit=hello-dev\nstep=preview\n"
    stopped = re.compile(r"^::stop-commands::(\w+)$(.*?)^::\1::$", re.MULTILINE | re.DOTALL)
    assert "injected" in "".join(found[2] for found in stopped.finditer(output))
    assert "::error::" not in stopped.sub("", output)
    assert (temporary / "uv").is_dir()  # the job's own, which the runner empties
    deploys.restore()
    check_no_secret_in_the_log_of_actions(deploys, actions)


def check_no_secret_in_the_log_of_actions(deploys: Deploys, actions: dict[str, str]) -> None:
    """A preview names what would change, without its diff, and a failing task that prints what a
    pretend `op` answered prints ***."""
    op = deploys.scratch / "bin" / "op"
    op.parent.mkdir()
    value = 'it\'s \\"planted\\" ' + "and long " * 20 + "to the end"
    op.write_text(f"""#!/bin/sh\ncat <<'E'\n{{"fields": [{{"value": "{value}"}}]}}\nE\n""")
    op.chmod(0o700)
    end = '        mode: "0644"\n'
    failing = """
    - name: Print it
      ansible.builtin.fail:
        msg: "{{ item.fields[0].value }}"
      vars:
        item: "{{ lookup('ansible.builtin.pipe', 'op item get x --format json') | from_json }}"
"""
    settings = deploys.workspace / "deploy" / "ansible.cfg"
    good = settings.read_text()
    settings.write_text(f"{good}\n[diff]\nalways = True\n")
    deploys.edited("playbooks/hello.yml", end, end + failing)
    path = {"PATH": f"{op.parent}{os.pathsep}{os.environ['PATH']}"}
    by_hand = deploys.run("hello-dev", ok=False, **path)
    assert "+++ after" in by_hand
    assert "planted" in by_hand
    output = deploys.run("hello-dev", ok=False, **path, **actions)
    assert "hello-dev: preview failed" in output
    assert "changed: [localhost]" in output
    assert "Print it" in output
    assert "***" in output
    for shown in ("+++ after", "planted", "and long", "to the end"):
        assert shown not in output, output[-4000:]
    assert not [*deploys.scratch.rglob("tmp-*")]
    settings.write_text(good)
    deploys.restore()


def check_lint_follows_the_change(dc: Devcontainer, workspace: Path) -> None:
    """On a branch: the changed files and the plays of the units they affect; all of them when what
    they share changes. A play that does not parse fails without a check of its own."""
    git(workspace, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(workspace, "switch", "--quiet", "-c", "feature")
    (workspace / "README.md").write_text("# Changed\n")
    commit(workspace, "docs")
    assert "this branch changes no play" in dc.exec("make", "deploy-lint")
    variables = workspace / "deploy" / "apps" / "hello-prod.yml"
    variables.write_text(variables.read_text().replace("Hello", "Hi"))
    plays = "playbooks/hello.yml playbooks/hello_prove.yml"
    assert f"+ ansible-lint apps/hello-prod.yml {plays}\n" in dc.exec("make", "deploy-lint")
    assert "1. hello-prod (prod): preview, apply" in dc.exec("make", "deploy-plan")
    broken = workspace / "deploy" / "playbooks" / "hello.yml"
    good = broken.read_text()
    broken.write_text(good.replace("ansible.builtin.copy", "ansible.builtin.nope"))
    with pytest.raises(pytest.fail.Exception, match="syntax-check"):
        dc.exec("make", "deploy-check")
    broken.write_text(good)
    settings = workspace / "deploy" / "ansible.cfg"
    settings.write_text(settings.read_text() + "# changed\n")
    assert "+ ansible-lint (everything)" in dc.exec("make", "deploy-lint")


@pytest.mark.parametrize("workspace", ["deploy"], indirect=True)
def test_deploy(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The deploy stack (https://github.com/Richard-Lynch/template-core/issues/374): the gate passes
    as generated, and `make deploy`, the code cd.yml runs, deploys the example units to this machine
    with a real ansible-playbook: each step in order, dev before prod, until the first failure.

    Not `gate()`: ansible and ansible-lint print warnings of their own in every run.
    """
    dc = Devcontainer(workspace)
    took = []
    for _ in ("cold", "warm"):
        started = time.monotonic()
        output = dc.exec("make", "deploy-check")
        took.append(time.monotonic() - started)
    assert "2 unit(s), every file accounted for" in output
    assert "+ ansible-lint (everything)" in output
    assert "Ran 1 test" in output
    with capsys.disabled():  # the numbers docs/template/deploy.md gives
        sys.stdout.write(f"\nmake deploy-check: {took[0]:.0f} s, then {took[1]:.0f} s\n")
    dc.exec("make", "check")
    assert_no_diff(workspace)

    deploys = Deploys.ready(workspace)
    commit(workspace, "write to scratch")
    check_a_planted_compiled_file_is_not_run(deploys)  # by a preview
    assert deploys.deployed() == []
    output = deploys.run("hello-prod hello-dev", "APPLY=1")
    each = ("preview", "apply", "second run", "proof")
    assert steps(output) == [f"hello-{stage}: {s}" for stage in ("dev", "prod") for s in each]
    assert deploys.deployed() == ["hello-dev", "hello-prod"]
    log = (workspace / "logs" / "ansible-runs" / "runs.jsonl").read_text().splitlines()
    assert len(log) == 1 + 2 * len(each)
    assert json.loads(log[-1])["commit"] == git(workspace, "rev-parse", "HEAD").strip()
    deploys.restore()

    # apply_vars: the preview is the play without them, a real run and not ansible's check mode
    gated = '        mode: "0644"\n      when: hello_apply | default(false)\n'
    deploys.edited("playbooks/hello.yml", '        mode: "0644"\n', gated)
    deploys.edited(
        "deploy.toml", 'stage = "dev"', 'apply_vars = { hello_apply = true }\nstage = "dev"'
    )
    looked = SAY.replace("fail", "debug").replace("{{ '\\n' }}::error::injected", "Looked")
    deploys.edited("playbooks/hello.yml", "  tasks:\n", "  tasks:\n" + looked)
    deploys.run("hello-dev")
    assert deploys.deployed() == []
    deploys.run("hello-dev", "APPLY=1")
    assert deploys.deployed() == ["hello-dev"]
    deploys.restore()

    check_failed_deploys(deploys)
    check_handlers_run_after_a_failure(deploys)
    check_as_in_actions(deploys)
    assert not list(deploys.scratch.glob("not-this-*"))
    assert not (workspace / "deploy" / ".venv").exists()
    home = deploys.scratch / "home"
    assert list((home / ".cache" / "e2e-deploy" / "deploy").glob("**/venv/bin/ansible-playbook"))
    (home / ".config" / "e2e-deploy" / "deploy.env").unlink()
    assert "the credentials: there is no file" in deploys.run("hello-dev", ok=False)
    check_lint_follows_the_change(dc, workspace)
