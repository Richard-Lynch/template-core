"""L14 in a generated repo: `make template-why` says whose a path is, `make friction` reports it.

The repo is rendered from a released (tagged) template repo, so dk can render the template at its
`_commit` for headerless owned files. `make friction` is a host target that runs `dk` through
tools/dev.py's uvx at the dev image's pin; a fake `uvx` on PATH runs this environment's dk instead,
offline, and `--no-search` keeps the dry run off GitHub.
"""

import os
import stat
from pathlib import Path

import pytest

from tests.kit.gate import make
from tests.kit.render import TemplateRepo, commit, render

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


def test_friction_dry_run_files_the_draft_with_the_repos_facts(
    app: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uvx = bin_dir / "uvx"  # `uvx --from <pin> --python 3.14 dk ...` -> this environment's dk
    uvx.write_text('#!/bin/sh\nwhile [ "$1" != dk ]; do shift; done\nshift\nexec dk "$@"\n')
    uvx.chmod(uvx.stat().st_mode | stat.S_IEXEC)
    draft = app / "logs" / "friction-lint.md"
    draft.write_text(DRAFT)
    env = os.environ | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    output = make(
        app,
        "friction",
        f"FILE={draft}",
        "ARGS=--dry-run --no-search",
        env=env | {"IN_DEVCONTAINER": "1"},
    )
    assert "make lint fails on a fresh app" in output
    assert "v1.0.0" in output  # the template version
    assert "python/ruff.base.toml" in output
    assert "owned" in output  # the path's template-why block
