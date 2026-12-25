"""What `make ansible-build` packs: the files git tracks, and nothing else of the checkout.

https://github.com/Richard-Lynch/template-core/issues/410. No docker, no network: a pretend
`ansible-galaxy` packs the directory it is given (tests/test_e2e.py::test_ansible has the real one).
"""

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from tests.kit.render import commit, git, render

GALAXY = f"""#!{sys.executable}
import pathlib, sys, tarfile
if sys.argv[1:3] == ["collection", "build"]:
    dist = pathlib.Path(sys.argv[sys.argv.index("--output-path") + 1])
    dist.mkdir()
    with tarfile.open(dist / "richard_lynch-demo_proj-0.1.0.tar.gz", "w:gz") as tarball:
        tarball.add(".")
"""
# dummies of what a checkout collects: git ignores some of them and has never heard of the others
LOCAL = (
    ".env", ".headless.env", ".envrc", ".claude/settings.local.json", ".vault_pass",
    "id_ed25519", "server.pem", "logs/run.log", "data/dump.sql", ".cache/credentials.json",
    ".ansible/galaxy_token", "notes.txt", "roles/hello/files/token.json",
    "roles/new/tasks/main.yml",
)  # fmt: skip


def build(repo: Path, root: Path, scratch: Path) -> subprocess.CompletedProcess[str]:
    program = scratch / "bin" / "ansible-galaxy"
    program.parent.mkdir(exist_ok=True)
    program.write_text(GALAXY)
    program.chmod(0o755)
    env = os.environ | {
        "PATH": f"{program.parent}:{os.environ['PATH']}",
        "ANSIBLE_WORKSPACE": str(scratch / "workspace"),
    }
    argv = [sys.executable, str(repo / "ansible" / "collection.py"), str(root), "build"]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)


def packed(repo: Path) -> set[str]:
    with tarfile.open(
        repo / "ansible" / "dist" / "richard_lynch-demo_proj-0.1.0.tar.gz"
    ) as tarball:
        return {member.name.removeprefix("./") for member in tarball if member.isfile()}


@pytest.fixture(params=["ansible", "."])
def collection(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Path, Path]:
    """A generated repo, and its collection's directory: ansible/, or the repo's root."""
    repo = render(tmp_path / "repo", stacks=["ansible"])
    if request.param == ".":
        for name in ("galaxy.yml", "meta", "plugins", "roles", "tests"):
            shutil.move(repo / "ansible" / name, repo / name)
    return repo, repo / request.param


def test_only_tracked_files_are_built(collection: tuple[Path, Path], tmp_path: Path) -> None:
    repo, root = collection
    commit(repo)
    done = build(repo, root, tmp_path)
    assert done.returncode == 0, done.stderr
    clean = packed(repo)
    assert {"galaxy.yml", "meta/runtime.yml", "roles/hello/tasks/main.yml"} <= clean
    for name in LOCAL:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("dummy\n")
    assert build(repo, root, tmp_path).returncode == 0
    assert packed(repo) == clean
    git(repo, "add", "--", str(root / "roles" / "new"))
    assert build(repo, root, tmp_path).returncode == 0
    assert packed(repo) == clean | {"roles/new/tasks/main.yml"}  # staged is tracked


def test_a_collection_git_does_not_track_yet_says_so(
    collection: tuple[Path, Path], tmp_path: Path
) -> None:
    repo, root = collection
    git(repo, "init", "--quiet")
    done = build(repo, root, tmp_path)
    assert done.returncode == 1
    assert "git does not track galaxy.yml: `git add` the collection first" in done.stderr
