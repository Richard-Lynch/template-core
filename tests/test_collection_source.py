"""Both stacks use one installer on fresh copies and updates."""

import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit.gate import devcontainer_env
from tests.kit.render import TemplateRepo, commit, render, update

URL = "https://registry.example/repos/read/api/"
ACTIVE = f"# managed by template-core\nactive\n{URL}\n"
ENDPOINT = "OPENARTIFACT_ANSIBLE_URL"
CREDENTIAL_NAME = "OPENARTIFACT_ANSIBLE_TOKEN"
SOURCE = "ANSIBLE_COLLECTION_SOURCE"
RANGE = "demo.other:>=1.2.3,<2.0.0"
PIN = "collections:\n  - name: demo.other\n    version: 1.2.4\n"
# Record only which authentication reached the installer. Never store the value.
INSTALL = f"""#!{sys.executable}
import json, os, pathlib, sys
base = pathlib.Path(__file__).parent
env = os.environ
args = sys.argv[1:]
address = env.get("ANSIBLE_GALAXY_SERVER_SELECTED_URL", "")
target = "relay" if address.startswith("http:") else address or None
entry = [env.get("ANSIBLE_GALAXY_SERVER_LIST"), target,
         bool(env.get('ANSIBLE_GALAXY_SERVER_SELECTED_TOKEN')), args]
if 'OPENARTIFACT_ANSIBLE_TOKEN' in env or 'OP_SERVICE_ACCOUNT_TOKEN' in env:
    sys.exit(7)
with (base / 'calls').open('a') as calls:
    print(json.dumps(entry), file=calls)
sys.exit(3 if (base / 'fail').exists() else 0)
"""
LINT = """#!/bin/sh
test -z "${OPENARTIFACT_ANSIBLE_TOKEN:-}" && test -z "${ANSIBLE_GALAXY_SERVER_SELECTED_TOKEN:-}"
"""
UV = """#!/bin/sh
cd "$2" && shift 3 && exec "$@"
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return prepare(tmp_path)


def prepare(tmp_path: Path, *, upgrade: bool = False) -> Path:
    template = TemplateRepo.at(tmp_path / "release", "v2.10.1") if upgrade else None
    repo = render(
        tmp_path / "repo",
        stacks=["ansible", "deploy"],
        template=template.path if template else None,
    )
    galaxy = repo / "ansible" / "galaxy.yml"
    galaxy.write_text(
        galaxy.read_text().replace(
            "dependencies: {}", 'dependencies:\n  demo.other: ">=1.2.3,<2.0.0"'
        )
    )
    requirements = repo / "deploy" / "requirements.yml"
    requirements.write_text(PIN)
    commit(repo)
    if template:
        template.release_working_tree("v1.1.0")
        update(repo)
        assert requirements.read_text() == PIN
    for name, body in (("uv", UV), ("ansible-galaxy", INSTALL), ("ansible-lint", LINT)):
        binary = tmp_path / name
        binary.write_text(body)
        binary.chmod(0o755)
    return repo


def invoke(repo: Path, *targets: str, error: str = "", **settings: str) -> list[list[object]]:
    calls = repo.parent / "calls"
    calls.unlink(missing_ok=True)
    env = devcontainer_env(repo)
    for variable in (SOURCE, ENDPOINT, CREDENTIAL_NAME):
        env.pop(variable, None)
    env.update(
        PATH=f"{repo.parent}:{os.environ['PATH']}",
        ANSIBLE_WORKSPACE=str(repo.parent / "workspace"),
        **settings,
    )
    done = subprocess.run(
        ["make", *targets, f"DEPLOY_UV=DEPLOY_STATE={repo.parent}/deploy uv --directory deploy"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (
        CREDENTIAL_NAME not in settings
        or settings[CREDENTIAL_NAME] not in done.stdout + done.stderr
    )
    assert (done.returncode != 0) == bool(error), done.stderr
    assert error in done.stderr
    return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def check_native(repo: Path) -> None:
    settings = {ENDPOINT: URL, CREDENTIAL_NAME: secrets.token_hex(20)}
    left, right = invoke(repo, "ansible-lint", "deploy-lint", **settings)
    for row in (left, right):
        assert row[:3] == ["selected", URL, True]
        assert isinstance(row[3], list)
        assert "--no-cache" in row[3]
    assert isinstance(left[3], list)
    assert left[3][-1] == RANGE
    assert isinstance(right[3], list)
    assert right[3][-2:] == ["-r", "requirements.yml"]
    assert invoke(repo, "deploy-lint", **settings) == []  # same source and lock
    settings[SOURCE] = "galaxy"
    public = invoke(repo, "ansible-lint", "deploy-lint", **settings)
    assert len(public) == 2
    for row in public:
        assert row[:3] == ["selected", "https://galaxy.ansible.com/", False]
    defaults = invoke(repo, "ansible-lint", "deploy-lint")
    assert len(defaults) == 2
    for row in defaults:
        assert row[:3] == [None, None, False]


def test_a_fresh_project_keeps_its_own_ranges_and_pins(project: Path) -> None:
    relative = "collection_source.py"
    assert (project / "ansible" / relative).read_bytes() == (
        project / "deploy" / relative
    ).read_bytes()
    check_native(project)


@pytest.mark.update
def test_an_updated_project_keeps_its_own_ranges_and_pins(tmp_path: Path) -> None:
    check_native(prepare(tmp_path, upgrade=True))


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        ({SOURCE: "auto"}, SOURCE),
        ({SOURCE: "openartifact"}, ENDPOINT),
        ({ENDPOINT: URL}, CREDENTIAL_NAME),
        ({ENDPOINT: URL.replace("https", "http")}, ENDPOINT),
        ({ENDPOINT: URL.replace("registry", "user@registry")}, ENDPOINT),
        ({ENDPOINT: URL + "?key=value"}, ENDPOINT),
        ({ENDPOINT: URL.replace("read", "..")}, ENDPOINT),
    ],
)
def test_invalid_settings_stop_before_install(
    project: Path, settings: dict[str, str], reason: str
) -> None:
    assert invoke(project, "ansible-lint", error=reason, **settings) == []


def test_an_install_error_never_retries_on_another_source(project: Path) -> None:
    (project.parent / "fail").touch()
    settings = {ENDPOINT: URL, CREDENTIAL_NAME: secrets.token_hex(20)}
    for target in ("ansible-lint", "deploy-lint"):
        (attempt,) = invoke(project, target, error="OpenArtifact install failed", **settings)
        assert attempt[:3] == ["selected", URL, True]


def test_a_requirement_cannot_choose_another_server(project: Path) -> None:
    settings = {ENDPOINT: URL, CREDENTIAL_NAME: secrets.token_hex(20)}
    (project / "deploy" / "requirements.yml").write_text(
        PIN + "    source: https://other.example/\n"
    )
    assert invoke(project, "deploy-lint", error="names and versions only", **settings) == []


def test_a_disposable_relay_requires_explicit_selection_and_no_token(project: Path) -> None:
    url = f"http://127.0.0.1:8000/{secrets.token_hex(16)}/repos/read/api/"
    assert invoke(project, "ansible-lint", error=ENDPOINT, **{ENDPOINT: url}) == []
    settings = {SOURCE: "openartifact", ENDPOINT: url}
    (attempt,) = invoke(project, "ansible-lint", **settings)
    assert attempt[:3] == ["selected", "relay", False]
    settings[CREDENTIAL_NAME] = secrets.token_hex(20)
    assert invoke(project, "ansible-lint", error=CREDENTIAL_NAME, **settings) == []


def test_prepared_consumer_keeps_native_installation(project: Path) -> None:
    (project / "ansible/registry.url").write_text(ACTIVE.replace("active", "prepare"))
    check_native(project)


@pytest.mark.parametrize(
    "marker",
    [
        URL,
        ACTIVE.replace("#", ""),
        ACTIVE.replace("active", "unknown"),
        ACTIVE.replace("https:", "http:"),
        ACTIVE.replace("example/", "example:65536/"),
        ACTIVE + "extra\n",
    ],
)
def test_malformed_marker_stops_before_installation(project: Path, marker: str) -> None:
    (project / "ansible/registry.url").write_text(marker)
    assert invoke(project, "ansible-lint", error="invalid ansible/registry.url") == []


def test_dangling_marker_does_not_disable_the_lock(project: Path) -> None:
    (project / "ansible/registry.url").symlink_to("missing")
    assert invoke(project, "ansible-lint", error="unsafe ansible/registry.url") == []


@pytest.fixture
def locked(project: Path) -> Path:
    stack = project / "ansible"
    (stack / "registry.url").write_text(ACTIVE)
    entries = [
        {"name": name, "version": version, "sha256": hashlib.sha256(name.encode()).hexdigest()}
        for name, version in [("demo.other", "1.2.4"), ("demo.indirect", "3.1.0")]
    ]
    (stack / "collections.lock.json").write_text(json.dumps({"collections": entries}))
    installer = project.parent / "ansible-galaxy"
    manifest = """
if args[:2] == ["collection", "download"]:
    folder = pathlib.Path(args[args.index("--download-path") + 1])
    assert folder.is_dir() and not list(folder.iterdir())
    (folder / "requirements.yml").write_text("ignored")
    (folder / "demo-other-1.2.4.tar.gz").write_bytes(b"demo.other")
    other = folder / "demo-indirect-3.1.0.tar.gz"
    other.write_bytes(b"demo.indirect")
    if (base / "corrupt").exists():
        other.write_bytes(b"corrupt")
    if (base / "wrong-name").exists():
        other.rename(folder / "demo-indirect-3.1.1.tar.gz")
    if (base / "extra").exists():
        (folder / "extra").touch()
if "--offline" in args and args[-1].endswith(".tar.gz"):
    for archive in args[args.index("-p") + 2:]:
        path = pathlib.Path(archive)
        namespace, name, version = path.name.removesuffix(".tar.gz").split("-")
        assert path.read_bytes() == (namespace + "." + name).encode()
        destination = pathlib.Path(args[args.index("-p") + 1])
        directory = destination / "ansible_collections" / namespace / name
        directory.mkdir(parents=True)
        info = dict(namespace=namespace, name=name, version=version)
        (directory / "MANIFEST.json").write_text(json.dumps({"collection_info": info}))
"""
    installer.write_text(INSTALL.replace("sys.exit(3", manifest + "sys.exit(3"))
    return project


@pytest.mark.parametrize(
    ("source", "cache", "ci"),
    [("", "openartifact", ""), ("github", "github", ""), ("", "ci", "true")],
)
def test_locked_consumer(locked: Path, source: str, cache: str, ci: str) -> None:
    folder = locked / "logs" / f"registry-{cache}"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "demo-other-1.2.4.tar.gz"
    archive.write_bytes(b"demo.other")
    (folder / "demo-indirect-3.1.0.tar.gz").write_bytes(b"demo.indirect")
    settings = {"ANSIBLE_LOCK_SOURCE": source, "CI": ci}
    archive_call, check_call = invoke(locked, "ansible-lint", **settings)
    for args in [archive_call[3], check_call[3]]:
        assert isinstance(args, list)
        assert args[:3] == ["collection", "install", "--offline"]
    assert isinstance(check_call[3], list)
    assert check_call[3][-1] == RANGE
    archive.write_bytes(b"corrupt")
    assert not invoke(locked, "ansible-lint", error="could not verify", **settings)


def test_galaxy_recovery_uses_only_exact_public_pins_then_installs_offline(locked: Path) -> None:
    settings = {
        SOURCE: "galaxy",
        "ANSIBLE_GALAXY_SERVER_SELECTED_URL": URL,
        "OP_SERVICE_ACCOUNT_TOKEN": secrets.token_hex(20),
    }
    download, archives, ranges = invoke(locked, "ansible-lint", **settings)
    assert download[:3] == ["selected", "https://galaxy.ansible.com/", False]
    args = download[3]
    assert isinstance(args, list)
    assert args[:5] == ["collection", "download", "--no-deps", "--no-cache", "--download-path"]
    assert args[6:] == ["demo.other:1.2.4", "demo.indirect:3.1.0"]
    assert not Path(args[5]).exists()
    for call in (archives, ranges):
        assert call[:3] == [None, None, False]
        assert isinstance(call[3], list)
        assert call[3][:3] == ["collection", "install", "--offline"]
    assert isinstance(ranges[3], list)
    assert ranges[3][-1] == RANGE


@pytest.mark.parametrize("problem", ["corrupt", "wrong-name", "extra", "fail"])
def test_galaxy_recovery_rejects_bad_download_before_install(locked: Path, problem: str) -> None:
    (locked.parent / problem).touch()
    reason = "locked Galaxy download failed" if problem == "fail" else "could not verify"
    (download,) = invoke(locked, "ansible-lint", error=reason, **{SOURCE: "galaxy"})
    assert isinstance(download[3], list)
    assert download[3][:2] == ["collection", "download"]
    assert not Path(download[3][5]).exists()


def test_github_recovery_is_local_to_the_collection_stack(locked: Path) -> None:
    folder = locked / "logs/registry-github"
    folder.mkdir(parents=True)
    (folder / "demo-other-1.2.4.tar.gz").write_bytes(b"demo.other")
    (folder / "demo-indirect-3.1.0.tar.gz").write_bytes(b"demo.indirect")
    archives, ranges, deploy = invoke(
        locked, "ansible-lint", "deploy-lint", ANSIBLE_LOCK_SOURCE="github"
    )
    for row in [archives, ranges]:
        assert isinstance(row[3], list)
        assert "--offline" in row[3]
    assert deploy[:3] == [None, None, False]
    assert isinstance(deploy[3], list)
    assert deploy[3][:5] == ["collection", "install", "-r", "requirements.yml", "-p"]


def test_inline_dependency_cannot_bypass_the_lock(locked: Path) -> None:
    galaxy = locked / "ansible" / "galaxy.yml"
    block = 'dependencies:\n  demo.other: ">=1.2.3,<2.0.0"'
    text = galaxy.read_text()
    assert block in text
    galaxy.write_text(text.replace(block, 'dependencies: {demo.missing: ">=2.0.0"}'))
    assert not invoke(
        locked,
        "ansible-lint",
        error="must include each galaxy.yml dependency",
        ANSIBLE_LOCK_SOURCE="galaxy",
    )
    galaxy.write_text(text.replace(block, 'dependencies: {demo.other: ">=2.0.0"}'))
    installer = locked.parent / "ansible-galaxy"
    refusal = 'if args[-1] == "demo.other:>=2.0.0": sys.exit(1)\n'
    installer.write_text(installer.read_text().replace("sys.exit(3", refusal + "sys.exit(3"))
    _, _, ranges = invoke(
        locked,
        "ansible-lint",
        ANSIBLE_LOCK_SOURCE="galaxy",
        error="offline collection installation or dependency validation failed",
    )
    assert isinstance(ranges[3], list)
    assert ranges[3][-1] == "demo.other:>=2.0.0"
