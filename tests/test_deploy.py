"""The deploy stack's decisions (template/deploy/cd.py), on a real git repo and a pretend GitHub.

What a deploy itself does, with a real ansible-playbook, is tests/test_e2e.py::test_deploy.
"""

import importlib.util
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType

import pytest

from tests.kit.files import load
from tests.kit.gate import assert_lint_clean
from tests.kit.render import commit, git, render

HELLO, PROD = "deploy/apps/hello-dev.yml", "deploy/apps/hello-prod.yml"
BOTH = "hello-dev hello-prod"
LATER = "e" * 40  # the commit of the newest run
APPROVAL = {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews_on_push": True,
    "require_last_push_approval": True,
}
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
    # heads of the runs that succeeded, newest first
    deployed: list[str] = field(default_factory=list)
    overtaken: list[str] = field(
        default_factory=list
    )  # those that deployed nothing: main had moved
    main: str = "identical"  # main's newest commit, seen from the one that is asked about
    ahead: int = 1  # by how many commits, when it is ahead; the API lists one, LATER
    # cd.yml's runs on main; the one that asks is 7
    runs: list[tuple[int, str]] = field(default_factory=lambda: [(7, "its own")])
    pulls: dict[str, list[dict[str, object]]] = field(default_factory=dict)  # by commit
    issues: list[dict[str, object]] = field(default_factory=list)
    rules: list[dict[str, object]] = field(  # that apply to main
        default_factory=lambda: [{"type": "pull_request", "parameters": APPROVAL}]
    )
    broken: bool = False
    silent: str = ""  # what it alone does not answer
    asked: list[str] = field(default_factory=list)
    sent: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    def answer(self, path: str) -> object:
        if "/actions/workflows/cd.yml/runs" in path and "status=" not in path:
            return {"workflow_runs": [{"id": n, "head_sha": sha} for n, sha in self.runs]}
        if "/actions/workflows/cd.yml/runs" in path:
            runs = enumerate(self.deployed)
            return {"workflow_runs": [{"id": number, "head_sha": sha} for number, sha in runs]}
        if found := re.search(r"/actions/runs/(\d+)/jobs", path):
            done = self.deployed[int(found[1])] not in self.overtaken
            last = {"name": "deployed", "conclusion": "success" if done else "skipped"}
            return {"jobs": [{"name": "plan", "conclusion": "success"}, last]}
        if "/compare/" in path:
            ahead = [{"sha": LATER}] if self.main == "ahead" else []
            return {"status": self.main, "total_commits": self.ahead, "commits": ahead}
        if found := re.search(r"/commits/(\w+)/pulls", path):
            return self.pulls.get(found[1], [pull(found[1])])
        return self.rules if "/rules/branches/main" in path else self.issues


def pull(commit: str, **other: object) -> dict[str, object]:
    """A pull request that was merged into main as ``commit``."""
    base = {"ref": "main", "repo": {"full_name": "o/r"}}
    merged = {"merged_at": "2026-12-25T00:00:00Z", "merge_commit_sha": commit, "base": base}
    return merged | other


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
            if state.silent and state.silent in self.path:
                self.send_error(403)
            else:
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
    script = out / "deploy" / "cd.py"
    assert "PATIENCE = (5, 15)" in script.read_text()
    script.write_text(script.read_text().replace("PATIENCE = (5, 15)", "PATIENCE = (0, 0)"))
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
    assert "branch=main&event=push&status=success" in " ".join(repo.github.asked)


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


def test_after_a_forced_push_deploy_from_is_the_base(repo: Repo) -> None:
    repo.github.deployed = ["1" * 40]  # of the history that is gone
    start = repo.edit(HELLO)
    repo.edit(PROD)
    assert repo.planned(DEPLOY_FROM=start) == "hello-prod"
    done = repo.cd("plan", "--live", DEPLOY_FROM="2" * 40)
    assert done.returncode == 1
    assert "set DEPLOY_FROM to the commit that is live" in done.stderr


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


def output(repo: Repo) -> str:
    path = repo.path.parent / "output"
    return path.read_text() if path.exists() else ""


def test_an_old_commit_never_goes_over_a_newer_one(repo: Repo) -> None:
    repo.edit(HELLO)
    repo.github.main = "ahead"
    repo.github.runs.insert(0, (8, LATER))
    # "Re-run failed jobs" runs the deploy job alone, on its old plan: the guard is in both
    for action in (("plan", "--live"), ("verify",)):
        done = repo.cd(*action, GITHUB_RUN_ATTEMPT="2")
        assert done.returncode == 1
        assert "re-run the newest" in done.stderr
    assert output(repo) == ""


def test_a_run_that_main_overtook_deploys_nothing_and_is_no_base(repo: Repo) -> None:
    """Its commit's changes are still to be deployed, though GitHub calls the run a success."""
    overtaken = repo.edit(HELLO)
    repo.github.main = "ahead"
    repo.github.runs.insert(0, (8, LATER))
    assert repo.planned() == "superseded"
    done = repo.cd("verify")  # main moved between the plan and the deploy job
    assert done.returncode == 0
    assert "go=" not in output(repo)

    repo.edit("README.md")
    repo.github.main = "identical"
    repo.github.deployed = repo.github.overtaken = [overtaken]
    assert repo.planned() == "hello-dev"


@pytest.mark.parametrize("last", ["queued after it", "created before it"])
def test_a_later_commits_run_overtakes_whatever_its_id(repo: Repo, last: str) -> None:
    """GitHub doesn't promise that two merges' runs are created in the merges' order: by the ids,
    the older commit would be deployed over the newer one."""
    repo.edit(HELLO)
    repo.github.main = "ahead"
    repo.github.runs.append((8 if last == "queued after it" else 6, LATER))
    assert repo.planned() == "superseded"
    assert repo.cd("verify").returncode == 0
    assert "go=" not in output(repo)


def test_a_newer_commit_that_started_no_run_stops_nothing(repo: Repo) -> None:
    """`[skip ci]`: were this run to leave it to the newer one, neither would be deployed."""
    repo.edit(HELLO)
    repo.github.main = "ahead"
    repo.github.runs.append((8, "f" * 40))  # an earlier commit's
    assert repo.planned() == "hello-dev"
    assert repo.cd("verify").returncode == 0
    assert output(repo).endswith("go=yes\n")


@pytest.mark.parametrize("missing", ["its own run", "a later commit"])
def test_when_a_later_run_cannot_be_ruled_out_the_run_fails(repo: Repo, missing: str) -> None:
    repo.edit(HELLO)
    repo.github.main = "ahead"
    if missing == "its own run":
        repo.github.runs.clear()
    else:
        repo.github.ahead = 101
    for action in (("plan", "--live"), ("verify",)):
        done = repo.cd(*action)
        assert done.returncode == 1
        assert "don't show whether a later commit has a run" in done.stderr
    assert output(repo) == ""


def test_the_newest_run_may_be_run_again(repo: Repo) -> None:
    repo.edit(HELLO)
    assert repo.planned(GITHUB_RUN_ATTEMPT="2") == "hello-dev"
    assert repo.cd("verify", GITHUB_RUN_ATTEMPT="2").returncode == 0
    assert output(repo).endswith("go=yes\n")


# --- provenance: only what a pull request merged into main ---


@pytest.mark.parametrize("where", ["behind", "diverged"])
def test_a_commit_that_is_not_on_main_is_refused(repo: Repo, where: str) -> None:
    repo.edit(HELLO)
    repo.github.main = where
    for action in (("plan", "--live"), ("verify",)):
        done = repo.cd(*action)
        assert done.returncode == 1
        assert "is not on main" in done.stderr
    assert output(repo) == ""


OTHER = "0" * 40
NOT_MERGED = {
    "no pull request": None,
    "still open": {"merged_at": None},
    "merged as another commit": {"merge_commit_sha": OTHER},
    "into another branch": {"base": {"ref": "dev", "repo": {"full_name": "o/r"}}},
    "in another repo": {"base": {"ref": "main", "repo": {"full_name": "o/fork"}}},
}


@pytest.mark.parametrize("other", NOT_MERGED.values(), ids=NOT_MERGED)
def test_a_commit_no_pull_request_was_merged_as_is_refused(
    repo: Repo, other: dict[str, object] | None
) -> None:
    """The deploy job asks about its own commit; the plan about every one since the last deploy, as
    they are all in what it deploys."""
    pushed = repo.edit("README.md")
    repo.github.pulls[pushed] = [] if other is None else [pull(pushed, **other)]
    done = repo.cd("verify")
    assert done.returncode == 1
    assert "is not the merge of a pull request" in done.stderr
    repo.edit(HELLO)
    done = repo.cd("plan", "--live")
    assert done.returncode == 1
    assert pushed in done.stderr
    assert output(repo) == ""
    # looked at by a person and named as the start, it is no longer in the way
    assert repo.planned(DEPLOY_FROM=pushed) == "hello-dev"


def test_verify_fails_when_github_does_not_answer(repo: Repo) -> None:
    repo.github.broken = True
    assert repo.cd("verify").returncode == 1
    assert output(repo) == ""


NO_APPROVAL = {
    "no rule": [],
    "other rules only": [{"type": "deletion"}, {"type": "required_status_checks"}],
    "no approval": [APPROVAL | {"required_approving_review_count": 0}],
    "kept after a push": [APPROVAL | {"dismiss_stale_reviews_on_push": False}],
    "by whoever pushed last": [APPROVAL | {"require_last_push_approval": False}],
    "a rule that does not say who": [
        {name: value for name, value in APPROVAL.items() if name != "require_last_push_approval"}
    ],
    "each half in another rule": [
        APPROVAL | {"required_approving_review_count": 0},
        APPROVAL | {"dismiss_stale_reviews_on_push": False},
    ],
}


@pytest.mark.parametrize("rules", NO_APPROVAL.values(), ids=NO_APPROVAL)
def test_nothing_is_deployed_unless_main_wants_an_approval(
    repo: Repo, rules: list[dict[str, object]]
) -> None:
    """The question of step 4 of "Turning CD on", asked again by every deploy."""
    assert repo.cd("verify").returncode == 0
    assert output(repo) == "go=yes\n"
    (repo.path.parent / "output").unlink()
    repo.github.rules = [
        rule if "type" in rule else {"type": "pull_request", "parameters": rule} for rule in rules
    ]
    done = repo.cd("verify")
    assert done.returncode == 1
    assert "no rule on main wants an approval" in done.stderr
    assert output(repo) == ""


def test_verify_fails_when_the_rules_cannot_be_read(repo: Repo) -> None:
    repo.github.silent = "/rules/"
    done = repo.cd("verify")
    assert done.returncode == 1
    assert "asking GitHub for rules/branches/main failed" in done.stderr
    assert output(repo) == ""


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


def test_a_file_that_leaves_its_unit_is_deployed(repo: Repo) -> None:
    """The gate makes one merge of a file's removal and its pattern's: nothing matches it then."""
    toml = repo.path / "deploy" / "deploy.toml"
    seeded = toml.read_text()
    a, b = "deploy/files/a.conf", "deploy/files/b.conf"

    def paths(names: str, manual: str = "") -> str:
        text = seeded.replace('stage = "prod"', f'stage = "prod"\npaths = [{names}]')
        return text.replace("manual = []", f"manual = [{manual}]")

    both: dict[str, str | None] = {
        "deploy/deploy.toml": paths('"files/a.conf", "files/b.conf"'),
        a: "x",
        b: "x",
    }
    repo.github.deployed = [repo.commit(both)]
    repo.commit({"deploy/deploy.toml": paths('"files/a.conf"'), b: None})
    assert repo.cd("check").returncode == 0
    assert repo.planned() == "hello-prod"

    repo.github.deployed = [git(repo.path, "rev-parse", "HEAD").strip()]
    repo.commit({a: "changed"})  # its deploy failed
    repo.commit({"deploy/deploy.toml": paths("", '"files/a.conf"')})
    assert repo.planned() == "hello-prod"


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


RUNNER = "[self-hosted, deploy]"


def workflow(on: str, runs_on: str = RUNNER) -> str:
    return f"name: x\non: {on}\njobs:\n  a:\n    runs-on: {runs_on}\n    steps: [{{run: id}}]\n"


@pytest.mark.parametrize(
    "runs_on",
    [
        RUNNER,
        "deploy",
        "DEPLOY",
        "self-hosted",
        "{group: x}",
        "{group: x, labels: [ubuntu-latest]}",
        "${{ inputs.x }}",
        "[ubuntu-latest, deploy]",
        "ubuntu-deploy",
        "[]",
    ],
)
def test_the_gate_leaves_every_runner_but_githubs_to_cd(repo: Repo, runs_on: str) -> None:
    """On a push to main too: LABTRIGGER-01 lets that one through."""
    path = repo.path / ".github" / "workflows" / "other.yaml"
    path.write_text(workflow("{push: {branches: [main]}}", runs_on))
    done = repo.cd("check")
    assert done.returncode == 1
    assert "other.yaml: job 'a': runs-on must be a literal GitHub-hosted label" in done.stderr


@pytest.mark.parametrize(
    "runs_on",
    [
        "ubuntu-latest",
        "[ubuntu-24.04-arm]",
        "windows-2025",
        "macos-15-intel",
        "macos-latest-xlarge",
    ],
)
def test_the_gate_lets_githubs_runners_through(repo: Repo, runs_on: str) -> None:
    path = repo.path / ".github" / "workflows" / "other.yml"
    path.write_text(workflow("{workflow_dispatch: }", runs_on))
    assert repo.cd("check").returncode == 0


def test_the_gate_leaves_cds_runner_to_its_deploy_job(repo: Repo) -> None:
    path = repo.path / ".github" / "workflows" / "cd.yml"
    path.write_text(path.read_text() + f"  another:\n    runs-on: {RUNNER}\n")
    done = repo.cd("check")
    assert done.returncode == 1
    assert "cd.yml: job 'another': runs-on" in done.stderr


PUSH = "  push:\n    branches: [main]\n"


@pytest.mark.parametrize(
    "triggers",
    [
        PUSH + "    tags: ['v*']\n",
        PUSH.replace("[main]", "[main, dev]"),
        "  push:\n",
        PUSH + "  repository_dispatch:\n",
        PUSH + "  workflow_run:\n    workflows: [core]\n",
        PUSH + "  workflow_dispatch:\n",
        PUSH + "  schedule:\n    - cron: '0 0 * * *'\n",
        PUSH + "  pull_request:\n",
    ],
)
def test_the_gate_keeps_cd_to_a_push_to_main(repo: Repo, triggers: str) -> None:
    """What a leaked key that can write the contents can start: tags, branches, dispatches."""
    path = repo.path / ".github" / "workflows" / "cd.yml"
    text = path.read_text()
    assert PUSH in text
    path.write_text(text.replace(PUSH, triggers))
    done = repo.cd("check")
    assert done.returncode == 1
    assert "cd.yml: it must start on a push to main" in done.stderr


# --- the repository that git reads ---


@pytest.mark.parametrize("linked", [False, True], ids=["checkout", "linked-worktree"])
def test_git_reads_the_checkouts_own_repository_only(
    repo: Repo, tmp_path: Path, *, linked: bool
) -> None:
    files = {"HEAD": "ref: refs/heads/other\n", "config": "[test]\n\tother = yes\n"}
    files |= {"refs/keep": "", "objects/keep": ""}
    repo.commit({f"deploy/{name}": text for name, text in files.items()})
    root = repo.path
    if linked:
        root = tmp_path / "linked"
        git(repo.path, "worktree", "add", "--quiet", str(root))

    def ask(*args: str) -> subprocess.CompletedProcess[str]:
        code = "import sys, cd; print(cd.git(*sys.argv[1:]), end='')"
        return subprocess.run(
            [sys.executable, "-c", code, *args],
            cwd=root / "deploy",
            capture_output=True,
            text=True,
            check=False,
        )

    where = ("rev-parse", "--absolute-git-dir")
    assert ask(*where).stdout == git(root, *where)
    assert "test.other" not in ask("config", "--list").stdout
    assert ask("ls-files", "deploy.toml").stdout == "deploy.toml\n"  # still relative to deploy/
    (root / ".git").rename(tmp_path / "gone")
    done = ask(*where)
    assert done.returncode != 0
    assert "git rev-parse failed" in done.stderr


# --- what lies around in the checkout ---


def importable(repo: Repo) -> subprocess.CompletedProcess[str]:
    argv = [sys.executable, "-I", "deploy/importable.py"]
    return subprocess.run(argv, cwd=repo.path, capture_output=True, text=True, check=False)


@pytest.mark.parametrize(
    "name",
    [
        "json.py",
        "yaml.pyc",
        "tomllib.cpython-314-darwin.so",
        "library/ping.py",
        "library/__pycache__/ping.py",
        "collections/x.py",  # ignored by git
        "a\nb.py",
    ],
)
def test_an_untracked_file_that_python_would_load_is_refused(repo: Repo, name: str) -> None:
    assert importable(repo).returncode == 0
    path = repo.path / "deploy" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    done = importable(repo)
    assert done.returncode == 1
    assert ascii(f"deploy/{name}") in done.stderr


def test_what_hides_such_a_file_is_refused_too(repo: Repo, tmp_path: Path) -> None:
    link = repo.path / "deploy" / "json"
    link.symlink_to(tmp_path)
    assert importable(repo).returncode == 1
    link.unlink()
    git(repo.path, "init", "--quiet", "deploy/nested")
    commit(repo.path / "deploy" / "nested", "x")
    assert importable(repo).returncode == 1
    shutil.rmtree(repo.path / "deploy" / "nested")

    # a new play, and what the devcontainer's Python compiled, are no reason to stop
    (repo.path / "deploy" / "playbooks" / "new.yml").touch()
    compiled = repo.path / "deploy" / "__pycache__"
    compiled.mkdir()
    (compiled / "play.cpython-314.pyc").touch()
    assert importable(repo).returncode == 0
    (repo.path / ".git").rename(tmp_path / "gone")  # git can't say
    assert importable(repo).returncode == 1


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


@pytest.mark.parametrize(
    ("unit", "step"),
    [
        ("", ""),
        ("hello-prod", ""),
        ("", "apply"),
        ("hello-prod", "apply`\n@someone"),
        ("hello-prod\n", "apply"),
        ("[x](https://x.example)", "apply"),
        ("hello-prod", "a" * 41),
    ],
)
def test_a_unit_or_step_that_is_no_name_is_not_repeated(repo: Repo, unit: str, step: str) -> None:
    assert repo.cd("report", FAILED_UNIT=unit, FAILED_STEP=step).returncode == 0
    _, body = repo.github.sent.pop()
    assert "outside a unit's steps" in body["body"]
    assert not [text for text in (unit, step) if text and f"{text.strip()}`" in body["body"]]
    assert "someone" not in body["body"]
    assert "x.example" not in body["body"]


def test_a_failed_unit_is_named_when_this_commits_units_cant_be_read(repo: Repo) -> None:
    """A deploy service may have deployed a newer commit than the one that started the run."""
    (repo.path / "deploy" / "deploy.toml").write_text("[")
    assert repo.cd("report", FAILED_UNIT="new-unit", FAILED_STEP="proof").returncode == 0
    assert "Unit `new-unit` failed at its proof." in repo.github.sent.pop()[1]["body"]


# --- the workflows ---


def test_with_a_deploy_service_cd_only_asks_for_a_deploy(tmp_path: Path, github: GitHub) -> None:
    out = render(tmp_path / "p", stacks=["deploy"], deploy_service=True)
    commit(out)
    assert_lint_clean(out)  # no tier renders this answer
    cd = load(out / ".github" / "workflows" / "cd.yml")
    assert isinstance(cd, dict)
    assert cd.get("on", cd.get(True)) == {"push": {"branches": ["main"]}}
    assert cd["concurrency"] == {"group": "cd", "cancel-in-progress": False}
    assert all("vars.DEPLOY_FROM != ''" in job["if"] for job in cd["jobs"].values())
    outputs = {name: f"${{{{ steps.deploy.outputs.{name} }}}}" for name in ("unit", "step")}
    # all of the job: no checkout, no secret, no environment, no permission
    assert cd["jobs"].pop("apply") == {
        "if": "vars.DEPLOY_FROM != ''",
        "runs-on": ["self-hosted", "deploy"],
        "timeout-minutes": 300,
        "permissions": {},
        "outputs": outputs,
        "steps": [{"id": "deploy", "run": 'deploy-client "${GITHUB_REPOSITORY#*/}"'}],
    }
    (report,) = cd["jobs"].values()
    assert report["runs-on"] == "ubuntu-latest"
    assert report["steps"][-1]["run"] == "python3 deploy/cd.py report"
    assert report["steps"][-1]["env"] == {
        "FAILED_UNIT": "${{ needs.apply.outputs.unit }}",
        "FAILED_STEP": "${{ needs.apply.outputs.step }}",
        "GITHUB_TOKEN": "${{ github.token }}",
    }
    assert "secrets." not in json.dumps(cd)

    (out / "deploy" / "uv.lock").write_text(LOCK.format(core="2.21.1", lint="26.1", jinja="3.1"))
    repo = Repo(out, github, commit(out))
    assert repo.cd("check").returncode == 0
    path = out / ".github" / "workflows" / "other.yml"
    path.write_text(workflow("{pull_request: }"))
    assert "other.yml: job 'a'" in repo.cd("check").stderr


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
    assert own == {("cd.yml", "apply")}
    cd = workflows["cd.yml"]
    assert cd.get("on", cd.get(True)) == {"push": {"branches": ["main"]}}
    assert cd["concurrency"] == {"group": "cd", "cancel-in-progress": False}
    # off: every job is skipped, so nothing waits and nothing is red
    assert all("vars.DEPLOY_FROM != ''" in job["if"] for job in cd["jobs"].values())
    deploy = cd["jobs"]["apply"]
    assert deploy["runs-on"] == ["self-hosted", "estate"]
    assert deploy["environment"] == "deploy"
    reads = ("actions", "contents", "pull-requests")
    assert deploy["permissions"] == dict.fromkeys(reads, "read")
    settings = json.loads((out / ".github" / "repo-settings.json").read_text())
    assert settings["environments"]["deploy"] == {"branches": ["main"]}
    secret = [
        (name, job)
        for name, workflow in workflows.items()
        for job, spec in workflow["jobs"].items()
        if re.search(r"secrets\.(DEPLOY_SSH_KEY|OP_SERVICE_ACCOUNT_TOKEN)", json.dumps(spec))
    ]
    assert secret == [("cd.yml", "apply")]
    # each secret is one step's alone, those come after the check of the commit and only if it said
    # so, and the key always goes
    steps = deploy["steps"]
    guard = next(i for i, s in enumerate(steps) if s.get("run") == "make deploy-verify")
    assert steps[guard]["id"] == "verify"
    secret_steps = [(i, s) for i, s in enumerate(steps) if "secrets." in json.dumps(s)]
    assert [sorted(s["env"]) for _, s in secret_steps] == [
        ["DEPLOY_SSH_KEY"],
        ["ANSIBLE_PRIVATE_KEY_FILE", "OP_SERVICE_ACCOUNT_TOKEN", "UNIT"],
    ]
    for number, step in secret_steps:
        assert number > guard
        assert step["if"] == "steps.verify.outputs.go == 'yes'"
    assert "env" not in deploy
    assert steps[-1]["if"] == "always()"
    assert steps[-1]["run"] == (
        'rm -rf "$RUNNER_TEMP/deploy_key" "$RUNNER_TEMP/deploy" logs/ansible-runs'
    )
    # what the next plan looks for in a run: cd.py's DEPLOYED
    assert "needs.apply.outputs.result == 'success'" in cd["jobs"]["deployed"]["if"]
    assert deploy["outputs"]["result"] == "${{ steps.deploy.outcome }}"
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


# --- the runner's own guard ---

RUNNING = {
    "GITHUB_REPOSITORY": "Richard-Lynch/demo-proj",
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_WORKFLOW_REF": "Richard-Lynch/demo-proj/.github/workflows/cd.yml@refs/heads/main",
}
WORKFLOW = "Richard-Lynch/demo-proj/.github/workflows/"
REFUSED = {
    "a pull request": {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REF": "refs/pull/1/merge",
        "GITHUB_WORKFLOW_REF": f"{WORKFLOW}cd.yml@refs/pull/1/merge",
    },
    "an edited cd.yml on a branch": {
        "GITHUB_REF": "refs/heads/x",
        "GITHUB_WORKFLOW_REF": f"{WORKFLOW}cd.yml@refs/heads/x",
    },
    "another workflow on main": {"GITHUB_WORKFLOW_REF": f"{WORKFLOW}x.yml@refs/heads/main"},
    "a schedule": {"GITHUB_EVENT_NAME": "schedule"},
    "another repo": {
        "GITHUB_REPOSITORY": "Richard-Lynch/other",
        "GITHUB_WORKFLOW_REF": "Richard-Lynch/other/.github/workflows/cd.yml@refs/heads/main",
    },
    "nothing said": dict.fromkeys(RUNNING, ""),
}
# As the runner's worker does: the hook, then the job's `if: always()` step whatever the hook said.
WORKER = """
import pathlib, subprocess, sys
subprocess.run(["sh", sys.argv[1]], check=False)
pathlib.Path(sys.argv[2]).touch()
"""


def work(rendered: Path, tmp_path: Path, **env: str) -> tuple[int, bool]:
    """A worker's exit code with the hook, and whether it got to the job's step."""
    hook, step = rendered / "deploy" / "runner" / "only-cd.sh", tmp_path / "step"
    argv = [sys.executable, "-c", WORKER, str(hook), str(step)]
    done = subprocess.run(argv, env=os.environ | env, check=False, timeout=30, capture_output=True)
    return done.returncode, step.exists()


def test_the_runner_takes_cd_on_main(rendered: Path, tmp_path: Path) -> None:
    assert work(rendered, tmp_path, **RUNNING) == (0, True)


@pytest.mark.parametrize("other", REFUSED.values(), ids=REFUSED)
def test_a_refused_job_loses_its_worker(
    rendered: Path, tmp_path: Path, other: dict[str, str]
) -> None:
    """A hook that only failed would leave the `if: always()` steps to run."""
    assert work(rendered, tmp_path, **RUNNING | other) == (-signal.SIGKILL, False)


# --- the credentials ---


@pytest.fixture
def play(repo: Repo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    """deploy/play.py, with a credentials file and a key that it accepts."""
    monkeypatch.syspath_prepend(str(repo.path / "deploy"))
    spec = importlib.util.spec_from_file_location("play", repo.path / "deploy" / "play.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "play", module)
    spec.loader.exec_module(module)
    key, secrets = tmp_path / "key", tmp_path / "config" / "deploy.env"
    key.touch()
    secrets.parent.mkdir()
    secrets.write_text(f"ANSIBLE_PRIVATE_KEY_FILE='{key}'\nOP_SERVICE_ACCOUNT_TOKEN='a b'\n")
    secrets.chmod(0o600)
    for name in ("IN_DEVCONTAINER", "GITHUB_ACTIONS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEPLOY_CREDENTIALS", str(secrets))
    monkeypatch.setenv("DEPLOY_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("ANSIBLE_COLLECTIONS_PATH", "/inherited")
    return module


def test_the_credentials_and_collections_are_outside_the_checkout(
    play: ModuleType, tmp_path: Path
) -> None:
    env = play.credentials()
    assert "a b" in env.values()
    assert Path(env["ANSIBLE_COLLECTIONS_PATH"]).is_relative_to(tmp_path / "state")


def test_no_key_of_an_ssh_agent_is_offered(play: ModuleType) -> None:
    """The owner's agent may hold keys of their own, which a deploy has no use for."""
    args = shlex.split(play.credentials()["ANSIBLE_SSH_ARGS"])
    options = {value for flag, value in itertools.pairwise(args) if flag == "-o"}
    assert {"IdentitiesOnly=yes", "IdentityAgent=none"} <= options


def test_credentials_that_others_can_read_are_refused(
    play: ModuleType, repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = tmp_path / "config" / "deploy.env"
    secrets.chmod(0o640)
    with pytest.raises(play.Refused, match="chmod 600"):
        play.credentials()
    secrets.chmod(0o600)

    # in the checkout, by its own path and behind a link that is outside
    inside = repo.path / "deploy" / "deploy.env"
    secrets.rename(inside)
    link = tmp_path / "link.env"
    link.symlink_to(inside)
    for place in (inside, link):
        monkeypatch.setenv("DEPLOY_CREDENTIALS", str(place))
        with pytest.raises(play.Refused, match="which the devcontainer can read"):
            play.credentials()

    # a worktree's main checkout is mounted there too
    inside.rename(secrets)
    monkeypatch.setenv("DEPLOY_CREDENTIALS", str(secrets))
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)
    monkeypatch.setattr(play, "git", lambda *_: str(main / ".git"))
    (tmp_path / "key").rename(main / "key")
    secrets.write_text(f"ANSIBLE_PRIVATE_KEY_FILE='{main}/key'\nOP_SERVICE_ACCOUNT_TOKEN=x\n")
    with pytest.raises(play.Refused, match=r"ANSIBLE_PRIVATE_KEY_FILE: .* is inside"):
        play.credentials()


# --- a run's own directory, and what GitHub Actions gets to see ---


@dataclass
class Run:
    """`python deploy/play.py` with a pretend ansible-playbook: sh, in the directory ``seen``."""

    repo: Repo
    seen: Path

    def start(self, script: str, **env: str) -> subprocess.Popen[str]:
        for name, text in (("ansible-galaxy", "exit 0"), ("ansible-playbook", script)):
            path = self.seen / "bin" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"#!/bin/sh\n{textwrap.dedent(text)}\n")
            path.chmod(0o700)
        base = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        ours = {
            "PATH": f"{self.seen / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "PLAYBOOK": "deploy/playbooks/hello.yml",
            "SEEN": str(self.seen),
        }
        return subprocess.Popen(
            [sys.executable, "deploy/play.py"],
            cwd=self.repo.path,
            env=base | ours | env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def left(self) -> list[Path]:
        """What is still there of the runs' directories."""
        return list((self.seen.parent / "state").glob("tmp-*"))


@pytest.fixture
def run(play: ModuleType, repo: Repo, tmp_path: Path) -> Run:
    assert play  # its credentials and environment
    (tmp_path / "seen").mkdir()
    return Run(repo, tmp_path / "seen")


LOOK = """
    echo "$DEPLOY_TMP" > "$SEEN/tmp"
    ls -ld "$DEPLOY_TMP" > "$SEEN/mode"
    echo "$OP_CREDENTIALS_CACHE_FILE" > "$SEEN/cache"
    echo secret > "$OP_CREDENTIALS_CACHE_FILE"
"""


@pytest.mark.parametrize("code", [0, 2, 4], ids=["success", "failure", "unreachable"])
def test_a_run_has_a_private_directory_that_goes_with_it(run: Run, code: int) -> None:
    recap = "echo 'PLAY RECAP ***'; echo 'h : ok=1 changed=0 unreachable=0 failed=0 '"
    process = run.start(f"{LOOK}\n{recap}; exit {code}")
    said, _ = process.communicate(timeout=60)
    assert process.returncode == (1 if code else 0), said
    directory = Path((run.seen / "tmp").read_text().strip())
    cache = Path((run.seen / "cache").read_text().strip())
    assert cache.parent == directory
    assert not cache.exists()
    assert (run.seen / "mode").read_text().startswith("drwx------")
    assert directory.parent == run.seen.parent / "state"
    assert not directory.is_relative_to(run.repo.path)
    assert not directory.exists()
    assert run.left() == []


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_signal_ends_the_play_and_removes_the_directory(run: Run, number: int) -> None:
    process = run.start(f'{LOOK}\necho $$ > "$SEEN/new"; mv "$SEEN/new" "$SEEN/pid"; exec sleep 60')
    pid = run.seen / "pid"
    deadline = time.monotonic() + 30
    while not pid.exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert len(run.left()) == 1
    cache = Path((run.seen / "cache").read_text().strip())
    assert cache.is_file()
    process.send_signal(number)
    process.communicate(timeout=30)
    assert process.returncode == 128 + number
    assert not cache.exists()
    assert run.left() == []
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


ITEM = {
    "id": "x",
    "fields": [
        {"id": "password", "value": 'it\'s "planted"'},
        {"id": "key", "value": "-----BEGIN-----\n  second line\n"},
        {"id": "code", "type": "OTP", "value": "otpauth://x", "totp": "123456"},
        {"id": "pin", "value": "12"},
        {"id": "empty"},
    ],
}


def test_what_op_answered_is_masked_in_actions_alone(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real `op` gets the arguments and the play its answer and exit code, as they are."""
    answer = tmp_path / "answer.json"
    answer.write_text(json.dumps(ITEM, indent=2))
    op = run.seen / "bin" / "op"
    op.parent.mkdir()
    op.write_text(
        f"#!/bin/sh\necho \"$*\" >> '{run.seen}/asked'\n"
        f"case $1 in item) cat '{answer}';; read) echo read-value;;"
        ' fields) echo \'first-part,"second, ""part"\';;'
        " quoted) echo '\"left-half,right-half\"';; *) exit 7;; esac\n"
    )
    op.chmod(0o700)
    value = 'it\'s "planted"'  # as is, and as YAML, JSON and Python quote it
    lines = [value, "{'a': 'it''s \"planted\"'}", json.dumps(value), repr(value)]
    lines += [r"-----BEGIN-----\n  second line\n", "second line", "code 123456", "pin 12 stays"]
    lines += [json.dumps(json.dumps(value)), json.dumps(repr(value)), "first-part and"]
    lines += ['second, "part', "left-half,right-half"]
    (run.seen / "lines").write_text("\n".join([*lines, "read-value", "PLAY RECAP ***", ""]))
    script = """
        op item get "two words" > "$SEEN/got" || exit 9
        op read op://v/i/f > /dev/null
        op fields > /dev/null
        op quoted > /dev/null
        op nope; echo "op exited $?"
        cat "$SEEN/lines"
        echo 'h : ok=1 changed=0 unreachable=0 failed=0 '
    """
    secrets = ("planted", "BEGIN", "second", "123456", "read-value", "first-part")
    secrets += ("left-half", "right-half")
    process = run.start(script)
    said, _ = process.communicate(timeout=60)
    assert all(secret in said for secret in secrets), said

    for name in ("ANSIBLE_PRIVATE_KEY_FILE", "OP_SERVICE_ACCOUNT_TOKEN"):
        monkeypatch.setenv(name, str(tmp_path / "key"))
    process = run.start(script, GITHUB_ACTIONS="true")
    said, _ = process.communicate(timeout=60)
    assert process.returncode == 0, said
    assert [secret for secret in secrets if secret in said] == []
    assert "{'a': '***'}" in said
    assert "pin 12 stays" in said
    assert "op exited 7" in said
    assert (run.seen / "got").read_text() == answer.read_text()
    assert (run.seen / "asked").read_text().splitlines()[:5] == [
        "item get two words", "read op://v/i/f", "fields", "quoted", "nope",
    ]  # fmt: skip
    assert run.left() == []


def test_a_value_from_the_cache_is_masked_in_a_later_step(
    run: Run, play: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """onepassword_cached asks `op` once in a deploy; the steps after that read its file."""
    fakes = run.seen / "bin"
    fakes.mkdir()
    asks = """if [ -e "$OP_CREDENTIALS_CACHE_FILE" ]; then echo cached; else
        op read op://v/i/f > "$OP_CREDENTIALS_CACHE_FILE"; fi
        cat "$OP_CREDENTIALS_CACHE_FILE\""""
    for name, text in (("op", "echo planted"), ("ansible-playbook", asks)):
        (fakes / name).write_text(f"#!/bin/sh\n{text}\n")
        (fakes / name).chmod(0o700)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    path = f"{fakes}{os.pathsep}{os.environ['PATH']}"
    playbook = run.repo.path / "deploy" / "playbooks" / "hello.yml"
    with play.private_directory(dict(os.environ) | {"PATH": path}) as env:
        for _ in ("reads op", "reads the cache"):
            assert play.run(playbook, env, []).returncode == 0
        assert Path(env["OP_CREDENTIALS_CACHE_FILE"]).read_text() == "planted\n"
    said = capsys.readouterr().out
    assert "cached\n***\n" in said
    assert "planted" not in said
    assert run.left() == []


# --- what Claude Code asks about ---


def test_what_reaches_a_host_or_github_is_behind_a_prompt(tmp_path: Path) -> None:
    out = render(tmp_path / "p", stacks=["deploy"], ask_targets=["seed", "deploy"])
    permissions = json.loads((out / ".claude" / "settings.json").read_text())["permissions"]
    asked = [rule for rule in permissions["ask"] if re.fullmatch(r"Bash\(make [\w-]+ \*\)", rule)]
    names = [
        "seed",
        "deploy",
        "play",
        "repo-apply",
        "bootstrap",
        "bootstrap-local",
        "bootstrap-public",
    ]
    assert asked == [f"Bash(make {name} *)" for name in names]
    assert permissions["ask"][-1] == "Bash(uv run *deploy/*)"
    assert {"Read(~/.config/demo-proj/**)", "Read(./**/*.env)"} <= set(permissions["deny"])
