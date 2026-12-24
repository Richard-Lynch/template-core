"""L14 in a generated repo: `make template-why` says whose a path is, `make friction` reports it.

The repo is rendered from a released (tagged) template repo, so dk can render the template at its
`_commit` for headerless owned files. `make friction` is a host target that runs `dk` through
tools/dev.py's uvx at the dev image's pin; a fake `uvx` on PATH runs this environment's dk instead,
offline, and `--no-search` keeps the dry run off GitHub.
"""

import contextlib
import os
import re
import stat
from collections.abc import Generator
from pathlib import Path

import pytest

from tests.kit.gate import clean_env, make
from tests.kit.render import TEMPLATE, TemplateRepo, commit, git, render

PACKAGE = "demo_proj"
DRAFT = """# make lint fails on a fresh app

## What happened
make lint: ruff-check failed on python/ruff.base.toml

## Expected
a fresh app passes make lint

## Workaround
none

## Paths
python/ruff.base.toml
"""


# A fake token in origin's URL, which the friction body must never carry.
SECRET = "not-a-real-token"  # ruff: ignore[hardcoded-password-string] a fake one the test plants


def fake_uvx(tmp_path: Path) -> dict[str, str]:
    """An environment whose `uvx --from <pin> --python 3.14 dk ...` runs this environment's dk."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uvx = bin_dir / "uvx"
    uvx.write_text('#!/bin/sh\nwhile [ "$1" != dk ]; do shift; done\nshift\nexec dk "$@"\n')
    uvx.chmod(uvx.stat().st_mode | stat.S_IEXEC)
    # dev.py runs only a pin proven to be devkit-core's: this home remembers it, so no network.
    dockerfile = (TEMPLATE / "template" / ".devcontainer" / "Dockerfile").read_text()
    pin = re.search(r"packageName=(\S+) version=(\S+)\nARG DEVKIT_CORE_REF=(\S+)", dockerfile)
    assert pin is not None
    proven = tmp_path / "home" / ".cache" / "template-core" / "devkit-verified"
    proven.parent.mkdir(parents=True)
    proven.write_text(" ".join(pin.groups()) + "\n")
    return clean_env() | {
        "HOME": str(tmp_path / "home"),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "IN_DEVCONTAINER": "1",
    }


@pytest.fixture(scope="module")
def app(released: TemplateRepo, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(
        tmp_path_factory.mktemp("app") / "demo-proj", template=released.path, vcs_ref="v1.0.0"
    )
    notes = out / "python" / "src" / PACKAGE / "modules" / "notes"
    notes.mkdir(parents=True)
    (notes / "x.py").write_text('"""Project code."""\n')
    commit(out, "rendered")
    return out


@contextlib.contextmanager
def from_github(app: Path, owner: str) -> Generator[None]:
    """The app as a real one is: rendered from ``owner``'s template-core on GitHub, not from a
    directory. dk v0.10.0 files friction in the template-core that `_src_path` names, and refuses
    any other source."""
    answers = app / ".copier-answers.yml"
    before = answers.read_text()
    (local,) = re.findall(r"^_src_path: .*$", before, re.MULTILINE)
    answers.write_text(before.replace(local, f"_src_path: gh:{owner}/template-core"))
    try:
        yield
    finally:
        answers.write_text(before)


@pytest.mark.parametrize(
    ("path", "owner", "layer"),
    [
        ("Makefile", "owned", "core"),
        ("README.md", "seeded", "core"),
        (f"python/src/{PACKAGE}/modules/hello/module.py", "example", "python"),
        (f"python/src/{PACKAGE}/modules/notes/x.py", "project", "python"),
        (".devcontainer/devcontainer-lock.json", "owned", "core"),  # headerless: dk renders it
    ],
)
def test_template_why_says_whose_a_path_is(app: Path, path: str, owner: str, layer: str) -> None:
    output = make(app, "template-why", f"FILE={path}")
    assert f"owner: {owner}" in output, output
    assert f"layer: {layer}" in output, output


def test_friction_dry_run_files_the_draft_with_the_repos_facts(app: Path, tmp_path: Path) -> None:
    draft = app / "logs" / "friction-lint.md"
    draft.write_text(DRAFT)
    argv = ("friction", f"FILE={draft}", "ARGS=--dry-run --no-search")
    env = fake_uvx(tmp_path)
    with from_github(app, "acme"):
        output = make(app, *argv, env=env)
    # In the template-core the repo came from, whoever owns it (dk v0.10.0).
    assert "would create 'make lint fails on a fresh app' in acme/template-core " in output
    assert "v1.0.0" in output  # the template version
    assert "python/ruff.base.toml" in output
    assert "owned" in output  # the path's template-why block
    # Rendered from a directory, as here, there is no template-core to file it in: refused.
    with pytest.raises(AssertionError, match="_src_path is not template-core on GitHub") as refused:
        make(app, *argv, env=env)  # it asserts the exit status
    assert "would create" not in str(refused.value)


def test_friction_never_puts_the_remotes_credentials_in_the_issue(
    app: Path, tmp_path: Path
) -> None:
    """dk v0.5.1: the body names the repo as owner/repo, never origin's URL (with its token)."""
    git(app, "remote", "add", "origin", f"https://x-access-token:{SECRET}@github.com/acme/demo.git")
    try:
        draft = app / "logs" / "friction-secret.md"
        draft.write_text(DRAFT)
        argv = ("friction", f"FILE={draft}", "ARGS=--dry-run --no-search")
        with from_github(app, "acme"):
            output = make(app, *argv, env=fake_uvx(tmp_path))
    finally:
        git(app, "remote", "remove", "origin")
    assert SECRET not in output
    assert "- repo: acme/demo" in [line.strip() for line in output.splitlines()]
