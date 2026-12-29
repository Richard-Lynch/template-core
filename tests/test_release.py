"""`make release` (L8): `dk release tag` over template-core's .github/release-rules.json.

dk's own tests cover the command; these check that template-core's rules make it ship what
generated repos receive (`template/`, `copier.yml`) and nothing else, and that a removed template
file needs a major. The changelog fragments (D146) are dk's too, run as the make targets run them.
Real git in a throwaway clone of a throwaway origin; `gh` is a fake on PATH.
"""

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from tests.kit.gate import clean_env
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


def test_a_removal_named_in_the_rules_ships_in_a_minor(checkout: Path) -> None:
    """D212: until v3 a meant removal is named by its path; any other still needs a major."""
    for path in ("template/dropped.txt", "template/kept.txt"):
        (checkout / path).unlink()
    (checkout / "template" / "new.txt").write_text("v2\n")
    rules = json.loads(RULES.read_text())
    rules["template_owned"] = ["template/dropped.txt"]
    (checkout / ".github" / "release-rules.json").write_text(json.dumps(rules))
    publish(checkout, "drop one on purpose and one by accident")
    result = dry_run(checkout, "v1.1.0")
    assert result.returncode != 0
    assert "template/kept.txt" in result.stderr
    assert "template/dropped.txt" not in result.stderr
    (checkout / "template" / "kept.txt").write_text("v1\n")
    publish(checkout, "put the accident back")
    result = dry_run(checkout, "v1.1.0")
    assert result.returncode == 0, result.stdout + result.stderr


def test_no_fragment_makes_a_major_until_v3() -> None:
    """D212. Until then such a change is `added` or `changed`, and says in bold what to do."""
    held = [
        p.name
        for kind in ("breaking", "removed")
        for p in TEMPLATE.glob(f"changelog.d/*.{kind}.md")
    ]
    assert held == []


# Changelog fragments (D146): dk's, with Python at the root. The make targets pass `--layout flat`.
FLAT = ("--layout", "flat")


@pytest.fixture
def fragments(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The clone with template-core's root pyproject, CHANGELOG and changelog.d/, on a feature
    branch."""
    monkeypatch.delenv("CI", raising=False)  # a branch checkout: dk reads no PR from GitHub
    (checkout / "pyproject.toml").write_text('[project]\nname = "t"\nversion = "1.0.0"\n')
    (checkout / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [1.0.0] - 2026-12-01\n\n### Fixed\n\n- Old.\n"
    )
    (checkout / "changelog.d").mkdir()
    shutil.copy2(TEMPLATE / "changelog.d" / "README.md", checkout / "changelog.d" / "README.md")
    publish(checkout, "fragments on")
    git(checkout, "switch", "--quiet", "-c", "feat/worker")
    return checkout


def dk(work: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["dk", *argv], cwd=work, capture_output=True, text=True, check=False)


def test_make_release_asks_for_the_full_run_first() -> None:
    """Before dk, which tags and pushes; tests/test_full_run.py has the refusals."""
    argv = ["make", "--dry-run", "release", "VERSION=v9.9.9"]
    printed = subprocess.run(
        argv, cwd=TEMPLATE, env=clean_env(), capture_output=True, text=True, check=True
    ).stdout
    assert [line.split() for line in printed.splitlines()] == [
        ["python3", "-m", "tools.full_run", "require"],
        ["python3", "tools/dev.py", "dk", "release", "tag", "v9.9.9"],
    ]


def test_the_make_targets_run_dks_fragments_at_the_root() -> None:
    makefile = (TEMPLATE / "Makefile").read_text()
    assert 'dk release fragment --layout flat "$$FRAGMENT_TYPE" "$$FRAGMENT_TEXT"' in makefile
    assert "dk release check-fragments --layout flat" in makefile
    assert 'dk release pr --layout flat --lock "uv lock"' in makefile
    assert re.search(r"^check: lint fragments ", makefile, re.MULTILINE)


def test_a_shipped_change_needs_a_fragment(fragments: Path) -> None:
    (fragments / "tools" / "own.py").write_text("v2\n")
    result = dk(fragments, "release", "check-fragments", *FLAT)
    assert result.returncode == 0, result.stdout + result.stderr
    (fragments / "template" / "kept.txt").write_text("v2\n")
    result = dk(fragments, "release", "check-fragments", *FLAT)
    assert result.returncode != 0
    assert "template/kept.txt" in result.stderr
    result = dk(fragments, "release", "fragment", *FLAT, "fixed", "Kept is v2.")
    assert result.returncode == 0, result.stderr
    assert (fragments / "changelog.d" / "worker.fixed.md").read_text() == "Kept is v2.\n"
    result = dk(fragments, "release", "check-fragments", *FLAT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_make_fragments_needs_a_login_only_when_there_is_something_to_check(
    fragments: Path,
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/321: on a detached HEAD dk asks
    GitHub first, so an untouched checkout of origin/main failed without a login."""
    gh = Path(os.environ["PATH"].split(os.pathsep)[0]) / "gh"
    gh.write_text("#!/bin/sh\necho 'please run: gh auth login' >&2\nexit 4\n")
    git(fragments, "remote", "set-url", "origin", "https://github.com/o/t.git")

    def make_fragments(**more: str) -> tuple[int, str]:
        argv = ["make", "-I", str(TEMPLATE), "-f", str(TEMPLATE / "Makefile"), "fragments"]
        env = clean_env() | {"IN_DEVCONTAINER": "1"} | more
        done = subprocess.run(
            argv, cwd=fragments, env=env, capture_output=True, text=True, check=False
        )
        return done.returncode, done.stdout + done.stderr

    git(fragments, "switch", "--quiet", "--detach", "origin/main")
    code, output = make_fragments()
    assert code == 0, output
    assert "nothing here that isn't on origin/main" in output
    # In CI a missing login fails, whatever is checked out.
    code, output = make_fragments(CI="true")
    assert code != 0
    assert "gh auth login" in output
    # A shipped change is not let through: not in the tree of that checkout, not on a branch. Nor is
    # a new file where git is set not to show them.
    git(fragments, "config", "status.showUntrackedFiles", "no")
    (fragments / "template" / "new.txt").write_text("v2\n")
    assert make_fragments()[0] != 0
    git(fragments, "switch", "--quiet", "feat/worker")
    git(fragments, "add", "-A")
    git(fragments, "commit", "--quiet", "-m", "a shipped change, no fragment")
    code, output = make_fragments()
    assert code != 0
    assert "add one (`dk release fragment TYPE TEXT`)" in output
    # Nor in CI, on the merge commit of its pull request, when GitHub can't be asked.
    git(fragments, "switch", "--quiet", "--detach", "origin/main")
    git(fragments, "merge", "--quiet", "--no-ff", "--no-edit", "feat/worker")
    code, output = make_fragments(CI="true")
    assert code != 0
    assert "gh auth login" in output


def test_a_feature_pr_may_not_bump_the_version(fragments: Path) -> None:
    path = fragments / "pyproject.toml"
    path.write_text(path.read_text().replace('"1.0.0"', '"1.0.1"'))
    result = dk(fragments, "release", "check-fragments", *FLAT)
    assert result.returncode != 0
    assert "[project].version changed" in result.stderr


def test_the_release_pr_collects_the_fragments_at_the_root(fragments: Path) -> None:
    (fragments / "template" / "kept.txt").write_text("v2\n")
    dk(fragments, "release", "fragment", *FLAT, "added", "A new option.")
    git(fragments, "add", "-A")
    git(fragments, "commit", "--quiet", "-m", "feat: kept (#7)")
    result = dk(fragments, "release", "prepare", *FLAT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'version = "1.1.0"' in (fragments / "pyproject.toml").read_text()
    changelog = (fragments / "CHANGELOG.md").read_text()
    assert "## [1.1.0] - " in changelog
    assert "- A new option. (#7)" in changelog
    assert sorted(p.name for p in (fragments / "changelog.d").iterdir()) == ["README.md"]
