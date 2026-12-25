"""The publish job of a collection's ansible-release.yml, against a pretend GitHub and Galaxy.

A tag and a Galaxy version can't be taken back, so nothing that can still be refused comes after one
(https://github.com/Richard-Lynch/template-core/issues/409). No docker, no network.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit.files import load
from tests.kit.render import render

SHA, OTHER = "a" * 40, "b" * 40
TARBALL = "richard_lynch-demo-1.2.3.tar.gz"
DIGEST = hashlib.sha256(b"tarball").hexdigest()
# curl, gh, jq and sleep: what they did is in `did`, what they answer in the world's other keys.
PRETEND = """\
import json, os, pathlib, sys
name, argv = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
path = pathlib.Path(os.environ["WORLD"])
world = json.loads(path.read_text())
line = " ".join(argv)
code = 0
def galaxy(url):
    if url.endswith("/api/"):
        return 200 if "Token " + world["key"] in line else 401
    if world["down"]:
        return 503
    return 200 if world["galaxy"] else 404
if name == "curl" and "/artifacts/collections/" in line:
    if world["upload"]:
        world["did"].append("upload")
        world["galaxy"] = world["serves"]
    else:
        code = 22
elif name == "curl":
    out = argv[argv.index("-o") + 1]
    if out != "/dev/null":
        pathlib.Path(out).write_text(json.dumps(world["galaxy"]))
    print(galaxy(argv[-1]), end="")
elif name == "jq":
    print(json.loads(pathlib.Path(argv[-1]).read_text()))
elif name == "gh" and "matching-refs" in line:
    assert '.ref == "refs/tags/v1.2.3"' in line  # the address also finds v1.2.30
    print("refs/tags/v1.2.3" if world["tag"] else "", end="")
elif name == "gh" and "/git/refs" in line:
    if world["may_tag"] in ("anyone", os.environ["GH_TOKEN"]):
        world["did"].append("tag")
        world["tag"] = argv[-1].removeprefix("sha=")
    else:
        code = 1
elif name == "gh" and "/commits/tags/" in line:
    print(world["tag"])
elif name == "gh" and argv[:2] == ["release", "create"]:
    assert "--verify-tag" in argv
    assert world["may_tag"] in ("anyone", os.environ["GH_TOKEN"])
    world["did"].append("release")
path.write_text(json.dumps(world))
sys.exit(code)
"""


class Release:
    """One run of the job: the world it meets, and its environment's App and key."""

    def __init__(self, out: Path, scratch: Path) -> None:
        workflow = load(out / ".github" / "workflows" / "ansible-release.yml")
        assert isinstance(workflow, dict)
        self.job = workflow["jobs"]["publish"]
        self.scratch = scratch
        self.values = {"secrets.GALAXY_API_KEY": "good", "vars.RELEASE_APP_ID": "1"}
        self.world: dict[str, object] = {
            "did": [], "key": "good", "serves": DIGEST, "galaxy": None, "down": False,
            "upload": True, "tag": None, "may_tag": "app",
        }  # fmt: skip
        (scratch / "bin").mkdir()
        for name in ("curl", "gh", "jq", "sleep"):
            program = scratch / "bin" / name
            program.write_text(f"#!{sys.executable}\n{PRETEND}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
        (scratch / "dist").mkdir()
        (scratch / "dist" / TARBALL).write_bytes(b"tarball")
        (scratch / "dist" / "sha256").write_text(f"{DIGEST}  {TARBALL}\n")

    def value(self, text: str) -> str:
        """``text`` with its `${{ }}` expressions answered: the first of `a || b` that is set."""

        def answer(found: re.Match[str]) -> str:
            for term in found.group(1).split("||"):
                name = term.strip()
                if got := name.strip("'") if name.startswith("'") else self.values.get(name, ""):
                    return got
            return ""

        return re.sub(r"\$\{\{ (.*?) \}\}", answer, text)

    def runs(self, step: dict[str, str]) -> bool:
        name, operator, want = step.get("if", "x == ''").split(" ")
        return (self.values.get(name, "") == want.strip("'")) is (operator == "==")

    def run(self) -> tuple[list[str], str]:
        """What was done to GitHub and Galaxy, in order, and what a failing step said."""
        world, output = self.scratch / "world.json", self.scratch / "output"
        world.write_text(json.dumps(self.world))
        output.write_text("")
        self.values |= {"github.token": "job", "steps.app.outputs.token": ""}
        self.values |= {
            f"needs.build.outputs.{name}": value
            for name, value in {
                "namespace": "richard_lynch", "name": "demo", "version": "1.2.3", "tag": "v1.2.3",
            }.items()
        }  # fmt: skip
        said = ""
        for step in self.job["steps"]:
            if not self.runs(step):
                continue
            if "create-github-app-token" in step.get("uses", ""):
                assert step["with"] == {
                    "app-id": "${{ vars.RELEASE_APP_ID }}",
                    "private-key": "${{ secrets.RELEASE_APP_PRIVATE_KEY }}",
                    "permission-contents": "write",
                }
                self.values["steps.app.outputs.token"] = "app"
            if "run" not in step:
                continue
            given = self.job["env"] | step.get("env", {})
            done = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                cwd=self.scratch / step.get("working-directory", "."),
                env={name: self.value(value) for name, value in given.items()}
                | {
                    "PATH": f"{self.scratch / 'bin'}:{os.environ['PATH']}",
                    "WORLD": str(world),
                    "GITHUB_OUTPUT": str(output),
                    "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_SHA": SHA,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            for line in output.read_text().splitlines():
                name, _, value = line.partition("=")
                self.values[f"steps.galaxy.outputs.{name}"] = value
            if done.returncode:
                said = done.stderr
                break
        self.world = json.loads(world.read_text())
        did = self.world["did"]
        assert isinstance(did, list)
        return did, said


@pytest.fixture(scope="module")
def collection(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return render(tmp_path_factory.mktemp("release") / "demo", stacks=["ansible"])


@pytest.fixture
def release(collection: Path, tmp_path: Path) -> Release:
    return Release(collection, tmp_path)


def test_the_tag_comes_before_the_upload(release: Release) -> None:
    """With the release App where a rule restricts who creates the tag."""
    assert release.run() == (["tag", "upload", "release"], "")


def test_without_a_rule_the_job_s_own_token_is_enough(release: Release) -> None:
    release.values["vars.RELEASE_APP_ID"] = ""
    release.world["may_tag"] = "anyone"
    assert release.run() == (["tag", "upload", "release"], "")


def test_a_refused_tag_publishes_nothing(release: Release) -> None:
    release.values["vars.RELEASE_APP_ID"] = ""
    did, said = release.run()
    assert did == []
    assert "GitHub refused the tag v1.2.3; nothing was published" in said


@pytest.mark.parametrize(
    ("world", "key", "why"),
    [
        ({}, "", "the release environment has no GALAXY_API_KEY"),
        ({}, "revoked", "Galaxy answered 401 to GALAXY_API_KEY"),
        ({"down": True}, "good", "Galaxy answered 503"),
        ({"galaxy": "another"}, "good", "Galaxy serves another"),
        ({"tag": OTHER}, "good", f"v1.2.3 is at {OTHER}"),
    ],
)
def test_what_can_refuse_is_asked_before_the_tag(
    release: Release, world: dict[str, object], key: str, why: str
) -> None:
    release.world |= world
    release.values["secrets.GALAXY_API_KEY"] = key
    did, said = release.run()
    assert did == []
    assert why in said


def test_a_changed_tarball_is_refused_before_the_tag(release: Release) -> None:
    (release.scratch / "dist" / TARBALL).write_bytes(b"another")
    assert release.run()[0] == []


def test_no_release_when_galaxy_serves_another_tarball(release: Release) -> None:
    release.world["serves"] = "another"
    did, said = release.run()
    assert did == ["tag", "upload"]
    assert "Galaxy serves another" in said


def test_a_run_again_finishes_what_a_failed_upload_left(release: Release) -> None:
    release.world["upload"] = False
    did, _ = release.run()
    assert did == ["tag"]
    release.world["upload"] = True
    assert release.run() == (["tag", "upload", "release"], "")


def test_a_run_again_does_not_upload_twice(release: Release) -> None:
    release.world |= {"galaxy": DIGEST, "tag": SHA}
    release.values["secrets.GALAXY_API_KEY"] = ""  # nothing to upload: no key needed
    assert release.run() == (["release"], "")
