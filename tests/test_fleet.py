"""`make fleet-status`, `make fleet-pins`, `make fleet-clean` (F2-F9, tools/fleet.py)."""

import base64
import json
import os
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.kit.render import git
from tools import fleet, fleet_discovery

Answer = tuple[int, str] | str
Fake = Callable[[list[str]], subprocess.CompletedProcess[str]]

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
        if line == "docker volume ls --quiet --filter name=^uv-shared$":
            return subprocess.CompletedProcess(argv, 0, "", "")
        msg = f"unexpected command: {line}"
        raise AssertionError(msg)

    return run


def encoded(text: str) -> str:
    return json.dumps({"content": base64.b64encode(text.encode()).decode()})


def runs(status: str, conclusion: str) -> str:
    return json.dumps(
        [{"status": status, "conclusion": conclusion, "createdAt": "2026-01-01T00:00:00Z"}]
    )


def night_run(conclusion: str, days: int) -> dict[str, object]:
    return {
        "id": days,
        "status": "completed",
        "conclusion": conclusion,
        "created_at": (datetime.now(UTC) - timedelta(days=days)).isoformat(),
    }


def test_ci_state_combines_runs_on_newest_push() -> None:
    def run(sha: str, status: str, conclusion: str) -> dict[str, object]:
        return {"headSha": sha, "status": status, "conclusion": conclusion}

    assert (
        fleet.ci_state([run("new", "completed", "success"), run("old", "completed", "failure")])
        == "green"
    )
    assert (
        fleet.ci_state([run("new", "completed", "success"), run("new", "completed", "failure")])
        == "red"
    )
    assert (
        fleet.ci_state([run("new", "in_progress", ""), run("new", "completed", "failure")]) == "red"
    )
    assert (
        fleet.ci_state([run("new", "completed", "neutral"), run("new", "queued", "")]) == "running"
    )
    assert fleet.ci_state([run("new", "completed", "skipped")]) == "green"


def test_push_and_nightly_use_distinct_events(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_out(argv: list[str]) -> str:
        calls.append(argv)
        if "actions/runs?" in argv[2]:
            return json.dumps(
                {
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "head_sha": "a" * 40,
                            "head_branch": "main",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ],
                }
            )
        if "/workflows/ci.yml/runs?" in argv[2]:
            rows = [] if "event=workflow_dispatch" in argv[2] else [night_run("failure", 1)]
            return json.dumps({"workflow_runs": rows})
        return "[]"

    monkeypatch.setattr(fleet, "out", fake_out)
    result = fleet.repo_status(fleet.Repo("template-core", "template", tip_oid="a" * 40), None)
    assert (result.ci, result.nightly) == ("green", "red")
    push = next(call for call in calls if "event=push" in " ".join(call))
    nightly = next(call for call in calls if "event=schedule" in call[2])
    assert "head_sha=" + "a" * 40 in push[2]
    assert nightly[2].startswith("repos/code-is-magic/template-core/actions/workflows/ci.yml/runs?")


def discovered(versions: dict[str, str | None]) -> tuple[fleet_discovery.Account, ...]:
    repos = tuple(
        fleet_discovery.Repository(
            name,
            role,
            owner=fleet.OWNER,
            visibility="PUBLIC",
            database_id=i,
            template_version=versions.get(name),
            tip_oid="a" * 40,
        )
        for i, (name, role) in enumerate(
            [
                ("template-core", "template"),
                ("app-behind", "generated"),
                ("app-current", "generated"),
                ("app-adopting", "generated"),
            ],
            1,
        )
    )
    return (fleet_discovery.Account(fleet.OWNER, len(repos), repos, frozenset(range(1, 5))),)


def test_status_says_who_is_behind_the_newest_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    versions: dict[str, str | None] = {"app-behind": "v2.0.0", "app-current": "v10.0.0"}
    monkeypatch.setattr(fleet_discovery, "discover", lambda *args: discovered(versions))
    contents = "gh api repos/Richard-Lynch/{}/contents/.copier-answers.yml"
    answers: dict[str, Answer] = {
        "gh api repos/code-is-magic/template-core/tags": "v2.0.0\nv2.1.0\nv10.0.0\nlatest\n",
        "gh api repos/Richard-Lynch/template-core/actions/runs?": json.dumps(
            {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "head_sha": "a" * 40,
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "failure",
                    }
                ],
            }
        ),
        "gh api repos/Richard-Lynch/app-adopting/actions/runs?": json.dumps(
            {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "head_sha": "a" * 40,
                        "head_branch": "main",
                        "status": "in_progress",
                        "conclusion": None,
                    }
                ],
            }
        ),
        "gh api repos/code-is-magic/template-core/actions/workflows/ci.yml/runs?": json.dumps(
            {"workflow_runs": [night_run("failure", 1)]}
        ),
        "gh api repos/Richard-Lynch/": json.dumps(
            {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "head_sha": "a" * 40,
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ],
            }
        ),
        (
            "gh run list -R Richard-Lynch/template-core --branch main"
            " --workflow ci.yml --event workflow_dispatch"
        ): "[]",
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
    assert "main red" in lines["Richard-Lynch/template-core"]
    assert "nightly red" in lines["Richard-Lynch/template-core"]
    assert "nightly" not in lines["Richard-Lynch/app-current"]
    assert "behind: v2.0.0 -> v10.0.0" in lines["Richard-Lynch/app-behind"]
    assert "renovate 2" in lines["Richard-Lynch/app-behind"]
    assert lines["Richard-Lynch/app-current"].endswith("current")
    assert "main running" in lines["Richard-Lynch/app-adopting"]
    assert "not on the template" not in lines["Richard-Lynch/app-adopting"]
    assert fleet.main(["status", "--strict"]) == 1

    # Only current, green repos: --strict passes; a gh failure is reported on its own line.
    answers["gh api repos/code-is-magic/template-core/actions/workflows/ci.yml/runs?"] = json.dumps(
        {"workflow_runs": [night_run("success", 1)]}
    )
    answers["gh api repos/Richard-Lynch/template-core/actions/runs?"] = answers[
        "gh api repos/Richard-Lynch/"
    ]
    answers["gh api repos/Richard-Lynch/app-adopting/actions/runs?"] = answers[
        "gh api repos/Richard-Lynch/"
    ]
    versions["app-behind"] = "v10.0.0"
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
      - uses: code-is-magic/devkit-core@main  # floats
      - uses: code-is-magic/devkit-core@0123456789abcdef0123456789abcdef01234567
"""


def test_pins_flags_floating_refs_to_own_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fleet.floating(WORKFLOW) == [
        (5, "Richard-Lynch/workflows-python/.github/workflows/ci.yml@v3"),
        (12, "code-is-magic/devkit-core@main"),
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
    monkeypatch.setattr(fleet_discovery, "discover", lambda *args: discovered({}))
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
    assert capsys.readouterr().out.splitlines()[1:] == [
        (
            "Richard-Lynch/app-behind:.github/workflows/ci.yml:5: uses "
            "Richard-Lynch/workflows-python/.github/workflows/ci.yml@v3"
        ),
        "Richard-Lynch/app-behind:.github/workflows/ci.yml:12: uses code-is-magic/devkit-core@main",
    ]
    answers["gh api repos/Richard-Lynch/app-behind/contents/.github/workflows"] = "[]"
    assert fleet.main(["pins"]) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith("✓")


def commit(work: Path, name: str) -> None:
    (work / name).write_text(f"{name}\n")
    git(work, "add", name)
    git(work, "commit", "--quiet", "-m", name)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
    git(work, "merge", "--quiet", "--squash", "pr-merged")
    (work / "pr-merged").write_text("changed during merge\n")
    git(work, "add", "pr-merged")
    git(work, "commit", "--quiet", "-m", "merged PR #7")
    git(work, "push", "--quiet", "origin", "main")
    (root / "wt-wip" / "notes.txt").write_text("not committed\n")
    url = "https://github.com/Richard-Lynch/template-core.git"
    git(work, "remote", "set-url", "origin", url)
    real = fleet.run

    def offline(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git" and "fetch" in argv:
            argv = [*argv[:-2], str(origin), argv[-1]]
        return real(argv)

    monkeypatch.setattr(fleet, "run", offline)
    return root


def test_clean_reports_merged_branches_and_orphaned_containers(
    tmp_path: Path,
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = checkout
    work = root / "template-core"
    monkeypatch.setattr(fleet_discovery, "discover", lambda *args: discovered({}))
    pr_tip = git(work, "rev-parse", "pr-merged").strip()
    prs = json.dumps(
        [
            {
                "number": 7,
                "headRefName": "pr-merged",
                "headRefOid": pr_tip,
                "baseRefName": "main",
                "mergeCommit": {"oid": git(work, "rev-parse", "main").strip()},
            }
        ]
    )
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
        "Richard-Lynch: read 4 repositories, 4 in fleet",
        "left alone:",
        (
            f"  Richard-Lynch/template-core: worktree {root / 'wt-busy'} (busy): "
            "a process is working in it"
        ),
        (
            f"  Richard-Lynch/template-core: worktree {root / 'wt-wip'} (wip): "
            "it has changes (or untracked files)"
        ),
        f"  docker: container other ({root / 'app-gone'} is gone): running",
        "would remove (make fleet-clean-apply removes it):",
        f"  Richard-Lynch/template-core: worktree {root / 'wt-done'} (done: merged)",
        "  Richard-Lynch/template-core: branch done (merged)",
        "  Richard-Lynch/template-core: branch merged (merged)",
        f"  Richard-Lynch/template-core: branch pr-merged (PR #7 merged at {pr_tip[:7]})",
        (
            "  Richard-Lynch/template-core: branch squashed "
            "(every commit is in the default branch (squash or rebase))"
        ),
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


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/Richard-Lynch/template-core.git",
        "HTTPS://GITHUB.COM/richard-lynch/TEMPLATE-CORE",
        "git@github.com:Richard-Lynch/template-core.git",
        "ssh://git@github.com/Richard-Lynch/template-core",
        "https://user:secret-token@github.com/Richard-Lynch/template-core.git",
        "https://x-access-token:ghp%5FMADEUP@github.com/Richard-Lynch/template-core.git",
        "ssh://user%40name@github.com/Richard-Lynch/template-core.git",
        "https://github.com:443/Richard-Lynch/template-core.git/",
        "ssh://git@github.com:22/Richard-Lynch/template-core/",
    ],
)
def test_clean_accepts_github_origins(
    checkout: Path, url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    git(work, "remote", "set-url", "origin", url)
    git(work, "config", "--add", "remote.origin.url", url)
    real = fleet.run
    monkeypatch.setattr(
        fleet,
        "run",
        lambda argv: (
            real(argv)
            if argv[0] == "git"
            else fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)
        ),
    )
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=False, hours=0)
        == 0
    )
    output = capsys.readouterr()
    assert "branch merged (merged)" in output.out
    assert "secret-token" not in output.out + output.err


def test_clean_refuses_wrong_or_missing_origin_before_fetch_and_apply(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    repo = fleet.Repo("template-core", "template")
    git(work, "remote", "set-url", "origin", "https://user:secret-token@github.com/other/repo.git")
    real = fleet.run
    commands: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(argv)
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr()
    assert (
        "expected github.com/Richard-Lynch/template-core, found github.com/other/repo.git"
        in output.out
    )
    assert "secret-token" not in output.out + output.err
    assert "merged" in git(work, "branch", "--format=%(refname:short)").splitlines()
    assert (checkout / "wt-done").exists()
    assert not any("fetch" in argv or argv[0] == "gh" for argv in commands)

    git(
        work, "remote", "set-url", "origin", "backup:git@github.com:Richard-Lynch/template-core.git"
    )
    commands.clear()
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    assert "not a plain GitHub-style URL" in capsys.readouterr().out
    assert not any("fetch" in argv or argv[0] == "gh" for argv in commands)
    assert (checkout / "wt-done").exists()

    git(work, "remote", "remove", "origin")
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    assert (
        "git remote get-url origin failed (exit 2; see: git remote get-url origin)"
        in capsys.readouterr().out
    )

    git(
        work,
        "remote",
        "add",
        "origin",
        "https://example.org/x@github.com/Richard-Lynch/template-core",
    )
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    assert "found an origin that is not a plain GitHub-style URL" in capsys.readouterr().out
    assert (checkout / "wt-done").exists()


def test_clean_plans_only_matching_owner_once(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = fleet.run
    commands: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(argv)
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    matching = fleet.Repo("template-core", "template")
    other = fleet.Repo("template-core", "template", owner="code-is-magic")
    assert fleet.clean([other, matching, matching], checkout, apply_it=False, hours=0) == 0
    output = capsys.readouterr().out
    assert "expected github.com/" not in output
    assert output.count("  Richard-Lynch/template-core: branch merged (merged)") == 1
    assert sum("fetch" in argv for argv in commands) == 1
    assert sum(argv[:3] == ["gh", "pr", "list"] for argv in commands) == 1


@pytest.mark.parametrize("password", ["secret/slash", "secret?query", "secret#fragment"])
def test_clean_reports_unreadable_origin_and_hides_git_errors(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    password: str,
) -> None:
    real = fleet.run
    repo = fleet.Repo("template-core", "template")

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "get-url" in argv:
            return subprocess.CompletedProcess(argv, 2, "", f"https://user:{password}@example.com")
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr()
    assert "git remote get-url origin failed (exit 2; see: git remote get-url origin)" in output.out
    assert password not in output.out + output.err
    assert (checkout / "wt-done").exists()

    def failed_fetch(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "fetch" in argv:
            return subprocess.CompletedProcess(
                argv, 1, "", f"fatal: could not read https://user:{password}@example.com/repo"
            )
        return real(argv) if argv[0] == "git" else run(argv)

    monkeypatch.setattr(fleet, "run", failed_fetch)
    assert fleet.clean([repo], checkout, apply_it=False, hours=0) == 0
    output = capsys.readouterr()
    assert "Richard-Lynch/template-core: error:" in output.err
    assert "fatal: could not read https://example.com/repo" in output.err
    assert password not in output.out + output.err

    with pytest.raises(fleet.CommandError) as error:
        fleet.git(
            checkout / "template-core", "fetch", "https://user:command'secret@example.com/repo"
        )
    assert "https://example.com/repo" in str(error.value)
    assert "command'secret" not in str(error.value)
    assert password not in str(error.value)

    git(
        checkout / "template-core",
        "remote",
        "set-url",
        "origin",
        f"https://user:{password}@example.com/repo",
    )
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr()
    assert "found an origin that is not a plain GitHub-style URL" in output.out
    assert password not in output.out + output.err


@pytest.mark.parametrize(
    "password",
    [
        "secret space",
        "secret\nline",
        "secret/slash",
        "secret?query",
        "secret#fragment",
        "secret'quote",
        "secret@host",
    ],
)
def test_clean_refuses_malformed_password_without_printing_it(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    password: str,
) -> None:
    real = fleet.run
    url = f"https://user:{password}@example.org/wrong/repo"

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "get-url" in argv:
            return subprocess.CompletedProcess(argv, 0, url + "\n", "")
        return real(argv) if argv[0] == "git" else fake({"docker ps": "", "lsof": ""})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=True, hours=0)
        == 0
    )
    output = capsys.readouterr()
    assert (
        "found an origin that is not a plain GitHub-style URL (see: git remote get-url origin)"
        in output.out
    )
    assert password not in output.out + output.err
    assert url not in output.out + output.err


@pytest.mark.parametrize("url", ["", "/local/repo", "file://example.org/repo", "https://host/x\n"])
def test_clean_refuses_non_remote_origins(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    real = fleet.run

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "get-url" in argv:
            return subprocess.CompletedProcess(argv, 0, url + "\n", "")
        return real(argv) if argv[0] == "git" else fake({"docker ps": "", "lsof": ""})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=True, hours=0)
        == 0
    )
    assert (
        "found an origin that is not a plain GitHub-style URL (see: git remote get-url origin)"
        in capsys.readouterr().out
    )


def test_clean_reports_failed_worktree_removal_without_credentials(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = fleet.run

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "worktree" in argv and "remove" in argv:
            return subprocess.CompletedProcess(
                argv, 128, "", "fatal: locked by https://user:secret-token@example.com/repo"
            )
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=True, hours=0)
        == 1
    )
    output = capsys.readouterr()
    assert "worktree remove" in output.err
    assert "fatal: locked by https://example.com/repo" in output.err
    assert "secret-token" not in output.out + output.err
    assert (checkout / "wt-done").exists()


def test_clean_rewrites_and_mixed_apply(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    url = "https://github.com/Richard-Lynch/template-core.git"
    real = fleet.run
    commands: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(argv)
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    repo = fleet.Repo("template-core", "template")
    git(work, "config", "url.https://github.com/other/repo.git.insteadOf", url)
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    assert "found github.com/other/repo.git" in capsys.readouterr().out
    assert not any("fetch" in argv or argv[0] == "gh" for argv in commands)
    assert (checkout / "wt-done").exists()
    assert "merged" in git(work, "branch", "--format=%(refname:short)").splitlines()

    git(work, "config", "--unset", "url.https://github.com/other/repo.git.insteadOf")
    for destination in ("https://example.org/other/repo", str(checkout.parent / "origin.git")):
        key = f"url.{destination}.insteadOf"
        git(work, "config", key, url)
        commands.clear()
        assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
        expected = (
            "example.org/other/repo"
            if destination.startswith("https://")
            else "an origin that is not a plain GitHub-style URL (see: git remote get-url origin)"
        )
        assert f"found {expected}" in capsys.readouterr().out
        assert not any("fetch" in argv for argv in commands)
        assert (checkout / "wt-done").exists()
        git(work, "config", "--unset", key)
    git(work, "config", "url.ssh://git@github.com/Richard-Lynch/template-core.git.insteadOf", url)
    git(work, "config", "branch.main.remote", "another-remote")
    refused = checkout / "other"
    git(checkout, "clone", "--quiet", str(checkout.parent / "origin.git"), str(refused))
    git(refused, "worktree", "add", "--quiet", "-b", "keep", str(checkout / "wt-keep"), "main")
    commit(checkout / "wt-keep", "keep")
    git(refused, "merge", "--quiet", "--no-ff", "-m", "merge keep", "keep")
    git(refused, "push", "--quiet", "origin", "main")
    git(
        refused,
        "remote",
        "set-url",
        "origin",
        "https://user:secret@example.org/wrong/repo?token=hidden#secret",
    )
    commands.clear()
    assert fleet.clean([repo, fleet.Repo("other", "tool")], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr().out
    assert (
        "found an origin that is not a plain GitHub-style URL (see: git remote get-url origin)"
        in output
    )
    assert "secret" not in output
    assert "hidden" not in output
    assert not (checkout / "wt-done").exists()
    assert "keep" in git(refused, "branch", "--format=%(refname:short)").splitlines()
    assert (checkout / "wt-keep").exists()
    fetches = [argv for argv in commands if "fetch" in argv]
    assert len(fetches) == 2
    assert fetches[0][-2:] == ["origin", "+refs/heads/main:refs/remotes/origin/main"]


def test_clean_goes_by_the_url_git_fetches(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    git(work, "remote", "set-url", "origin", "fleet:template-core")
    git(work, "config", "url.https://github.com/Richard-Lynch/.insteadOf", "fleet:")
    git(work, "config", "--add", "remote.origin.url", "https://github.com/other/repo")
    real = fleet.run
    commands: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(argv)
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=True, hours=0)
        == 0
    )
    assert "expected github.com/" not in capsys.readouterr().out
    assert any("fetch" in argv for argv in commands)
    assert not (checkout / "wt-done").exists()


def test_clean_keeps_merge_only_work(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = checkout / "template-core"
    origin = checkout.parent / "origin.git"
    merge_work = checkout / "wt-merge-work"
    git(work, "worktree", "add", "--quiet", "-b", "merge-work", str(merge_work), "main")
    commit(merge_work, "first-patch")
    git(work, "branch", "side", "main")
    git(work, "worktree", "add", "--quiet", str(checkout / "wt-side"), "side")
    commit(checkout / "wt-side", "second-patch")
    git(merge_work, "merge", "--quiet", "--no-commit", "--no-ff", "side")
    (merge_work / "merge-only").write_text("unique integration work\n")
    git(merge_work, "add", "merge-only")
    git(merge_work, "commit", "--quiet", "-m", "merge with integration work")
    commit(work, "main-only")
    git(work, "cherry-pick", "--quiet", "merge-work^1", "side")
    git(work, "push", "--quiet", str(origin), "main")
    git(work, "fetch", "--quiet", str(origin), "+refs/heads/*:refs/remotes/origin/*")
    cherry = git(work, "cherry", "origin/main", "merge-work").splitlines()
    assert len(cherry) == 2
    assert all(line.startswith("-") for line in cherry)
    assert git(work, "rev-list", "--merges", "origin/main..merge-work").strip()

    real = fleet.run
    others = fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})
    monkeypatch.setattr(fleet, "run", lambda argv: real(argv) if argv[0] == "git" else others(argv))
    assert (
        fleet.clean([fleet.Repo("template-core", "template")], checkout, apply_it=True, hours=0)
        == 0
    )
    assert (merge_work / "merge-only").read_text() == "unique integration work\n"
    branches = git(work, "branch", "--format=%(refname:short)").splitlines()
    assert "merge-work" in branches
    assert "squashed" not in branches


def test_clean_cannot_use_cherry_when_merge_count_fails(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = checkout / "template-core"
    real = fleet.run

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "--merges" in argv:
            return subprocess.CompletedProcess(argv, 1, "", "count failed")
        return real(argv)

    monkeypatch.setattr(fleet, "run", run)
    assert (
        next(b for b in fleet.branches_of(work, {}, "main") if b.name == "squashed").merged_by
        is None
    )


def test_clean_pr_merge_reachability_and_apply(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    origin = checkout.parent / "origin.git"
    git(work, "worktree", "add", "--quiet", "-b", "isolated", str(checkout / "wt-isolated"), "main")
    commit(checkout / "wt-isolated", "isolated-change")
    isolated_tip = git(work, "rev-parse", "isolated").strip()
    git(work, "switch", "--quiet", "-c", "integration", "main")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge isolated", "isolated")
    isolated_merge = git(work, "rev-parse", "HEAD").strip()
    git(work, "switch", "--quiet", "main")
    git(work, "branch", "missing", "unmerged")
    git(work, "branch", "unknown", "unmerged")
    git(work, "branch", "multiple", "pr-merged")
    tip = git(work, "rev-parse", "pr-merged").strip()
    unmerged = git(work, "rev-parse", "unmerged").strip()
    main = git(work, "rev-parse", "main").strip()

    def pr(number: int, branch: str, head: str, base: str, oid: str | None) -> dict:
        return {
            "number": number,
            "headRefName": branch,
            "headRefOid": head,
            "baseRefName": base,
            "mergeCommit": {"oid": oid} if oid else None,
        }

    prs = [
        pr(1, "isolated", isolated_tip, "integration", isolated_merge),
        pr(2, "missing", unmerged, "integration", None),
        pr(3, "unknown", unmerged, "integration", "f" * 40),
        pr(4, "multiple", tip, "main", main),
        pr(5, "multiple", tip, "integration", isolated_merge),
    ]
    prs += [pr(100 + n, "absent", tip, "main", main) for n in range(50)]
    real = fleet.run
    commands: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(argv)
        if argv[0] == "git":
            return real(argv)
        return fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": json.dumps(prs)})(
            argv
        )

    monkeypatch.setattr(fleet, "run", run)
    repo = fleet.Repo("template-core", "template")
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr().out
    assert (
        output.count(
            "branch isolated: PR #1 merged into integration: merge commit is not reachable"
        )
        == 1
    )
    assert "branch missing: PR #2 merged into integration: merge commit is missing" in output
    assert "branch unknown: PR #3 merged into integration: merge commit cannot be checked" in output
    assert "branch multiple (PR #4 merged" in output
    assert (checkout / "wt-isolated").exists()
    branches = git(work, "branch", "--format=%(refname:short)").splitlines()
    assert {"isolated", "missing", "unknown"} <= set(branches)
    assert "multiple" not in branches
    assert not any(
        main in argv and "--is-ancestor" in argv for argv in commands if "absent" in argv
    )
    checks = [argv for argv in commands if "--is-ancestor" in argv and argv[-2] == main]
    assert len(checks) == 2

    git(work, "merge", "--quiet", "--no-ff", "-m", "merge integration", "integration")
    git(work, "push", "--quiet", str(origin), "main")
    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    output = capsys.readouterr().out
    assert "branch isolated (PR #1 merged" in output
    assert not (checkout / "wt-isolated").exists()
    assert "isolated" not in git(work, "branch", "--format=%(refname:short)").splitlines()


def test_push_paginates_all_tip_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    tip = "a" * 40
    repo = fleet.Repo("invented-app", "generated", tip_oid=tip)
    success = {
        "head_sha": tip,
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
    }
    failed = {**success, "conclusion": "failure"}
    calls: list[list[str]] = []

    def out(argv: list[str]) -> str:
        calls.append(argv)
        rows = [failed] if "&page=2" in argv[2] else [success] * 100
        return json.dumps({"total_count": 101, "workflow_runs": rows})

    monkeypatch.setattr(fleet, "out", out)
    assert fleet.ci_state(fleet.push_runs(repo)) == "red"
    assert "&page=2" in calls[1][2]
    monkeypatch.setattr(
        fleet, "out", lambda _: json.dumps({"total_count": 101, "workflow_runs": []})
    )
    with pytest.raises(ValueError, match="count mismatch"):
        fleet.push_runs(repo)


def test_tip_without_runs_and_skipped_nightly_are_not_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tip = "b" * 40
    repo = fleet.Repo("invented-app", "generated", tip_oid=tip)
    calls: list[list[str]] = []

    def out(argv: list[str]) -> str:
        calls.append(argv)
        return (
            json.dumps({"total_count": 0, "workflow_runs": []})
            if "actions/runs?" in argv[2]
            else "[]"
        )

    monkeypatch.setattr(fleet, "out", out)
    result = fleet.repo_status(repo, "v1.0.0")
    assert result.ci == "none"
    assert result.bad
    assert f"head_sha={tip}" in calls[0][2]
    assert fleet.Status(repo, ci="green", nightly="running").bad


@pytest.mark.parametrize("failure", [True, False])
def test_unknown_tags_fail_strict(
    failure: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = fleet.Repo("invented-app", "generated", template_version="v1.0.0", tip_oid="a" * 40)

    def out(argv: list[str]) -> str:
        if "tags" in argv[2]:
            if failure:
                msg = "tag call failed"
                raise fleet.CommandError(msg)
            return "latest"
        if "actions/runs?" in argv[2]:
            return json.dumps(
                {
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "head_sha": "a" * 40,
                            "head_branch": "main",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ],
                }
            )
        return "[]"

    monkeypatch.setattr(fleet, "out", out)
    assert fleet.status([repo], strict=True) == 1
    assert "version unknown" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("branch", "encoded"), [("main", "main"), ("release/demo", "release%2Fdemo")]
)
def test_push_rejects_other_branch_and_encodes_branch(
    branch: str, encoded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = fleet.Repo("invented-app", "generated", default_branch=branch, tip_oid="a" * 40)
    calls: list[list[str]] = []

    def out(argv: list[str]) -> str:
        calls.append(argv)
        return json.dumps(
            {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "head_sha": repo.tip_oid,
                        "head_branch": "feature/demo",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ],
            }
        )

    monkeypatch.setattr(fleet, "out", out)
    result = fleet.repo_status(repo, None)
    assert result.bad
    assert "invalid workflow run" in result.error
    assert f"branch={encoded}&" in calls[0][2]


@pytest.mark.parametrize(("days", "expected"), [(1, "green"), (3, "red")])
def test_nightly_manual_recovery(monkeypatch: pytest.MonkeyPatch, days: int, expected: str) -> None:
    calls: list[str] = []

    def out(argv: list[str]) -> str:
        path = argv[2]
        calls.append(path)
        if "actions/runs?" in path:
            return json.dumps({"total_count": 0, "workflow_runs": []})
        if "/workflows/ci.yml/runs?" in path:
            run = (
                night_run("success", days)
                if "event=workflow_dispatch" in path
                else night_run("failure", 4)
            )
            return json.dumps({"workflow_runs": [run]})
        return "[]"

    monkeypatch.setattr(fleet, "out", out)
    repo = fleet.Repo("invented-template", "template", default_branch="schedule", tip_oid="a" * 40)
    assert fleet.repo_status(repo, None).nightly == expected
    assert any("event=workflow_dispatch&branch=schedule&status=success" in path for path in calls)


def test_nightly_query_error_is_on_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if "actions/runs?" in argv[2]:
            data = json.dumps({"total_count": 0, "workflow_runs": []})
            return subprocess.CompletedProcess(argv, 0, data, "")
        return subprocess.CompletedProcess(argv, 1, "", "invented failure")

    monkeypatch.setattr(fleet, "run", run)
    result = fleet.repo_status(fleet.Repo("invented-template", "template", tip_oid="a" * 40), None)
    assert result.bad
    assert "invented-template" in result.line(40)
    assert "invented failure" in result.line(40)


def test_empty_version_fails_strict_with_known_release(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = fleet.Repo("invented-app", "generated", template_version="", tip_oid="a" * 40)

    def out(argv: list[str]) -> str:
        if "tags" in argv[2]:
            return "v1.0.0"
        if "actions/runs?" in argv[2]:
            return json.dumps(
                {
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "head_sha": repo.tip_oid,
                            "head_branch": "main",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ],
                }
            )
        return "[]"

    monkeypatch.setattr(fleet, "out", out)
    assert fleet.status([repo], strict=True) == 1


def test_nightly_branch_is_encoded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def out(argv: list[str]) -> str:
        calls.append(argv[2])
        return json.dumps({"workflow_runs": []})

    monkeypatch.setattr(fleet, "out", out)
    assert fleet.nightly_state("invented/branch & more") == "red"
    assert len(calls) == 4
    assert all("branch=invented%2Fbranch%20%26%20more" in path for path in calls)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("id", None),
        ("created_at", None),
        ("created_at", "bad"),
        ("status", ""),
        ("conclusion", None),
        ("conclusion", ""),
    ],
)
def test_invalid_nightly_record_is_on_repository(
    monkeypatch: pytest.MonkeyPatch, key: str, value: object
) -> None:
    record = night_run("success", 1)
    record[key] = value

    def out(argv: list[str]) -> str:
        if "actions/runs?" in argv[2]:
            return json.dumps({"total_count": 0, "workflow_runs": []})
        return json.dumps({"workflow_runs": [record]})

    monkeypatch.setattr(fleet, "out", out)
    result = fleet.repo_status(fleet.Repo("invented-template", "template", tip_oid="a" * 40), None)
    assert result.bad
    assert f"invalid nightly run {key}" in result.line(40)


@pytest.mark.parametrize("apply_it", [False, True])
@pytest.mark.parametrize(
    "error", [fleet.CommandError("failed"), ValueError("incomplete"), OSError("unavailable")]
)
def test_clean_discovery_failure_precedes_local_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    apply_it: bool,
    error: Exception,
) -> None:
    def fail(*args: object) -> tuple[fleet_discovery.Account, ...]:
        raise error

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(fleet_discovery, "discover", fail)
    monkeypatch.setattr(fleet, "run", lambda argv: pytest.fail(f"unexpected call: {argv}"))
    args = ["clean", "--root", str(tmp_path)] + (["--apply"] if apply_it else [])
    assert fleet.main(args) == 1
    assert "discovery failed" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["status", "pins", "clean"])
def test_discovery_programming_error_propagates_before_local_calls(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object) -> tuple[fleet_discovery.Account, ...]:
        msg = "unexpected"
        raise TypeError(msg)

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(fleet_discovery, "discover", fail)
    monkeypatch.setattr(fleet, "run", lambda argv: pytest.fail(f"unexpected call: {argv}"))
    with pytest.raises(TypeError, match="unexpected"):
        fleet.main([command])


def test_clean_says_nothing_about_missing_checkout_without_default_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fleet, "run", fake({"docker ps": "", "lsof": ""}))
    repo = fleet.Repo("missing", "generated", owner="invented", default_branch=None)
    assert not fleet.plan([repo], tmp_path, 0).kept


def test_clean_refuses_actions_before_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(fleet_discovery, "discover", lambda *args: pytest.fail("discovery called"))
    monkeypatch.setattr(fleet, "run", lambda argv: pytest.fail(f"unexpected call: {argv}"))
    assert fleet.main(["clean", "--apply"]) == 1


@pytest.mark.parametrize("owner", ["invented-owner", "invented-org"])
def test_clean_duplicate_names_follow_origin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    owner: str,
) -> None:
    work = tmp_path / "invented-repo"
    git(tmp_path, "init", "--quiet", "--initial-branch=trunk", str(work))
    commit(work, "initial")
    git(work, "switch", "--quiet", "-c", "feature")
    commit(work, "feature-file")
    git(work, "switch", "--quiet", "trunk")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge feature", "feature")
    git(work, "update-ref", "refs/remotes/origin/trunk", "HEAD")
    git(work, "remote", "add", "origin", f"https://github.com/{owner}/invented-repo")
    repos = [
        fleet.Repo("invented-repo", "generated", owner=name, default_branch="trunk")
        for name in ("invented-owner", "invented-org")
    ]
    real = fleet.run
    calls: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        if "fetch" in argv:
            return subprocess.CompletedProcess(argv, 0, "", "")
        return (
            real(argv)
            if argv[0] == "git"
            else fake({"docker ps": "", "lsof": "", "gh pr list": "[]"})(argv)
        )

    monkeypatch.setattr(fleet, "run", run)
    no_branch = fleet.Repo("invented-repo", "generated", owner=owner, default_branch=None)
    assert fleet.clean([no_branch], tmp_path, apply_it=True, hours=0) == 0
    assert f"{owner}/invented-repo: no default branch" in capsys.readouterr().out
    assert not any("fetch" in call for call in calls)
    calls.clear()
    assert fleet.clean(repos, tmp_path, apply_it=False, hours=0) == 0
    output = capsys.readouterr().out
    assert f"{owner}/invented-repo: branch feature (merged)" in output
    assert "expected github.com/" not in output
    assert sum("get-url" in call for call in calls) == 1
    assert sum("fetch" in call for call in calls) == 1
    assert sum(call[:3] == ["gh", "pr", "list"] for call in calls) == 1
    assert any(owner + "/invented-repo" in call for call in calls if call[0] == "gh")
    git(work, "remote", "set-url", "origin", "https://github.com/invented-other/invented-repo")
    assert fleet.clean(repos, tmp_path, apply_it=True, hours=0) == 0
    output = capsys.readouterr().out
    assert "github.com/invented-owner/invented-repo" in output
    assert "github.com/invented-org/invented-repo" in output
    assert "found github.com/invented-other/invented-repo" in output


def test_clean_uses_trunk_for_all_merge_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bare = tmp_path / "origin.git"
    work = tmp_path / "invented-repo"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=trunk", str(bare))
    git(tmp_path, "clone", "--quiet", str(bare), str(work))
    commit(work, "initial")
    git(work, "switch", "--quiet", "-c", "feature")
    commit(work, "feature-file")
    git(work, "switch", "--quiet", "trunk")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge feature", "feature")
    git(work, "branch", "main")
    git(work, "switch", "--quiet", "main")
    git(work, "branch", "pr-feature", "feature")
    kept = tmp_path / "invented-kept"
    git(work, "worktree", "add", "--quiet", "-b", "kept", str(kept), "feature")
    git(work, "push", "--quiet", "origin", "trunk")
    git(work, "remote", "set-url", "origin", "https://github.com/invented-owner/invented-repo")
    prs = json.dumps(
        [
            {
                "number": 13,
                "headRefName": "trunk",
                "headRefOid": git(work, "rev-parse", "trunk").strip(),
                "baseRefName": "trunk",
                "mergeCommit": {"oid": git(work, "rev-parse", "trunk").strip()},
            },
            {
                "number": 12,
                "headRefName": "pr-feature",
                "headRefOid": git(work, "rev-parse", "pr-feature").strip(),
                "baseRefName": "trunk",
                "mergeCommit": {"oid": git(work, "rev-parse", "trunk").strip()},
            },
        ]
    )
    real = fleet.run

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git" and "fetch" in argv:
            argv = [*argv[:-2], str(bare), argv[-1]]
        return (
            real(argv)
            if argv[0] == "git"
            else fake({"docker ps": "", "lsof": f"p1\nn{kept}\n", "gh pr list": prs})(argv)
        )

    monkeypatch.setattr(fleet, "run", run)
    repo = fleet.Repo("invented-repo", "generated", owner="invented-owner", default_branch="trunk")
    assert fleet.clean([repo], tmp_path, apply_it=False, hours=0) == 0
    output = capsys.readouterr().out
    assert "invented-owner/invented-repo: branch feature (merged)" in output
    assert "branch pr-feature (PR #12 merged" in output
    assert "worktree" in output
    assert "a process is working in it" in output
    assert "branch kept" not in output
    assert "branch trunk" not in output
    assert "branch main" not in output
    assert "feature" in git(work, "branch", "--format=%(refname:short)").splitlines()
    assert fleet.clean([repo], tmp_path, apply_it=True, hours=0) == 0
    assert "trunk" in git(work, "branch", "--format=%(refname:short)").splitlines()


def test_busy_keeps_worktree_when_status_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fleet, "last_touched", lambda path: 0.0)
    monkeypatch.setattr(fleet, "run", fake({"git": (1, "status failed")}))
    assert fleet.busy_check(0, set(), set(), 1)("/worktree") == "cannot read worktree status"


def test_clean_keeps_unreadable_worktree_and_removes_another(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = checkout / "wt-busy"
    good = checkout / "wt-done"
    (broken / ".git").unlink()
    real_run = fleet.run
    other = fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})
    monkeypatch.setattr(
        fleet, "run", lambda argv: real_run(argv) if argv[0] == "git" else other(argv)
    )
    repo = fleet.Repo("template-core", "template", owner="Richard-Lynch", default_branch="main")

    assert fleet.clean([repo], checkout, apply_it=False, hours=0) == 0
    listing = capsys.readouterr().out
    assert f"worktree {broken} (busy): cannot read worktree" in listing
    assert f"worktree {good} (done: merged)" in listing

    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 0
    assert broken.exists()
    assert (broken / "busy").exists()
    assert not good.exists()
    assert (
        "busy"
        in git(checkout / "template-core", "branch", "--format=%(refname:short)").splitlines()
    )


def change_invented_checkout(change: str, tree: Path, work: Path) -> None:
    if change == "commit":
        commit(tree, "later")
    elif change == "edit":
        (tree / "feature").write_text("later\n")
    elif change == "branch":
        git(work, "update-ref", "refs/heads/invented-feature", "trunk")
    elif change == "unreadable":
        (tree / ".git").unlink()


@pytest.mark.parametrize(
    "change", ["commit", "edit", "branch", "unreadable", "container", "failure", "none"]
)
def test_clean_rechecks_listed_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    bare = tmp_path / "invented-origin.git"
    work = tmp_path / "invented-repo"
    tree = tmp_path / "invented-tree"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=trunk", str(bare))
    git(tmp_path, "clone", "--quiet", str(bare), str(work))
    commit(work, "initial")
    git(work, "worktree", "add", "--quiet", "-b", "invented-feature", str(tree))
    commit(tree, "feature")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge", "invented-feature")
    git(work, "push", "--quiet", "origin", "trunk")
    git(work, "remote", "set-url", "origin", "https://github.com/invented-owner/invented-repo")
    repo = fleet.Repo("invented-repo", "generated", owner="invented-owner", default_branch="trunk")
    real_run = fleet.run
    real_plan = fleet.plan
    changed = False
    removed: list[list[str]] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git":
            if "fetch" in argv:
                argv = [*argv[:-2], str(bare), argv[-1]]
            return real_run(argv)
        if argv[:2] == ["docker", "rm"]:
            removed.append(argv)
        state = "running" if changed and change == "container" else "exited"
        ps = f"invented-id\tinvented-container\t{tmp_path / 'invented-gone'}\t\t{state}"
        if argv[0] == "lsof" and changed and change == "failure":
            return subprocess.CompletedProcess(argv, 2, "", "failed")
        return fake(
            {"docker ps": ps, "docker rm": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"}
        )(argv)

    def plan(
        repos: list[fleet.Repo], root: Path, hours: float, *, recheck: bool = False
    ) -> fleet.Plan:
        nonlocal changed
        result = real_plan(repos, root, hours, recheck=recheck)
        if not changed:
            changed = True
            change_invented_checkout(change, tree, work)
        return result

    monkeypatch.setattr(fleet, "run", run)
    monkeypatch.setattr(fleet, "plan", plan)
    assert fleet.clean([repo], tmp_path, apply_it=True, hours=0) == (
        1 if change == "failure" else 0
    )
    output = capsys.readouterr().out
    if change in {"commit", "edit", "branch", "unreadable", "failure"}:
        assert tree.exists()
        assert "invented-feature" in git(work, "branch", "--format=%(refname:short)").splitlines()
        if change != "failure":
            assert "changed since it was listed" in output
    else:
        assert not tree.exists()
    assert bool(removed) == (change != "container")


def test_clean_fetches_default_despite_restricted_refspec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = tmp_path / "invented-origin.git"
    work = tmp_path / "invented-repo"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=trunk", str(bare))
    git(tmp_path, "clone", "--quiet", str(bare), str(work))
    commit(work, "initial")
    initial = git(work, "rev-parse", "HEAD").strip()
    git(work, "switch", "--quiet", "-c", "invented-feature")
    commit(work, "feature")
    git(work, "switch", "--quiet", "trunk")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge", "invented-feature")
    git(work, "update-ref", "refs/remotes/origin/trunk", "HEAD")
    git(work, "reset", "--hard", initial)
    git(work, "push", "--quiet", "origin", "trunk")
    git(work, "config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main")
    git(work, "remote", "set-url", "origin", "https://github.com/invented-owner/invented-repo")
    real = fleet.run

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git" and "fetch" in argv:
            argv = [*argv[:-2], str(bare), argv[-1]]
        return (
            real(argv)
            if argv[0] == "git"
            else fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})(argv)
        )

    monkeypatch.setattr(fleet, "run", run)
    repo = fleet.Repo("invented-repo", "generated", owner="invented-owner", default_branch="trunk")
    assert fleet.clean([repo], tmp_path, apply_it=True, hours=0) == 0
    assert "branch invented-feature" not in capsys.readouterr().out
    assert git(work, "rev-parse", "refs/remotes/origin/trunk").strip() == initial
    assert "invented-feature" in git(work, "branch", "--format=%(refname:short)").splitlines()


def test_branch_removal_preserves_moved_ref(tmp_path: Path) -> None:
    git(tmp_path, "init", "--quiet", "--initial-branch=trunk")
    commit(tmp_path, "initial")
    git(tmp_path, "branch", "invented-feature")
    tip = git(tmp_path, "rev-parse", "invented-feature").strip()
    commit(tmp_path, "later")
    later = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/heads/invented-feature", later)
    branch = fleet.Branch("invented-feature", "merged", tip=tip)
    assert (
        fleet.apply_branch("invented-owner/invented-repo", branch, {(branch.name, tip)}, tmp_path)
        == 0
    )
    assert git(tmp_path, "rev-parse", "invented-feature").strip() == later


def test_clean_keeps_branch_in_paused_rebase(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    tree = checkout / "rebasing"
    git(work, "worktree", "add", "--quiet", str(tree), "merged")
    monkeypatch.setenv("GIT_SEQUENCE_EDITOR", "sed -i.bak 's/^pick /edit /'")
    git(tree, "rebase", "-i", "HEAD~1")
    real = fleet.run
    other = fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})
    monkeypatch.setattr(fleet, "run", lambda argv: real(argv) if argv[0] == "git" else other(argv))
    repo = fleet.Repo("template-core", "template", owner="Richard-Lynch", default_branch="main")

    assert fleet.clean([repo], checkout, apply_it=True, hours=0) == 1
    output = capsys.readouterr()
    assert "branch merged (merged)" in output.out
    assert "branch -D -- merged" in output.err
    assert "merged" in git(work, "branch", "--format=%(refname:short)").splitlines()
    assert (Path(git(tree, "rev-parse", "--absolute-git-dir").strip()) / "rebase-merge").exists()


def test_clean_does_not_refresh_index_while_planning(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    work = checkout / "template-core"
    tree = checkout / "wt-done"
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z")
    git(tree, "commit", "--quiet", "--amend", "--no-edit", "--date=2020-01-01T00:00:00Z")
    git(work, "merge", "--quiet", "--no-ff", "-m", "merge amended done", "done")
    git(work, "push", "--quiet", str(checkout.parent / "origin.git"), "main")
    tracked = tree / "done"
    tracked.write_text(tracked.read_text())
    gitdir = Path(git(tree, "rev-parse", "--absolute-git-dir").strip())
    old = time.time() - 3 * 86400
    for path in (tree, tracked, gitdir / "HEAD", gitdir / "index"):
        os.utime(path, (old, old))
    real = fleet.run
    other = fake({"docker ps": "", "lsof": "p1\nn/elsewhere\n", "gh pr list": "[]"})
    monkeypatch.setattr(fleet, "run", lambda argv: real(argv) if argv[0] == "git" else other(argv))
    repo = fleet.Repo("template-core", "template", owner="Richard-Lynch", default_branch="main")

    assert fleet.clean([repo], checkout, apply_it=True, hours=24) == 0
    output = capsys.readouterr().out
    assert f"worktree {tree} (done: merged)" in output
    assert "branch done (merged)" in output
    assert "changed since it was listed" not in output
    assert not tree.exists()
    assert "done" not in git(work, "branch", "--format=%(refname:short)").splitlines()


def test_shared_environment_plan_and_recheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path.resolve()
    gone = root / "gone"
    other = root.parent / "outside"
    project = fleet.dev.project_name_for(gone)
    outside = fleet.dev.project_name_for(other)
    busy = root / "busy"
    busy_id = fleet.dev.project_name_for(busy)

    def note(p: Path) -> str:
        return base64.b64encode((str(p) + "\n").encode()).decode()

    listing = (
        f"{project}\t{note(gone)}\n{outside}\t{note(other)}\nunknown\t\n{busy_id}\t{note(busy)}\n"
    )
    state = {"listing": listing, "projects": busy_id}

    def out(argv: list[str]) -> str:
        if argv[1:3] == ["volume", "ls"]:
            return "uv-shared\n"
        if argv[1] == "ps":
            return state["projects"]
        return state["listing"]

    monkeypatch.setattr(fleet, "out", out)
    monkeypatch.setattr(fleet.dev, "helper_image", lambda: "image")
    eligible, kept = fleet.shared_environments(root)
    assert eligible == [(project, str(gone))]
    assert len(kept) == 2
    assert any("invalid checkout note" in item for item in kept)
    assert any("container exists for missing checkout" in item for item in kept)
    removed = []
    monkeypatch.setattr(fleet.dev, "remove_shared_environment", removed.append)
    state["projects"] += "\n" + project
    assert fleet.apply(fleet.Plan(environments=eligible), root, [], 0) == 0
    assert not removed
    assert "changed since it was listed" in capsys.readouterr().out
    state["projects"] = ""
    state["listing"] = f"{project}\t{note(root / 'changed')}\n"
    assert fleet.apply(fleet.Plan(environments=eligible), root, [], 0) == 0
    assert not removed
    state["listing"] = listing
    gone.mkdir()
    assert fleet.apply(fleet.Plan(environments=eligible), root, [], 0) == 0
    assert not removed
    gone.rmdir()
    assert fleet.apply(fleet.Plan(environments=eligible), root, [], 0) == 0
    assert removed == [project]


def test_shared_environment_listing_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fleet, "docker_containers", list)
    monkeypatch.setattr(fleet, "process_cwds", dict)

    def fail(root: Path) -> tuple[list[tuple[str, str]], list[str]]:
        msg = "listing failed"
        raise fleet.CommandError(msg)

    monkeypatch.setattr(fleet, "shared_environments", fail)
    assert fleet.plan([], tmp_path, 0).environments == []
    assert "listing failed: shared environments skipped" in capsys.readouterr().err


def test_no_shared_volume_needs_no_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fleet, "out", lambda argv: "")
    monkeypatch.setattr(fleet.dev, "helper_image", lambda: pytest.fail("no volume"))
    assert fleet.shared_environments(tmp_path) == ([], [])


def test_shared_environment_existing_and_outside_are_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    existing = root / "existing"
    existing.mkdir()
    outside = root.parent / "outside"

    def entry(path: Path) -> str:
        note = base64.b64encode((str(path) + "\n").encode()).decode()
        return f"{fleet.dev.project_name_for(path)}\t{note}\n"

    def out(argv: list[str]) -> str:
        if argv[1:3] == ["volume", "ls"]:
            return "uv-shared\n"
        if argv[1] == "ps":
            return fleet.dev.project_name_for(existing)
        return entry(existing) + entry(outside)

    monkeypatch.setattr(fleet, "out", out)
    monkeypatch.setattr(fleet.dev, "helper_image", lambda: "image")
    assert fleet.shared_environments(root) == ([], [])


def test_shared_environment_uncheckable_path_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    path = root / "inaccessible"
    project = fleet.dev.project_name_for(path)
    note = base64.b64encode(str(path).encode()).decode()

    def out(argv: list[str]) -> str:
        if argv[1:3] == ["volume", "ls"]:
            return "uv-shared\n"
        if argv[1] == "ps":
            return ""
        return f"{project}\t{note}\n"

    stat = Path.stat

    def inaccessible(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == path:
            msg = "denied"
            raise PermissionError(msg)
        return stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(fleet, "out", out)
    monkeypatch.setattr(fleet.dev, "helper_image", lambda: "image")
    monkeypatch.setattr(Path, "stat", inaccessible)
    eligible, kept = fleet.shared_environments(root)
    assert not eligible
    assert len(kept) == 1
    assert "cannot check checkout" in kept[0]
