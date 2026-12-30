"""Drive the rendered reader at its HTTPS and 1Password boundaries, without network or secrets."""

import hashlib
import http.client
import json
import os
import runpy
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit.render import render

GROUP = "https://registry.example/repos/ansible/api/"
FILE = "community-general-13.5.2.tar.gz"
VERSION = "/repos/ansible/api/v3/collections/community/general/versions/13.5.2/"
ARCHIVE = "/repos/ansible/api/v3/artifacts/collections/" + FILE
DATA = b"original bytes"
PIN = {"name": "community.general", "version": "13.5.2", "sha256": hashlib.sha256(DATA).hexdigest()}
ISSUER = "runner.actions.githubusercontent.com"
WORKFLOW = "owner/repo/.github/workflows/ansible-read.yml@refs/heads/main"


@pytest.fixture(scope="module")
def script(tmp_path_factory: pytest.TempPathFactory) -> Path:
    repo = render(tmp_path_factory.mktemp("consumer"), stacks=["ansible"])
    return repo / "ansible" / "registry_fetch.py"


class Reader:
    def __init__(self, script: Path, root: Path) -> None:
        self.script = str(script)
        self.lock = root / "lock.json"
        self.lock.write_text(json.dumps({"collections": [PIN]}))
        self.dest = root / "archives"
        self.calls: list[str] = []
        self.uid = "a" * 26
        self.identity = secrets.token_hex(20)
        self.reader = "oa_dep_" + secrets.token_hex(32)
        self.row: dict[str, object] = {"title": "demo", "id": self.uid}
        self.rows = [self.row]
        self.concealed = {"id": "credential", "type": "CONCEALED", "value": self.reader}
        self.grant: dict[str, object] = {
            "token_type": "Bearer",
            "token_kind": "deploy",
            "expires_in": 600,
            "access_token": self.reader,
        }
        self.location = "https://registry.example" + ARCHIVE
        self.download = DATA
        self.status = 200
        self.denial = 403

    def run(self, mode: str = "--op", url: str = GROUP) -> None:
        argv = [self.script, mode, "--lock", str(self.lock), "--dest", str(self.dest)]
        if mode != "--offline":
            argv.extend(["--url", url])
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", argv)
            patch.setattr(http.client, "HTTPSConnection", self)
            patch.setattr(subprocess, "run", self.op)
            runpy.run_path(self.script, run_name="__main__")

    def op(self, args, *, env, **kwargs):
        assert args[:2] == ["op", "item"]
        assert args[-4:] == ["--vault", "example", "--format", "json"]
        assert set(env) <= {"PATH", "HOME", "OP_ACCOUNT", "OP_SERVICE_ACCOUNT_TOKEN"}
        command = args[2:-4]
        self.calls.append(command[0])
        if command == ["get", self.uid, "--reveal"]:
            result = self.row | {
                "category": "API_CREDENTIAL",
                "version": 1,
                "fields": [self.concealed],
            }
        else:
            assert command in (["list", "--include-archive"], ["list"])
            result = self.rows
        return subprocess.CompletedProcess(args, 0, json.dumps(result).encode())

    def __call__(self, host, *, timeout):
        self.host = host
        return self

    def request(self, method, path, body, headers):
        self.calls.append(path)
        if self.host == ISSUER:
            assert path == "/id?job=1&audience=read"
            expected = "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
            assert headers == {"Authorization": expected}
            self.raw = json.dumps({"value": self.identity}).encode()
            return
        assert self.host == "registry.example"
        if os.environ.get("GITHUB_ACTIONS"):
            assert headers["CF-Access-Client-Id"] == os.environ["OA_ACCESS_ID"]
            assert headers["CF-Access-Client-Secret"] == os.environ["OA_ACCESS_SECRET"]
        else:
            assert set(headers) == {"Authorization"}
        if path == "/api/v1/auth/oidc/exchange":
            assert method == "POST"
            assert "Authorization" not in headers
            assert json.loads(body) == {"policy": "reader", "token": self.identity}
            self.raw = json.dumps(self.grant).encode()
            return
        if path == ARCHIVE.removesuffix(FILE):
            assert method == "POST"
            assert body == b"--check--\r\n"
            self.status = self.denial
            self.raw = b""
            return
        assert method == "GET"
        assert headers["Authorization"] == "Bearer " + self.reader
        if path == VERSION:
            self.raw = json.dumps(
                {
                    "version": PIN["version"],
                    "download_url": self.location,
                    "artifact": {"sha256": PIN["sha256"], "filename": FILE, "size": len(DATA)},
                }
            ).encode()
        else:
            assert path == ARCHIVE
            self.raw = self.download

    def getresponse(self):
        return self

    def read(self, size):
        return self.raw[:size]

    def close(self):
        return


@pytest.fixture
def reader(script: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Reader:
    settings = {"OPENARTIFACT_READ_ITEM": "demo", "OPENARTIFACT_READ_VAULT": "example"}
    monkeypatch.setattr(os, "environ", settings)
    return Reader(script, tmp_path)


@pytest.fixture
def hosted(reader: Reader) -> Reader:
    os.environ.update(
        GITHUB_ACTIONS="true",
        GITHUB_EVENT_NAME="push",
        GITHUB_REPOSITORY="owner/repo",
        GITHUB_REF="refs/heads/main",
        GITHUB_WORKFLOW_REF=WORKFLOW,
        ACTIONS_ID_TOKEN_REQUEST_URL=f"https://{ISSUER}/id?job=1",
        ACTIONS_ID_TOKEN_REQUEST_TOKEN=secrets.token_hex(20),
        OA_ACCESS_ID=secrets.token_hex(20),
        OA_ACCESS_SECRET=secrets.token_hex(20),
        OPENARTIFACT_READ_AUDIENCE="read",
        OPENARTIFACT_READ_POLICY="reader",
    )
    approved = Path(reader.script).with_name("collections.lock.json")
    approved.write_bytes(reader.lock.read_bytes())
    return reader


def test_unapproved_collection_stops_before_auth(hosted: Reader) -> None:
    hosted.lock.write_text(json.dumps({"collections": [PIN | {"name": "another.collection"}]}))
    with pytest.raises(SystemExit, match="approved on main"):
        hosted.run("--github")
    assert not hosted.calls


def test_local_reader_then_cache_and_offline(reader: Reader) -> None:
    reader.dest.mkdir()
    reader.run()
    assert reader.calls == ["list", "list", "get", VERSION, ARCHIVE]
    reader.calls.clear()
    os.environ.clear()
    reader.run()
    reader.run("--offline")
    archive = reader.dest / FILE
    assert list(reader.dest.iterdir()) == [archive]
    assert archive.read_bytes() == DATA
    archive.write_bytes(b"changed")
    with pytest.raises(SystemExit, match="digest"):
        reader.run()
    archive.unlink()
    target = reader.dest.parent / "original"
    target.write_bytes(DATA)
    archive.symlink_to(target)
    with pytest.raises(SystemExit, match="unsafe"):
        reader.run("--offline")
    target.rename(archive)
    (reader.dest / "unexpected").touch()
    with pytest.raises(SystemExit, match="set differs"):
        reader.run()
    assert not reader.calls


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_hosted_reader(hosted: Reader, capsys: pytest.CaptureFixture[str], event: str) -> None:
    os.environ["GITHUB_EVENT_NAME"] = event
    hosted.run("--github")
    assert hosted.calls == [
        "/id?job=1&audience=read",
        "/api/v1/auth/oidc/exchange",
        VERSION,
        ARCHIVE,
    ] + ([ARCHIVE.removesuffix(FILE)] if event == "workflow_dispatch" else [])
    assert (hosted.dest / FILE).read_bytes() == DATA
    message = (
        "Reader verified. Upload refused (HTTP 403).\n" if event == "workflow_dispatch" else ""
    )
    assert capsys.readouterr() == (message, "")


@pytest.mark.parametrize("status", [200, 400, 401])
def test_reader_requires_explicit_denial(hosted: Reader, status: int) -> None:
    os.environ["GITHUB_EVENT_NAME"] = "workflow_dispatch"
    hosted.denial = status
    with pytest.raises(SystemExit, match="reader write denial"):
        hosted.run("--github")
    assert not hosted.dest.exists()


def test_bad_lock_or_url_precedes_access(reader: Reader) -> None:
    for url in (GROUP.replace("https", "http"), GROUP + "?other", GROUP.replace("ansible", "..")):
        with pytest.raises(SystemExit, match="URL"):
            reader.run(url=url)
    for bad in (
        [PIN, PIN],
        [PIN | {"name": "other./name"}],
        [PIN | {"version": "1.2.*"}],
        [PIN | {"sha256": "A" * 64}],
        [PIN | {"source": GROUP}],
        [PIN | {"version": 1}],
    ):
        reader.lock.write_text(json.dumps({"collections": bad}))
        with pytest.raises(SystemExit, match="collection"):
            reader.run()
    reader.lock.write_text('{"collections": [], "collections": []}')
    with pytest.raises(SystemExit, match="lock"):
        reader.run()
    assert not reader.calls


def test_refuse_archived_duplicate_or_unconcealed_reader(reader: Reader) -> None:
    reader.rows.append(reader.row | {"title": "DEMO ", "archived": True})
    with pytest.raises(SystemExit, match="ambiguous"):
        reader.run()
    reader.rows = [reader.row | {"state": "ARCHIVED"}]
    with pytest.raises(SystemExit, match="ambiguous"):
        reader.run()
    reader.rows = [reader.row]
    reader.concealed["type"] = "STRING"
    with pytest.raises(SystemExit, match="credential"):
        reader.run()
    assert VERSION not in reader.calls


def test_wrong_job_or_issuer_never_asks_for_access(hosted: Reader) -> None:
    with pytest.raises(SystemExit, match="CI"):
        hosted.run()
    for key, value in (
        ("GITHUB_EVENT_NAME", "pull_request"),
        ("GITHUB_EVENT_NAME", "workflow_run"),
        ("GITHUB_REF", "refs/heads/topic"),
        ("GITHUB_WORKFLOW_REF", WORKFLOW.replace("ansible-read", "other")),
        ("ACTIONS_ID_TOKEN_REQUEST_URL", "https://elsewhere.example/"),
    ):
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(SystemExit, match=r"trusted|provider"):
                hosted.run("--github")
    assert not hosted.calls


@pytest.mark.parametrize("ttl", [0, 601, True, "600"])
def test_only_temporary_read_access(hosted: Reader, ttl: object) -> None:
    hosted.grant["expires_in"] = ttl
    with pytest.raises(SystemExit, match="temporary"):
        hosted.run("--github")
    assert VERSION not in hosted.calls


def test_no_redirects_unpinned_downloads_or_partial_cache(reader: Reader) -> None:
    reader.status = 302
    with pytest.raises(SystemExit, match="HTTP 302"):
        reader.run()
    reader.status = 200
    original = reader.location
    reader.location = "https://elsewhere.example/" + reader.reader
    with pytest.raises(SystemExit, match="metadata") as failure:
        reader.run()
    assert reader.reader not in str(failure.value)
    assert ARCHIVE not in reader.calls
    reader.location = original
    reader.download = bytes(len(DATA))
    with pytest.raises(SystemExit, match="digest"):
        reader.run()
    assert not reader.dest.exists()
