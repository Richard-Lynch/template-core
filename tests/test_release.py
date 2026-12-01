"""`make release` (L8, tools/release.py): tags only a green, clean main, with a big enough bump."""

import json
import os
import stat
from pathlib import Path

import pytest

from tests.kit.render import git
from tools import release

GREEN = '[{"name": "ci", "status": "completed", "conclusion": "success"}]'
RED = '[{"name": "ci", "status": "completed", "conclusion": "failure"}]'


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A clone of a template repo released as v1.0.0, one shipped change ahead; CI green."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / "template").mkdir()
    (work / "template" / "kept.txt").write_text("v1\n")
    (work / "template" / "dropped.txt").write_text("v1\n")
    (work / "copier.yml").write_text("_subdirectory: template\n")
    publish(work, "v1")
    git(work, "tag", "v1.0.0")
    git(work, "push", "--quiet", "origin", "v1.0.0")
    (work / "template" / "kept.txt").write_text("v2\n")
    publish(work, "change")
    monkeypatch.setattr(release, "ROOT", work)
    fake_gh(tmp_path, monkeypatch, GREEN)
    return work


def publish(work: Path, message: str) -> None:
    git(work, "add", "-A")
    git(work, "commit", "--quiet", "-m", message)
    git(work, "push", "--quiet", "origin", "main")


# A friction issue closed long ago (before any tag) and one closed after every tag in a test.
FRICTION = json.dumps(
    [
        {"number": 7, "closedAt": "2000-01-01T00:00:00Z"},
        {"number": 9, "closedAt": "2999-01-01T00:00:00Z"},
    ]
)


def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runs: str) -> None:
    """`gh run list` answers ``runs``, `gh issue list` FRICTION; `gh issue comment` is logged."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    log = tmp_path / "gh.log"
    gh.write_text(
        "#!/bin/sh\n"
        'case "$1 $2" in\n'
        f"  'run list') echo '{runs}' ;;\n"
        f"  'issue list') echo '{FRICTION}' ;;\n"
        f'  *) echo "$@" >> {log} ;;\n'
        "esac\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


def remote_tags(work: Path) -> set[str]:
    refs = git(work, "ls-remote", "--tags", "--refs", "origin").split()[1::2]
    return {ref.removeprefix("refs/tags/") for ref in refs}


def test_release_tags_a_green_main_and_pushes_the_tag(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert release.main(["v1.1.0", "--dry-run"]) == 0
    assert "M template/kept.txt" in capsys.readouterr().out
    assert remote_tags(checkout) == {"v1.0.0"}  # a dry run tags nothing
    assert not (checkout.parent / "gh.log").exists()
    assert release.main(["v1.1.0"]) == 0
    assert remote_tags(checkout) == {"v1.0.0", "v1.1.0"}
    # L15: the friction issue closed since v1.0.0 hears which release fixed it; the older one not.
    (comment,) = (checkout.parent / "gh.log").read_text().splitlines()
    assert comment.startswith("issue comment 9 --repo Richard-Lynch/template-core --body Fixed in")


def test_removing_a_template_file_needs_a_major(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (checkout / "template" / "dropped.txt").unlink()
    publish(checkout, "drop a file")
    assert release.main(["v1.1.0"]) == 1
    assert "needs a major" in capsys.readouterr().err
    assert release.main(["v2.0.0"]) == 0


@pytest.mark.parametrize(
    ("version", "why"),
    [("1.1.0", "not vX.Y.Z"), ("v1.0.0", "not newer"), ("v0.9.0", "not newer")],
)
def test_a_bad_version_is_refused(
    checkout: Path, capsys: pytest.CaptureFixture[str], version: str, why: str
) -> None:
    assert release.main([version]) == 1
    assert why in capsys.readouterr().err
    assert remote_tags(checkout) == {"v1.0.0"}


@pytest.mark.parametrize("state", ["dirty", "branch", "unpushed", "red", "nothing-shipped"])
def test_refuses_unless_main_is_clean_pushed_green_and_shipping(
    checkout: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    state: str,
) -> None:
    if state == "dirty":
        (checkout / "template" / "kept.txt").write_text("edited\n")
    elif state == "branch":
        git(checkout, "switch", "--quiet", "--create", "topic")
    elif state == "unpushed":
        (checkout / "template" / "kept.txt").write_text("v3\n")
        git(checkout, "commit", "--quiet", "-am", "local")
    elif state == "red":
        fake_gh(tmp_path, monkeypatch, RED)
    else:
        git(checkout, "tag", "v1.0.1")
    assert release.main(["v1.2.0"]) == 1
    assert capsys.readouterr().err.startswith("release: ")
    assert "v1.2.0" not in remote_tags(checkout)
