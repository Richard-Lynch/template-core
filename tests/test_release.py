"""`make release` (L8): `dk release tag` over template-core's .github/release-rules.json.

dk's own tests cover the command; these check that template-core's rules make it ship what
generated repos receive (`template/`, `copier.yml`) and nothing else, and that a removed template
file needs a major. Real git in a throwaway clone of a throwaway origin; `gh` is a fake on PATH.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tests.kit.render import TEMPLATE, git

RULES = TEMPLATE / ".github" / "release-rules.json"
GREEN = '[{"workflowName": "ci", "status": "completed", "conclusion": "success"}]'


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A template-core-shaped clone released as v1.0.0; CI is green on every commit."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / ".github").mkdir()
    shutil.copy2(RULES, work / ".github" / "release-rules.json")
    for path in ("template/kept.txt", "template/dropped.txt", "copier.yml", "tools/own.py"):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text("v1\n")
    publish(work, "v1")
    git(work, "tag", "--annotate", "v1.0.0", "--message", "v1.0.0")
    git(work, "push", "--quiet", "origin", "v1.0.0")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        f"#!/bin/sh\ncase \"$1 $2\" in 'run list') echo '{GREEN}' ;; *) echo '[]' ;; esac\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "t")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "t@example.com")
    return work


def publish(work: Path, message: str) -> None:
    git(work, "add", "-A")
    git(work, "commit", "--quiet", "-m", message)
    git(work, "push", "--quiet", "origin", "main")


def dry_run(work: Path, version: str) -> subprocess.CompletedProcess[str]:
    argv = ["dk", "release", "tag", version, "--dry-run"]
    return subprocess.run(argv, cwd=work, capture_output=True, text=True, check=False)


def test_release_ships_the_template_and_not_template_cores_own_tools(checkout: Path) -> None:
    rules = json.loads(RULES.read_text())
    assert rules["shipped"] == ["template/**", "copier.yml"]
    (checkout / "tools" / "own.py").write_text("v2\n")
    publish(checkout, "a tool change only")
    result = dry_run(checkout, "v1.1.0")
    assert result.returncode != 0
    assert "nothing shipped changed" in result.stdout + result.stderr
    (checkout / "template" / "kept.txt").write_text("v2\n")
    publish(checkout, "a template change")
    result = dry_run(checkout, "v1.1.0")
    assert result.returncode == 0, result.stdout + result.stderr


def test_removing_a_template_file_needs_a_major(checkout: Path) -> None:
    (checkout / "template" / "dropped.txt").unlink()
    publish(checkout, "drop a template file")
    result = dry_run(checkout, "v1.1.0")
    assert result.returncode != 0
    assert "template/dropped.txt" in result.stdout + result.stderr
    result = dry_run(checkout, "v2.0.0")
    assert result.returncode == 0, result.stdout + result.stderr
