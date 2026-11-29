"""Unit tests for tools/dev.py, the host bootstrap every generated repo copies.

It is a plain (not Jinja) stdlib script, so it is imported straight from template/tools/; each
test points its ROOT at a throwaway checkout. Every other behaviour is devkit-core's `dk`, tested
there.
"""

import importlib.util
import json
import re
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from tests.kit.render import TEMPLATE, git


@pytest.fixture(scope="module")
def dev() -> ModuleType:
    path = TEMPLATE / "template" / "tools" / "dev.py"
    spec = importlib.util.spec_from_file_location("dev", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- dev.py ---------------------------------------------------------------------------------------


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout and a git worktree of it."""
    main, worktree = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git(main, "init", "--quiet", "-b", "main")
    git(main, "commit", "--quiet", "--allow-empty", "-m", "x")
    git(main, "worktree", "add", "--quiet", str(worktree))
    return main.resolve(), worktree.resolve()


def test_a_worktree_mounts_its_main_checkouts_git_dir(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, checkout: tuple[Path, Path]
) -> None:
    main, worktree = checkout
    monkeypatch.setattr(dev, "ROOT", main)
    assert dev.git_common_dir() == main / ".git"
    monkeypatch.setattr(dev, "ROOT", worktree)
    assert dev.git_common_dir() == main / ".git"


def test_each_checkout_is_its_own_compose_project(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Same basename, different paths: different projects (the isolation bug S1a fixed)."""
    names = set()
    for parent in ("a", "b"):
        monkeypatch.setattr(dev, "ROOT", tmp_path / parent / "My.App")
        names.add(dev.project_name())
    assert len(names) == 2
    assert all(re.fullmatch(r"myapp-[0-9a-f]{8}", name) for name in names)


def test_the_config_hash_covers_what_the_dev_container_is_built_from(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for path in (".devcontainer/Dockerfile", "compose.yaml", "README.md", "db/services.yaml"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("v1\n")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    before = dev.config_hash()
    (tmp_path / "README.md").write_text("v2\n")
    assert dev.config_hash() == before, "a change the image doesn't see"
    for path in (".devcontainer/Dockerfile", "compose.yaml", "db/services.yaml"):
        (tmp_path / path).write_text("v2\n")
        assert dev.config_hash() != before, path
        before = dev.config_hash()


class FakeDocker:
    """Stands in for docker: `ps` finds the dev container ``labels`` (None: none)."""

    def __init__(self, labels: dict[str, str] | None) -> None:
        self.labels = labels
        self.ran: list[list[str]] = []

    def capture(self, *argv: str) -> str:
        if argv[:2] == ("docker", "ps"):
            return "" if self.labels is None else "c1"
        if argv[:2] == ("docker", "inspect"):
            return json.dumps([{"Config": {"Labels": self.labels, "Image": "vsc-x-uid"}}])
        return ""

    def run(self, argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.mark.parametrize(
    ("labels", "recreated"),
    [
        (None, False),
        ({"config_hash": "fresh", "devcontainer.local_folder": "/x"}, False),
        ({"config_hash": "stale", "devcontainer.local_folder": "/x"}, True),
        ({"config_hash": "fresh"}, True),  # started by `docker compose up`: no CLI labels
    ],
    ids=["no-container", "fresh", "stale", "not-the-clis"],
)
def test_env_writes_the_project_and_recreates_a_stale_dev_container(
    dev: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    labels: dict[str, str] | None,
    recreated: bool,
) -> None:
    docker = FakeDocker(labels)
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path / ".git")
    monkeypatch.setattr(dev, "capture", docker.capture)
    monkeypatch.setattr(dev.subprocess, "run", docker.run)
    dev.env()
    written = dict(line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines())
    assert written == {
        "COMPOSE_PROJECT_NAME": dev.project_name(),
        "CONFIG_HASH": "fresh",
        "DEV_WORKSPACE": str(tmp_path),
        "DEV_GIT_COMMON": str(tmp_path / ".git"),
    }
    down = [*dev.compose("down", "--remove-orphans")]
    assert (down in docker.ran) is recreated


@pytest.mark.parametrize(
    ("available", "expected"),
    [({"devcontainer", "npx"}, ["devcontainer"]), ({"npx"}, ["npx", "--yes"])],
)
def test_cli_prefers_an_installed_devcontainer_cli(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, available: set[str], expected: list[str]
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda name: name if name in available else None)
    assert dev.cli()[: len(expected)] == expected


def test_cli_without_node_says_what_is_missing(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda _name: None)
    with pytest.raises(dev.DevError, match="devcontainer CLI or npx"):
        dev.cli()


def test_clean_takes_the_project_down_with_its_volumes_and_images(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """compose down -v --rmi local, then the CLI's images and the checkout-labelled ones (by id)."""
    docker = FakeDocker({"config_hash": "fresh", "devcontainer.local_folder": "/x"})
    present = {"vsc-x-uid", "vsc-x", "f573dc067d97"}  # the last: the smoke image, by id

    def capture(*argv: str) -> str:
        if argv[:2] == ("docker", "images"):
            return "f573dc067d97"
        return docker.capture(*argv)

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(argv, 0 if argv[3] in present else 1, "", "")
        return docker.run(argv, **kwargs)

    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev.subprocess, "run", run)
    dev.clean()
    assert dev.compose("down", "--volumes", "--rmi", "local", "--remove-orphans") in docker.ran
    removed = {argv[-1] for argv in docker.ran if argv[:3] == ["docker", "image", "rm"]}
    assert removed == present
    assert not [argv for argv in docker.ran if argv[:2] == ["docker", "volume"]]


def test_inside_the_devcontainer_commands_run_directly(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IN_DEVCONTAINER", "1")
    monkeypatch.setattr(
        dev, "up", lambda: pytest.fail("must not start a container from inside one")
    )
    assert dev.run(["true"]) == 0
    assert dev.run(["false"]) == 1


def test_dk_on_the_host_runs_the_dev_images_pin(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """OD-9: `make repo-check` runs dk through uvx at the commit the dev image installs."""
    sha = "fe27dc249536073a11334f24af8bb768376c8b39"
    dockerfile = tmp_path / ".devcontainer" / "Dockerfile"
    dockerfile.parent.mkdir()
    dockerfile.write_text(f"FROM x\n# renovate: ...\nARG DEVKIT_CORE_REF={sha}\n")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev.shutil, "which", lambda name: f"/usr/bin/{name}")
    ran: list[list[str]] = []
    monkeypatch.setattr(dev.os, "execvp", lambda _file, argv: ran.append(argv))
    dev.main(["dk", "repo", "check"])
    source = f"git+https://github.com/Richard-Lynch/devkit-core@{sha}"
    assert ran == [["uvx", "--from", source, "--python", "3.14", "dk", "repo", "check"]]
    dockerfile.write_text("FROM x\nARG DEVKIT_CORE_REF=v0.1.0\n")  # a tag is not a pin
    with pytest.raises(dev.DevError, match="DEVKIT_CORE_REF"):
        dev.devkit_ref()
