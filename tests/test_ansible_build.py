"""What `make ansible-build` packs: the files git tracks, and nothing else of the checkout.

https://github.com/Richard-Lynch/template-core/issues/410. No docker, no network: a pretend
`ansible-galaxy` packs the directory it is given (tests/test_e2e.py::test_ansible has the real one).
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from tests.kit.gate import make
from tests.kit.render import commit, git, render

# `ansible-galaxy` as the real one is: files in the directory's order (here backwards, so that the
# order shows), stamped with the clock; `install` unpacks, and every call is written down.
GALAXY = f"""#!{sys.executable}
import hashlib, io, json, os, pathlib, sys, tarfile, time
argv = sys.argv[1:]
with open(os.environ["CALLS"], "a") as calls:
    calls.write(json.dumps([os.getcwd(), *argv]) + chr(10))
def dump(value):
    return json.dumps(value, indent=True, sort_keys=True).encode()
if argv[:2] == ["collection", "build"]:
    dist = pathlib.Path(argv[argv.index("--output-path") + 1])
    dist.mkdir()
    names = sorted((str(p) for p in pathlib.Path(".").rglob("*")), reverse=True)
    def digest(data):
        return hashlib.sha256(data).hexdigest()
    held = [n for n in names if os.path.isfile(n)]
    rows = [dict(name=n, chksum_sha256=digest(open(n, "rb").read())) for n in held]
    files = dump(dict(files=rows, format=1))
    version = os.environ.get("INSTALLS_AS", "0.1.0")
    info = dict(namespace="richard_lynch", name="demo_proj", version=version)
    listed = dict(name="FILES.json", chksum_sha256=digest(files))
    manifest = dump(dict(collection_info=info, file_manifest_file=listed))
    with tarfile.open(dist / "richard_lynch-demo_proj-0.1.0.tar.gz", "w:gz") as tarball:
        for name, data in (("MANIFEST.json", manifest), ("FILES.json", files)):
            member = tarfile.TarInfo(name)
            member.size, member.mtime = len(data), time.time()
            tarball.addfile(member, io.BytesIO(data))
        for name in names:
            tarball.add(name, recursive=False)
elif argv[:2] == ["collection", "install"]:
    with tarfile.open(argv[2]) as tarball:
        there = pathlib.Path(argv[argv.index("-p") + 1]) / "ansible_collections"
        tarball.extractall(there / "richard_lynch" / "demo_proj", filter="data")
"""
MADE = {"MANIFEST.json", "FILES.json"}  # what ansible-galaxy adds
NAME = "richard_lynch-demo_proj-0.1.0.tar.gz"
# dummies of what a checkout collects: git ignores some of them and has never heard of the others
LOCAL = (
    ".env", ".headless.env", ".envrc", ".claude/settings.local.json", ".vault_pass",
    "id_ed25519", "server.pem", "logs/run.log", "data/dump.sql", ".cache/credentials.json",
    ".ansible/galaxy_token", "notes.txt", "roles/hello/files/token.json",
    "roles/new/tasks/main.yml",
)  # fmt: skip


def build(
    repo: Path, root: Path, scratch: Path, *options: str, **more: str
) -> subprocess.CompletedProcess[str]:
    program = scratch / "bin" / "ansible-galaxy"
    program.parent.mkdir(exist_ok=True)
    program.write_text(GALAXY)
    program.chmod(0o755)
    env = (
        os.environ
        | {
            "PATH": f"{program.parent}:{os.environ['PATH']}",
            "ANSIBLE_WORKSPACE": str(scratch / "workspace"),
            "CALLS": str(scratch / "calls"),
        }
        | more
    )
    argv = [sys.executable, str(repo / "ansible" / "collection.py"), str(root), "build", *options]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)


def packed(repo: Path) -> set[str]:
    with tarfile.open(repo / "ansible" / "dist" / NAME) as tarball:
        return {member.name for member in tarball if member.isfile()} - MADE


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


def test_links_are_packed_as_links(collection: tuple[Path, Path], tmp_path: Path) -> None:
    """To a file, a directory and the collection itself, which the tarball has no entry for."""
    repo, root = collection
    links = {"root": ".", "plugins/again": "filter", "roles/hello/README.txt": "../../galaxy.yml"}
    for name, target in links.items():
        (root / name).symlink_to(target)
    commit(repo)
    done = build(repo, root, tmp_path)
    assert done.returncode == 0, done.stderr
    with tarfile.open(repo / "ansible" / "dist" / NAME) as tarball:
        assert {m.name: m.linkname for m in tarball if m.issym()} == links


def test_a_collection_git_does_not_track_yet_says_so(
    collection: tuple[Path, Path], tmp_path: Path
) -> None:
    repo, root = collection
    git(repo, "init", "--quiet")
    done = build(repo, root, tmp_path)
    assert done.returncode == 1
    assert "git does not track galaxy.yml: `git add` the collection first" in done.stderr


def test_the_same_files_build_the_same_bytes(collection: tuple[Path, Path], tmp_path: Path) -> None:
    """A release that is run again finishes what the first run published: other times, another
    umask, the same tarball. Its manifest still names the file list it holds."""
    repo, root = collection
    commit(repo)
    assert build(repo, root, tmp_path).returncode == 0
    dist = repo / "ansible" / "dist"
    first = (dist / NAME).read_bytes()
    for path in root.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            os.utime(path, (1, 1))
            path.chmod(0o775 if path.stat().st_mode & 0o100 else 0o664)
    assert build(repo, root, tmp_path).returncode == 0
    assert (dist / NAME).read_bytes() == first
    with tarfile.open(dist / NAME) as tarball:
        members = tarball.getmembers()
        manifest, files = (tarball.extractfile(name) for name in ("MANIFEST.json", "FILES.json"))
        assert manifest is not None
        assert files is not None
        listed = files.read()
        assert json.load(manifest)["file_manifest_file"]["chksum_sha256"] == (
            hashlib.sha256(listed).hexdigest()
        )
    names = [entry["name"] for entry in json.loads(listed)["files"]]
    assert names == sorted(names)
    assert {(m.mtime, m.uid, m.gid, m.uname, m.gname) for m in members} == {(0, 0, 0, "", "")}
    assert {m.mode for m in members} <= {0o644, 0o755}
    # one line, as `sha256sum --check` and a consumer that takes a single row read it
    line = f"{hashlib.sha256(first).hexdigest()}  {NAME}\n"
    assert (dist / "SHA256SUMS").read_text() == (dist / "sha256").read_text() == line


def test_what_is_built_is_installed_with_no_help(
    collection: tuple[Path, Path], tmp_path: Path
) -> None:
    """From outside the checkout and without Galaxy, so a build works while Galaxy is down."""
    repo, root = collection
    galaxy = root / "galaxy.yml"
    galaxy.write_text(
        galaxy.read_text().replace("dependencies: {}", 'dependencies:\n  community.general: ">=8"')
    )
    commit(repo)
    assert build(repo, root, tmp_path).returncode == 0
    calls = [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]
    assert [call[2] for call in calls] == ["build", "install", "verify"]
    for where, *argv in calls[1:]:
        assert "--offline" in argv
        assert not Path(where).is_relative_to(repo)
    assert "--no-deps" in calls[1]
    assert "--force" in calls[1]  # or the editor's links to the checkout count as installed
    wrong = build(repo, root, tmp_path, INSTALLS_AS="0.2.0")
    assert wrong.returncode == 1
    assert "does not install as richard_lynch.demo_proj 0.1.0" in wrong.stderr


def test_a_release_is_built_from_a_commit(collection: tuple[Path, Path], tmp_path: Path) -> None:
    repo, root = collection
    commit(repo)
    (root / "notes.txt").write_text("not tracked: not built\n")
    assert build(repo, root, tmp_path, "--committed").returncode == 0
    tasks = root / "roles" / "hello" / "tasks" / "main.yml"
    tasks.write_text(tasks.read_text() + "# changed\n")
    git(repo, "add", "--", str(root / "notes.txt"))
    done = build(repo, root, tmp_path, "--committed")
    assert done.returncode == 1
    assert "roles/hello/tasks/main.yml" in done.stderr
    assert "notes.txt" in done.stderr


def at_root(repo: Path) -> None:
    for name in ("galaxy.yml", "meta", "plugins", "roles", "tests"):
        shutil.move(repo / "ansible" / name, repo / name)


def test_a_named_helper_in_tools_is_built(tmp_path: Path) -> None:
    """D213: with galaxy.yml at the root, and only the files that ANSIBLE_INCLUDE names."""
    repo = render(tmp_path / "repo", stacks=["ansible"])
    at_root(repo)
    helpers = {"tools/namespace.py", "tools/callbacks/progress.py"}
    for name in (*helpers, "tools/benchmark.py"):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text("X = 1\n")
    commit(repo)
    assert build(repo, repo, tmp_path).returncode == 0
    without = packed(repo)
    done = build(repo, repo, tmp_path, ANSIBLE_INCLUDE=" ".join(sorted(helpers)))
    assert done.returncode == 0, done.stderr
    assert packed(repo) == without | helpers
    assert not {name for name in without if name.startswith("tools/")}
    with (repo / "project.mk").open("a") as own:  # and project.mk's list reaches the script
        own.write("ANSIBLE_INCLUDE := tools/namespace.py\n")
    said = make(repo, "-s", "--eval", "show:;@echo $$ANSIBLE_INCLUDE", "show")
    assert said.split() == ["tools/namespace.py"]


@pytest.mark.parametrize(
    ("named", "why"),
    [
        ("tools/dev.py", "files of your own in tools/"),
        ("tools/PURPOSE.md", "files of your own in tools/"),
        ("roles/hello/tasks/main.yml", "files of your own in tools/"),
        ("../outside.py", "files of your own in tools/"),
        ("tools/../.env", "git tracks no file of that name"),
        ("tools/callbacks", "git tracks no file of that name"),
        ("tools/callbacks/", "git tracks no file of that name"),
        ("tools/*.py", "git tracks no file of that name"),
        ("tools/local.py", "git tracks no file of that name"),
        ("tools/link.py", "it is a link"),
        ("tools/gone.py", "it is gone"),
    ],
)
def test_an_include_is_a_tracked_file_of_your_own(named: str, why: str, tmp_path: Path) -> None:
    repo = render(tmp_path / "repo", stacks=["ansible"])
    at_root(repo)
    (repo / "tools" / "callbacks").mkdir()
    for name in ("tools/callbacks/progress.py", "tools/gone.py"):
        (repo / name).write_text("X = 1\n")
    (repo / "tools" / "link.py").symlink_to("dev.py")
    commit(repo)
    (repo / "tools" / "gone.py").unlink()
    (repo / "tools" / "local.py").write_text("X = 1\n")
    done = build(repo, repo, tmp_path, ANSIBLE_INCLUDE=named)
    assert done.returncode == 1
    assert f"ANSIBLE_INCLUDE names {named}: " in done.stderr
    assert why in done.stderr


def test_a_check_refuses_an_untracked_include_as_the_build_does(tmp_path: Path) -> None:
    """The checks read new files too, but a named one has to be tracked before any of them runs."""
    repo = render(tmp_path / "repo", stacks=["ansible"])
    at_root(repo)
    commit(repo)
    (repo / "tools" / "local.py").write_text("X = 1\n")
    env = os.environ | {
        "ANSIBLE_INCLUDE": "tools/local.py",
        "ANSIBLE_WORKSPACE": str(tmp_path / "workspace"),
    }
    argv = [sys.executable, str(repo / "ansible" / "collection.py"), str(repo), "lint"]
    done = subprocess.run(argv, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert "git tracks no file of that name" in done.stderr


def test_a_collection_in_ansible_has_nothing_to_include(tmp_path: Path) -> None:
    repo = render(tmp_path / "repo", stacks=["ansible"])
    commit(repo)
    done = build(repo, repo / "ansible", tmp_path, ANSIBLE_INCLUDE="tools/helper.py")
    assert done.returncode == 1
    assert "everything git tracks in ansible/ is built already" in done.stderr


@pytest.mark.parametrize("project", ["automation", "infra/ansible"])
def test_a_collection_at_the_root_packs_nothing_of_the_other_ansible_stack(
    tmp_path: Path, project: str
) -> None:
    """Both stacks, with the collection at the repo's root: the ansible-project stack's files and
    the project it tests are no part of what is built, and the collection's own files are."""
    answers: dict[str, object] = {
        "stacks": ["ansible", "ansible-project"],
        "ansible_project_root": project,
    }
    repo = render(tmp_path / "repo", answers)
    alone = render(tmp_path / "alone", stacks=["ansible"])
    for root in (repo, alone):
        for name in ("galaxy.yml", "meta", "plugins", "roles", "tests"):
            shutil.move(root / "ansible" / name, root / name)
        commit(root)
    assert (repo / project / "site.yml").is_file()
    packs = []
    for root in (repo, alone):
        scratch = tmp_path / f"scratch-{root.name}"
        scratch.mkdir()
        done = build(root, root, scratch)
        assert done.returncode == 0, done.stderr
        packs.append(packed(root))
    assert packs[0] == packs[1]


def test_a_collection_and_a_project_are_never_both_the_root(tmp_path: Path) -> None:
    answers: dict[str, object] = {
        "stacks": ["ansible", "ansible-project"],
        "ansible_project_root": ".",
        "ansible_project_adopt": True,
    }
    repo = render(tmp_path / "repo", answers)
    shutil.copy2(repo / "ansible" / "galaxy.yml", repo / "galaxy.yml")
    commit(repo)
    done = build(repo, repo, tmp_path)
    assert done.returncode != 0
    assert "the repo's root is its Ansible project" in done.stderr
    assert build(repo, repo / "ansible", tmp_path).returncode == 0
