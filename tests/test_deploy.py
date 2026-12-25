"""The deploy stack's decisions (template/deploy/cd.py), on a real git repo and a pretend GitHub.

What a deploy itself does, with a real ansible-playbook, is tests/test_e2e.py::test_deploy.
"""

import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tests.kit.files import load
from tests.kit.render import commit, git, render

HELLO, PROD = "deploy/apps/hello-dev.yml", "deploy/apps/hello-prod.yml"
BOTH = "hello-dev hello-prod"
LOCK = """
[[package]]
name = "ansible-core"
version = "{core}"
source = {{ registry = "https://pypi.org/simple" }}
dependencies = [{{ name = "jinja2" }}]

[[package]]
name = "ansible-lint"
version = "{lint}"
source = {{ registry = "https://pypi.org/simple" }}

[[package]]
name = "demo-proj-deploy-tools"
version = "0"
source = {{ virtual = "." }}
dependencies = [{{ name = "ansible-core" }}]

[package.dev-dependencies]
dev = [{{ name = "ansible-lint" }}]

[[package]]
name = "jinja2"
version = "{jinja}"
source = {{ registry = "https://pypi.org/simple" }}
"""


@dataclass
class GitHub:
    """What the API answers, and what it was sent."""

    url: str = ""
    deployed: list[str] = field(
        default_factory=list
    )  # heads of the runs that succeeded, newest first
    tip: str = ""
    issues: list[dict[str, object]] = field(default_factory=list)
    broken: bool = False
    asked: list[str] = field(default_factory=list)
    sent: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    def answer(self, path: str) -> object:
        if "/actions/workflows/cd.yml/runs" in path:
            return {"workflow_runs": [{"head_sha": sha} for sha in self.deployed]}
        if path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": self.tip}}
        return self.issues


@pytest.fixture
def github() -> Iterator[GitHub]:
    state = GitHub()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body: object) -> None:
            self.send_response(500 if state.broken else 200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self) -> None:
            state.asked.append(self.path)
            self.reply(state.answer(self.path))

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.sent.append((self.path, body))
            self.reply({"html_url": "https://github.com/o/r/issues/1"})

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@dataclass
class Repo:
    """A generated repo with the deploy stack, as cd.yml has it checked out."""

    path: Path
    github: GitHub
    first: str  # its first commit, which DEPLOY_FROM names

    def commit(self, files: dict[str, str | None]) -> str:
        """One commit on main that writes (None: deletes) files."""
        for name, text in files.items():
            path = self.path / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        return commit(self.path, "a merge")

    def edit(self, *names: str) -> str:
        """One commit that adds a line to each of ``names``."""
        return self.commit({n: (self.path / n).read_text() + "# edited\n" for n in names})

    def cd(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        head = git(self.path, "rev-parse", "HEAD").strip()
        self.github.tip = self.github.tip or head
        base = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        actions = {
            "GITHUB_API_URL": self.github.url,
            "GITHUB_OUTPUT": str(self.path.parent / "output"),
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_RUN_ID": "7",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_SHA": head,
            "GITHUB_STEP_SUMMARY": str(self.path.parent / "summary"),
            "GITHUB_TOKEN": "t",
            "DEPLOY_FROM": self.first,
        }
        return subprocess.run(
            [sys.executable, "deploy/cd.py", *args],
            cwd=self.path,
            env=base | actions | env,
            capture_output=True,
            text=True,
            check=False,
        )

    def planned(self, **env: str) -> str:
        """The units `plan --live` gives the deploy job."""
        output = self.path.parent / "output"
        output.unlink(missing_ok=True)
        done = self.cd("plan", "--live", **env)
        assert done.returncode == 0, done.stderr
        found = re.fullmatch(r"units=(.*)\n", output.read_text())
        assert found is not None
        return found[1]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("deploy") / "demo-proj", stacks=["deploy"])
    (out / "deploy" / "uv.lock").write_text(LOCK.format(core="2.21.1", lint="26.1", jinja="3.1"))
    commit(out, "copier copy")
    return out


@pytest.fixture
def repo(rendered: Path, tmp_path: Path, github: GitHub) -> Repo:
    path = tmp_path / "demo-proj"
    git(tmp_path, "clone", "--quiet", str(rendered), str(path))
    return Repo(path, github, git(path, "rev-parse", "HEAD").strip())


# --- plan: the base ---


def test_the_first_run_starts_from_deploy_from(repo: Repo) -> None:
    repo.edit(HELLO)
    repo.edit("README.md")
    assert repo.planned() == "hello-dev"
    assert "branch=main&event=push&status=success" in repo.github.asked[0]


def test_nothing_affected_is_said_and_never_empty(repo: Repo) -> None:
    repo.edit("README.md", "docs/PURPOSE.md", "deploy/known_hosts", "deploy/tests/test_hello.py")
    assert repo.planned() == "none"
    assert "no unit is affected" in (repo.path.parent / "summary").read_text()


def test_the_base_is_the_last_run_that_succeeded(repo: Repo) -> None:
    """A docs-only merge after a good deploy deploys nothing again."""
    repo.github.deployed = [repo.edit(HELLO)]
    repo.edit("README.md")
    assert repo.planned() == "none"


def test_a_failed_or_replaced_run_is_done_by_the_next(repo: Repo) -> None:
    repo.github.deployed = [repo.edit(HELLO)]
    repo.edit(PROD)  # its run failed, or a newer one took its place in the queue
    repo.edit("README.md")
    assert repo.planned() == "hello-prod"


def test_a_revert_after_a_failed_deploy_is_deployed(repo: Repo) -> None:
    """The failed run may have applied it: that the two ends are the same proves nothing."""
    repo.github.deployed = [repo.first]
    bad = repo.edit(PROD)
    git(repo.path, "revert", "--no-edit", bad)
    assert git(repo.path, "diff", repo.first) == ""
    assert repo.planned() == "hello-prod"


def test_deploy_from_wins_when_it_is_later(repo: Repo) -> None:
    """CD was off for a while and is turned on again from a commit deployed by hand."""
    repo.github.deployed = [repo.first]
    by_hand = repo.edit(HELLO)
    repo.edit(PROD)
    assert repo.planned(DEPLOY_FROM=by_hand) == "hello-prod"


@pytest.mark.parametrize("value", ["main", "", "0" * 40, "--help"])
def test_a_base_that_is_no_commit_here_fails(repo: Repo, value: str) -> None:
    done = repo.cd("plan", "--live", DEPLOY_FROM=value)
    assert done.returncode == 1
    assert not (repo.path.parent / "output").exists()


def test_a_failed_query_is_not_an_empty_answer(repo: Repo) -> None:
    repo.github.broken = True
    done = repo.cd("plan", "--live")
    assert done.returncode == 1
    assert "asking GitHub" in done.stderr


# --- plan: re-runs ---


def test_an_old_commit_never_goes_over_a_newer_one(repo: Repo) -> None:
    old = repo.edit(HELLO)
    newer = repo.edit(HELLO)
    repo.github.tip = newer
    repo.github.deployed = [newer]
    git(repo.path, "checkout", "--quiet", old)
    # "Re-run failed jobs" runs the deploy job alone, on its old plan: the guard is in both
    for action in (("plan", "--live"), ("newest",)):
        done = repo.cd(*action, GITHUB_RUN_ATTEMPT="2")
        assert done.returncode == 1
        assert "re-run the newest" in done.stderr
    first_attempt = repo.cd("plan", "--live")
    assert first_attempt.returncode == 1
    assert "re-run the newest" in first_attempt.stderr


def test_the_newest_run_may_be_run_again(repo: Repo) -> None:
    repo.edit(HELLO)
    assert repo.planned(GITHUB_RUN_ATTEMPT="2") == "hello-dev"
    assert repo.cd("newest", GITHUB_RUN_ATTEMPT="2").returncode == 0


# --- plan: what a change affects ---


@pytest.mark.parametrize(
    ("name", "units"),
    [
        ("deploy/playbooks/hello.yml", BOTH),
        ("deploy/playbooks/hello_prove.yml", BOTH),
        (PROD, "hello-prod"),
        ("deploy/requirements.yml", BOTH),
        ("deploy/ansible.cfg", BOTH),
        ("deploy/inventory/hosts.yml", BOTH),
        ("deploy/pyproject.toml", "none"),  # its lock says what changed
        ("deploy/cd.py", "none"),
        ("deploy/deploy.toml", "none"),  # a comment: what the units run is the same
        ("ansible.cfg", "none"),  # not deploy's
    ],
)
def test_what_a_file_affects(repo: Repo, name: str, units: str) -> None:
    path = repo.path / name
    repo.commit({name: (path.read_text() if path.exists() else "") + "\n# edited\n"})
    assert repo.planned() == units


def test_dev_units_come_first_whatever_the_file_says(repo: Repo) -> None:
    toml = (repo.path / "deploy" / "deploy.toml").read_text()
    swapped = toml.replace('stage = "dev"', 'stage = "x"').replace(
        'stage = "prod"', 'stage = "dev"'
    )
    repo.commit({"deploy/deploy.toml": swapped.replace('stage = "x"', 'stage = "prod"')})
    repo.edit("deploy/ansible.cfg")
    assert repo.planned() == "hello-prod hello-dev"


def test_only_the_packages_a_deploy_runs_with_count(repo: Repo) -> None:
    lock = "deploy/uv.lock"
    repo.commit({lock: LOCK.format(core="2.21.1", lint="26.2", jinja="3.1")})
    assert repo.planned() == "none"  # a new ansible-lint
    repo.commit({lock: LOCK.format(core="2.21.1", lint="26.2", jinja="3.2")})
    assert repo.planned() == BOTH  # a new Jinja under ansible-core


def test_a_new_or_changed_unit_is_deployed(repo: Repo) -> None:
    toml = repo.path / "deploy" / "deploy.toml"
    extra = '\n[units.other]\nstage = "dev"\nplaybook = "playbooks/hello.yml"\n'
    repo.commit({"deploy/deploy.toml": toml.read_text() + extra})
    assert repo.planned() == "other"
    repo.github.deployed = [git(repo.path, "rev-parse", "HEAD").strip()]
    repo.commit({"deploy/deploy.toml": toml.read_text() + "apply_vars = { go = true }\n"})
    assert repo.planned() == "other"


def test_a_deleted_or_oddly_named_file_counts(repo: Repo) -> None:
    toml = repo.path / "deploy" / "deploy.toml"
    odd = 'deploy/files/$(touch pwned) "é"\n::error::x'
    with_paths = toml.read_text().replace('stage = "prod"', 'stage = "prod"\npaths = ["files/*"]')
    repo.github.deployed = [repo.commit({"deploy/deploy.toml": with_paths, odd: "x"})]
    repo.commit({odd: None})
    done = repo.cd("plan", "--live")
    assert (repo.path.parent / "output").read_text() == "units=hello-prod\n"
    # nothing of the name is a line of its own, on the log or on the run's page
    assert "\n::error" not in done.stdout
    assert "pwned" not in (repo.path.parent / "summary").read_text()


def test_a_branch_is_compared_with_where_it_left_main(repo: Repo) -> None:
    git(repo.path, "switch", "--quiet", "-c", "feature")
    repo.edit(HELLO)
    (repo.path / PROD).write_text("hello_greeting: not committed\n")
    done = repo.cd("plan")
    assert done.returncode == 0, done.stderr
    first, second = done.stdout.splitlines()
    steps = "preview, apply, second run, proof"
    assert first == f"1. hello-dev (dev): {steps}; because of 'apps/hello-dev.yml'"
    assert second.startswith("2. hello-prod (prod)")
    assert repo.github.asked == []
    assert not (repo.path.parent / "output").exists()


# --- deploy.toml's own check ---


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ('"playbooks/hello.yml"', '"playbooks/gone.yml"', "no file 'playbooks/gone.yml'"),
        ('stage = "prod"', 'stage = "prod"\npaths = ["x/*"]', "'x/*' matches no file"),
        ("manual = []", 'manual = ["y"]', "'y' matches no file"),
        ('stage = "dev"', 'stage = "test"', "stage must be one of dev, prod"),
        ("rollback =", "rolback =", "unknown field 'rolback'"),
        ("[units.hello-dev]", '[units."$(id)"]', "lowercase letters"),
        ("[units.hello-dev]", "[units.none]", "lowercase letters"),
        ("vars_file", "apply_vars", "apply_vars must be a dict"),
        ("manual = []", "manual = [", "deploy.toml: "),
        ('prove = "playbooks/hello_prove.yml"\n', "", "no unit uses 'playbooks/hello_prove.yml'"),
    ],
)
def test_the_gate_refuses_a_wrong_deploy_toml(repo: Repo, old: str, new: str, problem: str) -> None:
    assert repo.cd("check").returncode == 0
    toml = repo.path / "deploy" / "deploy.toml"
    toml.write_text(toml.read_text().replace(old, new))
    done = repo.cd("check")
    assert done.returncode == 1
    assert problem in done.stderr


def test_the_gate_wants_a_unit_for_every_file(repo: Repo) -> None:
    role = repo.path / "deploy" / "roles" / "web" / "tasks" / "main.yml"
    role.parent.mkdir(parents=True)
    role.write_text("[]\n")
    done = repo.cd("check")
    assert "no unit uses 'roles/web/tasks/main.yml'" in done.stderr
    toml = repo.path / "deploy" / "deploy.toml"
    toml.write_text(toml.read_text().replace("manual = []", 'manual = ["roles/web/*"]'))
    assert repo.cd("check").returncode == 0


# --- the issue about a failed run ---


def test_a_failure_opens_an_issue_or_comments_on_the_open_one(repo: Repo) -> None:
    failed = {"FAILED_UNIT": "hello-prod", "FAILED_STEP": "second run"}
    assert repo.cd("report", **failed).returncode == 0
    path, body = repo.github.sent.pop()
    assert path == "/repos/o/r/issues"
    assert body["title"] == "A deploy failed"
    head = git(repo.path, "rev-parse", "HEAD").strip()
    for part in (head, "`hello-prod`", "second run", "actions/runs/7", "revert", "one file"):
        assert part in body["body"], part
    repo.github.issues = [
        {"number": 3, "title": "Other"},
        {"number": 4, "title": "A deploy failed"},
    ]
    # `plan` itself failed, on a deploy.toml that can't be read
    (repo.path / "deploy" / "deploy.toml").write_text("[")
    assert repo.cd("report", FAILED_UNIT="", FAILED_STEP="").returncode == 0
    path, body = repo.github.sent.pop()
    assert path == "/repos/o/r/issues/4/comments"
    assert "outside a unit's steps" in body["body"]
    assert "creator=github-actions%5Bbot%5D" in repo.github.asked[-1]


# --- the workflows ---


def test_only_a_push_to_main_reaches_the_runner_and_its_secrets(tmp_path: Path) -> None:
    out = render(tmp_path / "p", stacks=["deploy", "ansible", "python"], deploy_runner="estate")
    workflows = {}
    for path in (out / ".github" / "workflows").glob("*.yml"):
        workflow = load(path)
        assert isinstance(workflow, dict)
        workflows[path.name] = workflow
    own = {
        (name, job)
        for name, workflow in workflows.items()
        for job, spec in workflow["jobs"].items()
        if "uses" not in spec and spec["runs-on"] != "ubuntu-latest"
    }
    assert own == {("cd.yml", "deploy")}
    cd = workflows["cd.yml"]
    assert cd.get("on", cd.get(True)) == {"push": {"branches": ["main"]}}
    assert cd["concurrency"] == {"group": "cd", "cancel-in-progress": False}
    # off: every job is skipped, so nothing waits and nothing is red
    assert all("vars.DEPLOY_FROM != ''" in job["if"] for job in cd["jobs"].values())
    deploy = cd["jobs"]["deploy"]
    assert deploy["runs-on"] == ["self-hosted", "estate"]
    assert deploy["environment"] == "deploy"
    assert deploy["permissions"] == {"contents": "read"}
    settings = json.loads((out / ".github" / "repo-settings.json").read_text())
    assert settings["environments"]["deploy"] == {"branches": ["main"]}
    secret = [
        (name, job)
        for name, workflow in workflows.items()
        for job, spec in workflow["jobs"].items()
        if re.search(r"secrets\.(DEPLOY_SSH_KEY|OP_SERVICE_ACCOUNT_TOKEN)", json.dumps(spec))
    ]
    assert secret == [("cd.yml", "deploy")]
    # the guard against an old re-run comes before the first secret, and the key always goes
    steps = deploy["steps"]
    guard = next(i for i, s in enumerate(steps) if "cd.py newest" in s.get("run", ""))
    assert "secrets." not in json.dumps(steps[: guard + 1])
    assert steps[-1]["if"] == "always()"
    assert "rm -f" in steps[-1]["run"]
    for name, workflow in workflows.items():
        if name in {"cd.yml", "deploy.yml"}:
            for job in workflow["jobs"].values():
                for step in job.get("steps", []):
                    assert "${{" not in step.get("run", ""), "an expression in a script injects"
    assert 'privileged_labels = ["lab", "estate"]' in json.dumps(
        workflows["runner-guards.yml"]
    ).replace("\\", "")


@pytest.mark.parametrize("label", ["ubuntu-latest", "self-hosted", "isolated", "a b", "x]"])
def test_the_runner_has_a_label_of_its_own(tmp_path: Path, label: str) -> None:
    with pytest.raises(ValueError, match="deploy_runner"):
        render(tmp_path / "p", stacks=["deploy"], deploy_runner=label)
