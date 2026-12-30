"""The checkout under test never gets the credential or an identity."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.kit.files import load
from tests.kit.gate import clean_env
from tests.kit.render import render

GROUP = "https://packages.example/repos/ansible/api/"


def assert_reader(read: Path, state: str) -> None:
    workflow = load(read)
    assert isinstance(workflow, dict)
    events = workflow[True]  # PyYAML reads "on" as True.
    triggers = {"workflow_dispatch"}
    if state == "active":
        triggers.update({"push", "schedule"})
        assert events["push"] == {"branches": ["main"]}
        assert events["schedule"] == [{"cron": "17 4 1 * *"}]
    assert set(events) == triggers
    assert set(events["workflow_dispatch"]["inputs"]) == {"pr"}
    reader = workflow["jobs"]["originals"]
    assert reader["environment"] == "registry-read"
    assert "github.ref == 'refs/heads/main'" in reader["if"]
    checkout, lock, fetch, upload = reader["steps"]
    assert checkout["with"]["ref"] == "${{ github.sha }}"
    assert checkout["with"]["persist-credentials"] is False
    assert 'cp ansible/collections.lock.json "$target"' in lock["run"]
    assert "^[1-9][0-9]*$" in lock["run"]
    assert ".head.repo.full_name == $repo" in lock["run"]
    assert '.base.ref == "main" and .state == "open"' in lock["run"]
    assert "ansible/collections.lock.json?ref=$sha" in lock["run"]
    assert 'sha256sum "$target"' in lock["run"]
    assert GROUP in fetch["run"]
    assert "ansible/registry_fetch.py --github" in fetch["run"]
    assert upload["with"]["name"] == "ansible-${{ steps.lock.outputs.digest }}"
    assert upload["with"]["retention-days"] == 45


@pytest.mark.parametrize("state", ["disabled", "prepare", "active"])
def test_reader_isolation(tmp_path: Path, state: str) -> None:
    root = render(
        tmp_path / "project",
        stacks=["ansible"],
        registry_ansible=state,
        registry_url_ansible=GROUP if state != "disabled" else "",
    )
    workflows = root / ".github/workflows"
    read = workflows / "ansible-read.yml"
    settings = json.loads((root / ".github/repo-settings.json").read_text())
    gate = load(workflows / "ansible.yml")
    assert isinstance(gate, dict)
    assert ("registry-read" in settings["environments"]) == (state != "disabled")
    assert read.exists() == (state != "disabled")
    assert (root / "ansible/registry.url").exists() == (state != "disabled")
    if state != "disabled":
        assert settings["environments"]["registry-read"] == {"branches": ["main"]}
        assert_reader(read, state)
        assert_prefetch(root, state)
        for file in [workflows / "ansible.yml", read]:
            subprocess.run(["actionlint", str(file)], cwd=root, check=True)
        env = {k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}}
        subprocess.run(["zizmor", "--offline", ".github/workflows"], cwd=root, env=env, check=True)
    if state != "active":
        assert gate["name"] == "ansible"
        assert "uses" in gate["jobs"]["ansible"]
        return
    assert gate["name"] == "ansible-verified"
    assert (root / "ansible/registry.url").read_text().splitlines()[-1] == GROUP
    check = gate["jobs"]["ansible"]
    assert check["name"] == "ansible / make ansible-check (devcontainer)"
    assert check["permissions"] == {"actions": "read", "contents": "read", "packages": "read"}
    assert "secrets." not in json.dumps(check)
    refuse, checkout, lookup, download, verify, gate_step = check["steps"]
    assert "github.event.pull_request.head.repo.full_name != github.repository" in refuse["if"]
    assert checkout["with"]["persist-credentials"] is False
    assert lookup["timeout-minutes"] == 12
    assert download["with"]["artifact-ids"] == "${{ steps.lookup.outputs.artifact }}"
    assert download["with"]["run-id"] == "${{ steps.lookup.outputs.run }}"
    assert download["with"]["merge-multiple"] is True
    assert "registry_fetch.py --offline" in verify["run"]
    assert gate_step["with"] == {"run": "make ansible-check"}
    assert_lookup(root, lookup["run"])


def assert_lookup(root: Path, script: str) -> None:
    """Run the rendered lookup against paginated GitHub data with invalid matches first."""
    gh = root / "gh"
    gh.write_text(
        """#!/usr/bin/env python3
import json, os, sys
endpoint = sys.argv[-1].removeprefix("repos/owner/project/actions/")
if endpoint.startswith("artifacts?"):
    assert "--paginate" in sys.argv and "--slurp" in sys.argv
print(json.dumps(json.loads(os.environ["ANSWERS"])[endpoint]))
"""
    )
    gh.chmod(0o700)
    lock = b'{"collections": []}\n'
    (root / "ansible/collections.lock.json").write_bytes(lock)
    name = "ansible-" + hashlib.sha256(lock).hexdigest()
    sha = "a" * 40
    repo = {"full_name": "owner/project"}
    run = {
        "workflow_id": 4,
        "path": ".github/workflows/ansible-read.yml",
        "repository": repo,
        "head_repository": repo,
        "head_sha": sha,
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    }
    answers: dict[str, object] = {"workflows/ansible-read.yml": {"id": 4}}

    def artifact(number: int, **changes: object) -> dict:
        origin = {**run, "id": number, **changes}
        answers[f"runs/{number}"] = origin
        return {"id": number + 100, "name": name, "expired": False, "workflow_run": origin}

    bad = [
        artifact(1, workflow_id=5),
        artifact(2, path=".github/workflows/other.yml"),
        artifact(3, head_repository={"full_name": "fork/project"}),
        artifact(4, head_branch="topic"),
        artifact(5, event="pull_request"),
        artifact(6, status="in_progress"),
        artifact(7, conclusion="failure"),
        artifact(8) | {"expired": True},
        artifact(9) | {"name": name.upper()},
    ]
    output = root / "output"

    def lookup(event: str, *valid: dict) -> str:
        output.write_text("")
        answers[f"artifacts?name={name}&per_page=100"] = [{"artifacts": bad}, {"artifacts": valid}]
        env = {
            "ANSWERS": json.dumps(answers),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": "owner/project",
            "GITHUB_SHA": sha,
            "GITHUB_EVENT_NAME": event,
            "PR": "21",
            "PATH": f"{root}:{os.environ['PATH']}",
        }
        result = subprocess.run(
            ["bash", "-e", "-c", script],
            env=env,
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        )
        if valid:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0
            assert "make ansible-refresh PR=21" in result.stderr
        return output.read_text()

    assert lookup("pull_request") == ""
    old = artifact(10, head_sha="b" * 40)
    manual = artifact(11, event="workflow_dispatch")
    monthly = artifact(12, event="schedule")
    assert lookup("pull_request", old) == "run=10\nartifact=110\n"
    assert lookup("pull_request", manual) == "run=11\nartifact=111\n"
    assert lookup("pull_request", monthly) == "run=12\nartifact=112\n"
    assert lookup("push", old, manual, monthly, artifact(13)) == "run=13\nartifact=113\n"


def assert_prefetch(root: Path, state: str) -> None:
    config = root / "ansible/registry.url"
    assert config.read_text().splitlines()[1:] == [state, GROUP]
    env = clean_env()
    env.pop("IN_DEVCONTAINER", None)
    env.pop("ANSIBLE_LOCK_SOURCE", None)

    def dry_run(target: str, *args: str) -> str:
        return subprocess.check_output(
            ["make", "--dry-run", target, *args], cwd=root, env=env, text=True
        )

    activation = dry_run("update", "ARGS=-d registry_ansible=active")
    assert activation.index("registry_fetch.py --op") < activation.index("tools/dev.py run")
    for mode in ("prepare", "disabled"):
        rollback = dry_run("update", f"ARGS=-d registry_ansible={mode}")
        assert "registry_fetch.py" not in rollback
    if state == "prepare":
        assert "registry_fetch.py" not in dry_run("update")
        assert "registry_fetch.py" not in dry_run("check")
        return
    for target in ["update", "regenerate", "upgrade", "check", "ansible-check"]:
        recovery = dry_run(target, "ANSIBLE_LOCK_SOURCE=github")
        assert "--offline" in recovery
        assert "logs/registry-github" in recovery
        assert "--private-env=ANSIBLE_LOCK_SOURCE" in recovery
        assert "registry_fetch.py --op" not in recovery
