"""`make fleet-status`, `make fleet-pins`, `make fleet-clean` (F2-F9, tools/fleet.py)."""

import base64
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.kit.render import git
from tools import fleet

Answer = tuple[int, str] | str
Fake = Callable[[list[str]], subprocess.CompletedProcess[str]]

FLEET = """
[[repo]]
name = "template-core"
role = "template"

[[repo]]
name = "app-behind"
role = "generated"

[[repo]]
name = "app-current"
role = "generated"

[[repo]]
name = "app-adopting"
role = "generated"
"""
SOURCE = "_src_path: gh:Richard-Lynch/template-core\n"
NOT_FOUND = (1, "gh: Not Found (HTTP 404)")
VOLUMES = "docker volume ls --quiet --filter label=com.docker.compose.project"


def fake(answers: dict[str, Answer], log: list[list[str]] | None = None) -> Fake:
    """Answer a command by the first key that is a prefix of its argv (joined by spaces)."""

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if log is not None:
            log.append(argv)
        line = " ".join(argv)
        for prefix, answer in answers.items():
            if line.startswith(prefix):
                code, text = answer if isinstance(answer, tuple) else (0, answer)
                stdout, stderr = ("", text) if code else (text, "")
                return subprocess.CompletedProcess(argv, code, stdout, stderr)
        msg = f"unexpected command: {line}"
        raise AssertionError(msg)

    return run


def encoded(text: str) -> str:
    return json.dumps({"content": base64.b64encode(text.encode()).decode()})


def runs(status: str, conclusion: str) -> str:
    return json.dumps([{"status": status, "conclusion": conclusion, "workflowName": "ci"}])


def test_every_fleet_repo_has_a_role() -> None:
    repos = fleet.load(fleet.FLEET)
    assert repos
    assert {r.role for r in repos} <= set(fleet.ROLES)
    assert [r.role for r in repos].count("template") == 1
    names = [r.name for r in repos]
    assert len(names) == len(set(names))


def test_status_says_who_is_behind_the_newest_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "fleet.toml").write_text(FLEET)
    monkeypatch.setattr(fleet, "FLEET", tmp_path / "fleet.toml")
    contents = "gh api repos/Richard-Lynch/{}/contents/.copier-answers.yml"
    answers: dict[str, Answer] = {
        "gh api repos/Richard-Lynch/template-core/tags": "v2.0.0\nv2.1.0\nv10.0.0\nlatest\n",
        "gh run list -R Richard-Lynch/template-core": runs("completed", "failure"),
        "gh run list -R Richard-Lynch/app-adopting": runs("in_progress", ""),
        "gh run list": runs("completed", "success"),
        "gh pr list -R Richard-Lynch/app-behind": '[{"number": 1, "title": "a"}, {"number": 2}]',
        "gh pr list": "[]",
        contents.format("app-behind"): encoded(f"_commit: v2.0.0\n{SOURCE}"),
        contents.format("app-current"): encoded(f"_commit: 'v10.0.0'\n{SOURCE}"),
        contents.format("app-adopting"): NOT_FOUND,
    }
    monkeypatch.setattr(fleet, "run", fake(answers))
    assert fleet.main(["status"]) == 0
    lines = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()}
    assert lines["newest"] == "newest template-core: v10.0.0"
    assert "main red" in lines["template-core"]
    assert "nightly red" in lines["template-core"]
    assert "nightly" not in lines["app-current"]
    assert "behind: v2.0.0 -> v10.0.0" in lines["app-behind"]
    assert "renovate 2" in lines["app-behind"]
    assert lines["app-current"].endswith("current")
    assert "main running" in lines["app-adopting"]
    assert lines["app-adopting"].endswith("not on the template")
    assert fleet.main(["status", "--strict"]) == 1

    # Only current, green repos: --strict passes; a gh failure is reported on its own line.
    answers["gh run list -R Richard-Lynch/template-core"] = runs("completed", "success")
    answers[contents.format("app-behind")] = encoded(f"_commit: v10.0.0\n{SOURCE}")
    assert fleet.main(["status", "--strict"]) == 0
    answers["gh pr list -R Richard-Lynch/app-behind"] = (1, "HTTP 502")
    assert fleet.main(["status", "--strict"]) == 1
    assert "app-behind" in capsys.readouterr().out.split("error: gh pr list")[0].splitlines()[-1]
    # Another template's answers are not template-core's.
    assert fleet.on_template("_commit: v1.0.0\n_src_path: gh:someone/else\n") is None


WORKFLOW = """\
name: ci
on: push
jobs:
  python:
    uses: Richard-Lynch/workflows-python/.github/workflows/ci.yml@v3
  web:
    uses: "Richard-Lynch/workflows-web/.github/workflows/ci.yml@v3.1.0"
  steps:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: Richard-Lynch/devkit-core@main  # floats
      - uses: Richard-Lynch/devkit-core@0123456789abcdef0123456789abcdef01234567
"""


def test_pins_flags_floating_refs_to_own_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fleet.floating(WORKFLOW) == [
        (5, "Richard-Lynch/workflows-python/.github/workflows/ci.yml@v3"),
        (12, "Richard-Lynch/devkit-core@main"),
    ]
    # A floating call of the organisation's copy is one too, and a row can name its owner.
    moved = (
        "jobs:\n  ci:\n    uses: code-is-magic/workflows-python/.github/workflows/python.yml@main\n"
    )
    assert fleet.floating(moved) == [
        (3, "code-is-magic/workflows-python/.github/workflows/python.yml@main")
    ]
    assert fleet.floating(moved.replace("@main", "@v4.0.1")) == []
    assert fleet.floating(moved.replace("code-is-magic", "someone-else")) == []
    (tmp_path / "moved.toml").write_text(
        '[[repo]]\nname = "app-moved"\nrole = "generated"\nowner = "code-is-magic"\n'
    )
    assert [r.slug for r in fleet.load(tmp_path / "moved.toml")] == ["code-is-magic/app-moved"]
    (tmp_path / "fleet.toml").write_text(FLEET)
    monkeypatch.setattr(fleet, "FLEET", tmp_path / "fleet.toml")
    listing = json.dumps(
        [
            {"path": ".github/workflows/ci.yml", "type": "file"},
            {"path": ".github/workflows/sub", "type": "dir"},
        ]
    )
    answers: dict[str, Answer] = {
        "gh api repos/Richard-Lynch/app-behind/contents/.github/workflows/ci.yml": encoded(
            WORKFLOW
        ),
        "gh api repos/Richard-Lynch/app-behind/contents/.github/workflows": listing,
        "gh api": NOT_FOUND,  # the other repos have no workflows
    }
    monkeypatch.setattr(fleet, "run", fake(answers))
    assert fleet.main(["pins"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        (
            "app-behind:.github/workflows/ci.yml:5: uses "
            "Richard-Lynch/workflows-python/.github/workflows/ci.yml@v3"
        ),
        "app-behind:.github/workflows/ci.yml:12: uses Richard-Lynch/devkit-core@main",
    ]
    answers["gh api repos/Richard-Lynch/app-behind/contents/.github/workflows"] = "[]"
    assert fleet.main(["pins"]) == 0
    assert capsys.readouterr().out.startswith("✓")


def commit(work: Path, name: str) -> None:
    (work / name).write_text(f"{name}\n")
    git(work, "add", name)
    git(work, "commit", "--quiet", "-m", name)


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """root/template-core with a branch of every kind; root/template-core-gone is gone.

    - `merged`: merged into main by a merge commit; `squashed`: squash-merged (no PR known);
      `pr-merged`: its PR merged at its tip (gh says so), though git can't tell
    - `fresh`: no commits of its own (its tip is on main's first-parent line): never "merged"
    - `unmerged`: one commit ahead
    - worktrees, all on merged branches: wt-done (clean), wt-wip (an untracked file), wt-busy (a
      process works in it)
    """
    root = tmp_path / "root"
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    work = root / "template-core"
    git(tmp_path, "clone", "--quiet", str(origin), str(work))
    commit(work, "init")
    git(work, "push", "--quiet", "origin", "main")
    git(work, "branch", "fresh", "main")
    for branch in ("merged", "unmerged", "squashed", "pr-merged"):
        git(work, "switch", "--quiet", "--create", branch, "main")
        commit(work, branch)
    git(work, "switch", "--quiet", "main")
    for branch in ("done", "wip", "busy"):
        git(work, "worktree", "add", "--quiet", "-b", branch, str(root / f"wt-{branch}"), "main")
        commit(root / f"wt-{branch}", branch)
    for branch in ("merged", "done", "wip", "busy"):
        git(work, "merge", "--quiet", "--no-ff", "-m", f"merge {branch}", branch)
    git(work, "merge", "--quiet", "--squash", "squashed")
    git(work, "commit", "--quiet", "-m", "squashed (#5)")
    git(work, "push", "--quiet", "origin", "main")
    (root / "wt-wip" / "notes.txt").write_text("not committed\n")
    (tmp_path / "fleet.toml").write_text('[[repo]]\nname = "template-core"\nrole = "template"\n')
    return root


def test_clean_reports_merged_branches_and_orphaned_containers(
    tmp_path: Path,
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = checkout
    work = root / "template-core"
    monkeypatch.setattr(fleet, "FLEET", tmp_path / "fleet.toml")
    pr_tip = git(work, "rev-parse", "pr-merged").strip()
    prs = json.dumps([{"number": 7, "headRefName": "pr-merged", "headRefOid": pr_tip}])
    ps = "\n".join(
        [
            f"c1\tlive\t{root / 'template-core'}\ttemplate-core\trunning",
            f"c2\torphan\t{root / 'template-core-gone'}\ttemplate-core-gone\texited",
            f"c3\tother\t{root / 'app-gone'}\tapp-gone\trunning",  # another session's: kept
        ]
    )
    log: list[list[str]] = []
    others = fake(
        {
            "docker ps": ps,
            f"{VOLUMES}=template-core-gone": "template-core-gone_data\n",
            "docker rm": "",
            "docker volume rm": "",
            "gh pr list": prs,
            "lsof": f"p1\nn{root / 'wt-busy'}/sub\np2\nn/elsewhere\n",
        },
        log,
    )
    real = fleet.run
    monkeypatch.setattr(fleet, "run", lambda argv: real(argv) if argv[0] == "git" else others(argv))

    # Everything here was just made: by default (24h) no worktree is old enough to go.
    assert fleet.main(["clean", "--root", str(root)]) == 0
    assert f"{root / 'wt-done'} (done): touched in the last 24h" in capsys.readouterr().out

    assert fleet.main(["clean", "--hours", "0", "--root", str(root)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "left alone:",
        f"  template-core: worktree {root / 'wt-busy'} (busy): a process is working in it",
        f"  template-core: worktree {root / 'wt-wip'} (wip): it has changes (or untracked files)",
        f"  docker: container other ({root / 'app-gone'} is gone): running",
        "would remove (ARGS=--apply removes it):",
        "template-core",
        f"  worktree {root / 'wt-done'} (done: merged)",
        "  branch done (merged)",
        "  branch merged (merged)",
        f"  branch pr-merged (PR #7 merged at {pr_tip[:7]})",
        "  branch squashed (every commit is in main (squash or rebase))",
        "docker",
        f"  container orphan ({root / 'template-core-gone'} is gone)",
        "  volume template-core-gone_data",
    ]
    assert not [
        argv
        for argv in log
        if argv[:2] in (["docker", "rm"], ["docker", "volume"]) and argv[2] != "ls"
    ]

    assert fleet.main(["clean", "--apply", "--hours", "0", "--root", str(root)]) == 0
    assert "removing:" in capsys.readouterr().out
    branches = set(git(work, "branch", "--format=%(refname:short)").split())
    assert branches == {"main", "fresh", "unmerged", "wip", "busy"}
    assert not (root / "wt-done").exists()
    assert (root / "wt-wip" / "notes.txt").exists()
    assert (root / "wt-busy").exists()
    assert ["docker", "rm", "c2"] in log
    assert ["docker", "volume", "rm", "template-core-gone_data"] in log
    assert not [argv for argv in log if {"c1", "c3"} & set(argv)]
