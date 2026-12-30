"""A collection's ansible-publish.yml: its jobs, against a pretend GitHub and Galaxy.

The tag comes before every destination, and a destination's job knows nothing of another's
(https://github.com/Richard-Lynch/template-core/issues/503). Nothing published is ever replaced.
What `build` decides is in tests/test_ansible_status.py. No docker, no network.
"""

import hashlib
import http.client
import json
import os
import re
import runpy
import secrets
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from tests.kit.files import load
from tests.kit.render import render

SHA, OTHER = "a" * 40, "b" * 40
TARBALL = "richard_lynch-demo-1.2.3.tar.gz"
BYTES = b"tarball"
DIGEST = hashlib.sha256(BYTES).hexdigest()
SUMS = f"{DIGEST}  {TARBALL}\n"
FILES = {TARBALL: BYTES.decode(), "SHA256SUMS": SUMS, "sha256": SUMS}
MODES: dict[str, tuple[str, ...]] = {
    "neither": (),
    "github": ("github",),
    "galaxy": ("galaxy",),
    "both": ("github", "galaxy"),
    "openartifact": ("openartifact",),
    "private-github": ("github", "openartifact"),
    "private-galaxy": ("galaxy", "openartifact"),
    "all": ("github", "galaxy", "openartifact"),
}
# curl, gh, jq and sleep: what they changed is in `did`, what they answer in the world's other keys.
PRETEND = """\
import json, os, pathlib, shutil, sys
name, argv = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
path = pathlib.Path(os.environ["WORLD"])
world = json.loads(path.read_text())
line = " ".join(argv)
code = 0
def after(option):
    return argv[argv.index(option) + 1]
def allowed():
    return world["may_tag"] in ("anyone", os.environ["GH_TOKEN"])
if name == "curl":
    assert after("--connect-timeout") == "3" and "--retry" not in argv
    assert after("--max-time") == ("45" if "/artifacts/collections/" in line else "5")
    assert after("-w") == "%{http_code}"
if name == "curl" and "/artifacts/collections/" in line:
    if world["upload"]:
        world["did"].append("upload")
        world["got"] = pathlib.Path(after("-F").removeprefix("file=@")).read_text()
        world["galaxy"] = world["serves"]
        pathlib.Path(after("-o")).write_text('{"task": "https://galaxy.example/api/v3/imports/collections/7/"}')
        print("202", end="")
        if world.get("timeout"):
            code = 28
    else:
        pathlib.Path(after("-o")).write_text("no such namespace")
        print("403", end="")
elif name == "curl":
    url, answer, status = argv[-1], {}, 0
    if world["down"]:
        status = 503
    elif url.endswith("/api/"):
        status = 200 if "Token " + world["key"] in line else 401
    elif "/imports/collections/7/" in url:
        state = world["imports"].pop(0) if len(world["imports"]) > 1 else world["imports"][0]
        status = 200 if state else 503
        answer = {"state": state, "error": {"description": "no changelog"}}
    else:
        status = 200 if world["galaxy"] else 404
        answer = {"artifact": {"sha256": world["galaxy"]}}
    pathlib.Path(after("-o")).write_text(json.dumps(answer))
    print(f"{status:03}", end="")
    code = 0 if status else 7
elif name == "jq":
    assert argv[0] == "-r" and len(argv) == 3, argv
    value = json.loads(pathlib.Path(argv[2]).read_text())
    for key in argv[1].strip(".").split("."):
        value = value[key]
    print(value)
elif name == "gh" and "matching-refs" in line:
    assert '.ref == "refs/tags/v1.2.3"' in line  # the address also finds v1.2.30
    print("refs/tags/v1.2.3" if world["tag"] else "", end="")
elif name == "gh" and "/git/refs" in line:
    if allowed():
        world["did"].append("tag")
        world["tag"] = argv[-1].removeprefix("sha=")
    else:
        code = 1
elif name == "gh" and "/commits/tags/" in line:
    print(world["tag"])
elif name == "gh" and "/releases/tags/" in line:
    (release,) = [one for one in world["releases"] if not one["draft"]]
    print(json.dumps(world["immutable"] if after("--jq") == ".immutable" else release["draft"]))
elif name == "gh" and "/releases?" in line:
    assert '.tag_name == "v1.2.3"' in line
    if world["github_down"]:
        code = 1
    for one in world["releases"]:
        print(json.dumps(one["draft"]))
elif name == "gh":
    assert argv[0] == "release" and after("--repo") == "o/r"
    if argv[1] == "create":
        assert "--verify-tag" in argv and "--draft" in argv and world["tag"]
        given = [pathlib.Path(arg) for arg in argv[3 : argv.index("--repo")]]
        files = {file.name: file.read_text() for file in given}
        world["releases"].append({"draft": True, "files": files | world["broken"]})
        world["did"].append("draft")
    elif argv[1] == "edit":
        assert "--draft=false" in argv
        world["releases"][0]["draft"] = False
        world["did"].append("release")
    else:
        there = pathlib.Path(after("--dir"))
        there.mkdir()
        code = 0 if world["releases"][0]["files"] else 1
        for file, text in world["releases"][0]["files"].items():
            (there / file).write_text(text)
path.write_text(json.dumps(world))
sys.exit(code)
"""


class Release:
    """The jobs after `build`, run one at a time: the world they meet, their App and key."""

    def __init__(self, out: Path, scratch: Path) -> None:
        workflow = load(out / ".github" / "workflows" / "ansible-publish.yml")
        assert isinstance(workflow, dict)
        self.jobs = workflow["jobs"]
        self.scratch = scratch
        self.values = {"secrets.GALAXY_API_KEY": "good", "vars.RELEASE_APP_ID": "1"}
        self.values["vars.GALAXY_SERVER"] = "https://galaxy.example"
        self.identity = {
            "namespace": "richard_lynch",
            "name": "demo",
            "version": "1.2.3",
            "tag": "v1.2.3",
        }
        self.world: dict[str, object] = {
            "did": [], "key": "good", "serves": DIGEST, "galaxy": None, "down": False, "got": None,
            "upload": True, "imports": ["running", "completed"], "tag": None, "may_tag": "app",
            "releases": [], "broken": {}, "immutable": True, "github_down": False,
        }  # fmt: skip
        (scratch / "bin").mkdir()
        for name in ("curl", "gh", "jq", "sleep"):
            program = scratch / "bin" / name
            program.write_text(f"#!{sys.executable}\n{PRETEND if name != 'sleep' else ''}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
        (scratch / "dist").mkdir()
        for name, text in (FILES | {"notes.md": "notes"}).items():
            (scratch / "dist" / name).write_text(text)

    def value(self, text: str) -> str:
        """``text`` with its `${{ }}` expressions answered: the first of `a || b` that is set."""

        def answer(found: re.Match[str]) -> str:
            for term in found.group(1).split("||"):
                name = term.strip()
                if got := name.strip("'") if name.startswith("'") else self.values.get(name, ""):
                    return got
            return ""

        return re.sub(r"\$\{\{ (.*?) \}\}", answer, text)

    def run(self, name: str) -> tuple[list[str], str]:
        """What the job ``name`` changed on GitHub and Galaxy, and what its failing step said."""
        world, before = self.scratch / "world.json", self.world["did"]
        self.world["did"] = []
        world.write_text(json.dumps(self.world))
        shutil.rmtree(self.scratch / "served", ignore_errors=True)
        self.values |= {"github.token": "job", "steps.app.outputs.token": ""}
        self.values |= {f"needs.build.outputs.{key}": value for key, value in self.identity.items()}
        self.values["needs.build.outputs.galaxy"] = "https://galaxy.example"
        said = ""
        job = self.jobs[name]
        for step in job["steps"]:
            condition = step.get("if", "")
            if "failure()" in condition or (
                "RELEASE_APP_ID" in condition and not self.values["vars.RELEASE_APP_ID"]
            ):
                continue
            if "create-github-app-token" in step.get("uses", ""):
                self.values["steps.app.outputs.token"] = "app"
            if "run" not in step:
                continue
            given = job.get("env", {}) | step.get("env", {})
            done = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                cwd=self.scratch / step.get("working-directory", "."),
                env={key: self.value(value) for key, value in given.items()}
                | {
                    "PATH": f"{self.scratch / 'bin'}:{os.environ['PATH']}",
                    "WORLD": str(world),
                    "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_SHA": SHA,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            if done.returncode:
                said = done.stderr + done.stdout
                assert said, step
                break
        self.world = json.loads(world.read_text())
        did = self.world["did"]
        assert isinstance(did, list)
        self.world["did"] = before
        return did, said


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """A collection of each mode."""
    return {
        mode: render(
            tmp_path_factory.mktemp(mode) / "demo",
            stacks=["ansible"],
            publish_github_ansible="github" in to,
            publish_galaxy_ansible="galaxy" in to,
            publish_openartifact_ansible="openartifact" in to,
        )
        for mode, to in MODES.items()
    }


@pytest.fixture
def release(rendered: dict[str, Path], tmp_path: Path) -> Release:
    return Release(rendered["both"], tmp_path)


@pytest.mark.parametrize("mode", MODES)
def test_each_answer_renders_its_own_jobs_and_nothing_of_the_other(
    rendered: dict[str, Path], mode: str
) -> None:
    out, to = rendered[mode], MODES[mode]
    path = out / ".github" / "workflows" / "ansible-publish.yml"
    settings = load(out / ".github" / "repo-settings.json")
    assert isinstance(settings, dict)
    assert settings.get("immutable_releases", False) is ("github" in to)
    assert ("ansible-publish.yml" in (out / "renovate.json5").read_text()) is bool(to)
    assert path.exists() is bool(to)
    if not to:
        return
    workflow = load(path)
    assert isinstance(workflow, dict)
    jobs = workflow["jobs"]
    wanted = {"build", "tag"}
    wanted |= {"publish-github", "immutable-release"} if "github" in to else set()
    wanted |= {"publish-galaxy"} if "galaxy" in to else set()
    wanted |= {"publish-openartifact"} if "openartifact" in to else set()
    assert jobs.keys() == wanted
    assert workflow["permissions"] == {"contents": "read"}
    text = {name: json.dumps(job) for name, job in jobs.items()}
    assert [name for name in jobs if "actions/checkout" in text[name]] == ["build"]
    assert "secrets." not in text["build"]
    assert f'ANSIBLE_PUBLISH=\\"{" ".join(to)}\\"' in text["build"]
    assert jobs["tag"]["needs"] == "build"
    assert jobs["tag"]["if"] == "needs.build.outputs.release == 'true'"
    assert jobs["tag"]["permissions"] == {"contents": "write"}
    for name in wanted - {"build", "immutable-release"}:
        assert jobs[name]["environment"] == "release"
    if "openartifact" in to:
        job = jobs["publish-openartifact"]
        assert job["needs"] == ["build", "tag"]
        assert job["permissions"] == {"id-token": "write"}
        assert "secrets." not in json.dumps(job["steps"][:-1])
        assert "publish-github" not in text["publish-openartifact"]
        assert "publish-galaxy" not in text["publish-openartifact"]
    if "github" in to:
        job = jobs["publish-github"]
        assert (job["needs"], job["permissions"]) == (["build", "tag"], {"contents": "write"})
        assert "galaxy" not in text["publish-github"].lower()
        check = jobs["immutable-release"]
        assert (check["needs"], check["permissions"]) == (
            ["build", "publish-github"],
            {"contents": "read"},
        )
        assert "secrets." not in text["immutable-release"]
    if "galaxy" in to:
        job = jobs["publish-galaxy"]
        assert job["timeout-minutes"] == 3
        assert (job["needs"], job["permissions"]) == (["build", "tag"], {})
        assert re.findall(r"secrets\.\w+", text["publish-galaxy"]) == ["secrets.GALAXY_API_KEY"]
        assert "publish-github" not in text["publish-galaxy"]
    else:
        assert "GALAXY_" not in json.dumps(jobs)


@pytest.mark.parametrize("mode", MODES)
def test_the_retired_switch_fails_a_repo_that_still_sets_it(
    rendered: dict[str, Path], mode: str
) -> None:
    """GALAXY_PUBLISH published until the answers replaced it: an update that would stop that says
    so. Its own job, never skipped, and the gate does not wait for it."""
    workflow = load(rendered[mode] / ".github" / "workflows" / "ansible.yml")
    assert isinstance(workflow, dict)
    jobs = workflow["jobs"]
    assert ("retired-switch" in jobs) is ("galaxy" not in MODES[mode])
    assert "needs" not in jobs["ansible"]
    if "retired-switch" not in jobs:
        return
    job = jobs["retired-switch"]
    assert job["permissions"] == {}
    assert "if" not in job
    (step,) = job["steps"]
    for value, code in (("true", 1), ("", 0), ("false", 0)):
        done = subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            env={"GALAXY_PUBLISH": value}, capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode == code
        assert (
            "publish_galaxy_ansible=true -d publish_github_ansible=true" in done.stdout
        ) is bool(code)


def test_a_release_reaches_both_with_the_same_bytes(release: Release) -> None:
    """With the release App where a rule restricts who creates the tag."""
    assert release.run("tag") == (["tag"], "")
    assert release.run("publish-github") == (["draft", "release"], "")
    assert release.run("immutable-release") == ([], "")
    assert release.run("publish-galaxy") == (["upload"], "")
    assert release.world["releases"] == [{"draft": False, "files": FILES}]
    assert release.world["got"] == BYTES.decode()


def test_every_job_run_again_changes_nothing(release: Release) -> None:
    for name in release.jobs.keys() - {"build"}:
        release.world |= {"tag": SHA}
        release.world["releases"] = [{"draft": False, "files": FILES}]
        release.world["galaxy"] = DIGEST
        release.values["secrets.GALAXY_API_KEY"] = ""  # nothing to upload: no key needed
        assert release.run(name) == ([], ""), name


def test_without_a_rule_the_job_s_own_token_is_enough(release: Release) -> None:
    release.values["vars.RELEASE_APP_ID"] = ""
    release.world["may_tag"] = "anyone"
    assert release.run("tag") == (["tag"], "")
    assert release.run("publish-github") == (["draft", "release"], "")


def test_a_refused_tag_says_who_may_create_it(release: Release) -> None:
    release.values["vars.RELEASE_APP_ID"] = ""
    did, said = release.run("tag")
    assert did == []
    assert "GitHub refused the tag v1.2.3; nothing was published" in said


def test_a_tag_at_another_commit_is_refused(release: Release) -> None:
    release.world["tag"] = OTHER
    did, said = release.run("tag")
    assert did == []
    assert f"v1.2.3 is at {OTHER}" in said


@pytest.mark.parametrize("name", ["tag", "publish-github", "publish-galaxy"])
@pytest.mark.parametrize(
    "wrong", [{"namespace": "../x"}, {"name": "De-mo"}, {"version": "1.2"}, {"tag": "v1.2.4"}]
)
def test_names_that_are_not_a_collection_s_go_nowhere(
    release: Release, name: str, wrong: dict[str, str]
) -> None:
    release.identity |= wrong
    did, said = release.run(name)
    assert did == []
    assert "not a collection's release" in said


@pytest.mark.parametrize("name", ["publish-github", "publish-galaxy"])
@pytest.mark.parametrize(
    "files", [{TARBALL: "another"}, {"SHA256SUMS": SUMS * 2}, {"sha256": "another"}]
)
def test_files_that_do_not_fit_together_go_nowhere(
    release: Release, name: str, files: dict[str, str]
) -> None:
    for file, text in files.items():
        (release.scratch / "dist" / file).write_text(text)
    release.world["tag"] = SHA
    did, said = release.run(name)
    assert did == []
    assert said


def test_a_draft_is_read_back_before_anyone_sees_it(release: Release) -> None:
    release.world |= {"tag": SHA, "broken": {TARBALL: "cut off"}}
    did, said = release.run("publish-github")
    assert did == ["draft"]
    assert "the draft of v1.2.3 holds other files: delete it" in said


@pytest.mark.parametrize(
    ("there", "did", "why"),
    [
        ([{"draft": True, "files": FILES}], ["release"], ""),
        ([{"draft": True, "files": FILES | {TARBALL: "x"}}], [], "delete it (it was never public)"),
        ([{"draft": True, "files": FILES | {"extra": "x"}}], [], "delete it (it was never public)"),
        ([{"draft": True, "files": {}}], [], "a draft without files, delete it"),
        ([{"draft": False, "files": FILES | {TARBALL: "x"}}], [], "release the next version"),
        ([{"draft": False, "files": {TARBALL: "tarball"}}], [], "release the next version"),
        ([{"draft": True, "files": FILES}] * 2, [], "more than one release"),
    ],
    ids=[
        "draft",
        "other-draft",
        "bigger-draft",
        "empty-draft",
        "other-release",
        "old-release",
        "two",
    ],
)
def test_what_github_already_has_is_used_or_refused_never_replaced(
    release: Release, there: list[dict[str, object]], did: list[str], why: str
) -> None:
    release.world |= {"tag": SHA, "releases": there}
    done, said = release.run("publish-github")
    assert done == did
    assert why in said
    assert bool(said) is bool(why)


def test_no_answer_from_github_is_not_no_release(release: Release) -> None:
    release.world |= {"tag": SHA, "github_down": True}
    release.scratch.joinpath("bin", "gh").write_text(
        release.scratch.joinpath("bin", "gh")
        .read_text()
        .replace("sys.exit(code)", "code and print('down', file=sys.stderr); sys.exit(code)")
    )
    did, said = release.run("publish-github")
    assert did == []
    assert "down" in said


def test_a_release_that_can_be_changed_fails_its_own_check_alone(release: Release) -> None:
    release.world |= {"tag": SHA, "immutable": False}
    assert release.run("publish-github") == (["draft", "release"], "")
    did, said = release.run("immutable-release")
    assert did == []
    assert "released and complete, but its files can still be changed" in said
    assert release.run("publish-galaxy") == (["upload"], "")


@pytest.mark.parametrize(
    ("world", "key", "did", "why"),
    [
        ({}, "", [], "the release environment has no GALAXY_API_KEY"),
        ({}, "revoked", [], "Galaxy answered 401 to GALAXY_API_KEY"),
        ({"down": True}, "good", [], "Galaxy answered 503"),
        ({"galaxy": "another"}, "good", [], "Galaxy serves a different digest"),
        ({"upload": False}, "good", [], "Galaxy answered 403 to the upload"),
        ({"imports": ["running", "failed"]}, "good", ["upload"], "import failed"),
        (
            {"imports": [None, "completed"]},
            "good",
            ["upload"],
            "Galaxy answered 503 for the import",
        ),
        ({"serves": "another"}, "good", ["upload"], "Galaxy serves a different digest"),
        ({"serves": None}, "good", ["upload"], "answers 404 for the version"),
    ],
)
def test_galaxy_s_failures_are_its_own(
    release: Release, world: dict[str, object], key: str, did: list[str], why: str
) -> None:
    """Whatever Galaxy says, GitHub's release completes."""
    release.world |= {"tag": SHA} | world
    release.values["secrets.GALAXY_API_KEY"] = key
    done, said = release.run("publish-galaxy")
    assert done == did
    assert why in said
    assert not any(body in said for body in ("no such namespace", "another", "no changelog"))
    assert release.run("publish-github") == (["draft", "release"], "")


def test_the_key_goes_to_no_server_the_build_did_not_ask(release: Release) -> None:
    """GALAXY_SERVER on the environment alone: the build, which cannot see it, asked another."""
    release.values["vars.GALAXY_SERVER"] = "https://other.example"
    did, said = release.run("publish-galaxy")
    assert did == []
    assert "set it on the repo, not on the environment" in said


def test_a_timed_out_upload_is_verified_on_replay(release: Release) -> None:
    """Galaxy received the archive but curl timed out after the HTTP status arrived."""
    release.world["timeout"] = True
    did, said = release.run("publish-galaxy")
    assert did == ["upload"]
    assert "upload failed or timed out" in said
    assert release.run("publish-galaxy") == ([], "")


def test_an_import_that_never_ends_stops_the_job(release: Release) -> None:
    release.world["imports"] = ["running"]
    (step,) = [
        s for s in release.jobs["publish-galaxy"]["steps"] if s.get("name") == "Publish to Galaxy"
    ]
    assert "SECONDS + 60" in step["run"]
    step["run"] = step["run"].replace("SECONDS + 60", "SECONDS + 10")
    did, said = release.run("publish-galaxy")
    assert did == ["upload"]
    assert "did not finish in 60 seconds" in said


def test_a_run_again_finishes_only_what_is_missing(release: Release) -> None:
    release.world |= {"tag": SHA, "upload": False}
    assert release.run("publish-galaxy")[0] == []
    assert release.run("publish-github") == (["draft", "release"], "")
    release.world["upload"] = True
    assert release.run("tag") == ([], "")
    assert release.run("publish-github") == ([], "")
    assert release.run("publish-galaxy") == (["upload"], "")


class Registry:
    route = "/repos/group/api/v3/"
    artifact = route + "artifacts/collections/"
    imported = f"/repos/hosted/api/v3/imports/collections/{uuid.uuid4()}/"
    origin = "https://registry.example"

    def __init__(self) -> None:
        self.current = 404
        self.uploaded = 0
        self.location = self.origin + self.imported
        self.returned = BYTES
        self.existing = DIGEST
        self.details: dict[str, object] = {
            "state": "completed",
            "error": None,
            "finished_at": "2026-01-01T00:00:00Z",
            "namespace": "richard_lynch",
            "name": "demo",
            "version": "1.2.3",
        }
        self.issued = secrets.token_hex(8)

    def __call__(self, host: str, *, timeout: int) -> Registry:
        self.host = host
        return self

    def request(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        self.status = 200
        if self.host == "host.actions.githubusercontent.com":
            assert "CF-Access-Client-Secret" not in headers
            assert "audience=test-publish" in path
            self.content = json.dumps({"value": secrets.token_hex(8)}).encode()
            return
        assert self.host == "registry.example"
        assert headers["CF-Access-Client-Secret"] == os.environ["OA_ACCESS_SECRET"]
        if path == "/api/v1/auth/oidc/exchange":
            assert "Authorization" not in headers
            assert json.loads(body)["policy"] == "test"
            self.content = json.dumps(
                {
                    "access_token": self.issued,
                    "expires_in": 300,
                    "token_kind": "deploy",
                    "token_type": "Bearer",
                }
            ).encode()
            return
        assert headers["Authorization"] == "Bearer " + self.issued
        if path == self.artifact:
            assert method == "POST"
            assert BYTES in body
            assert DIGEST.encode() in body
            self.uploaded += 1
            self.content = json.dumps({"task": self.location}).encode()
            self.status, self.current = 202, 200
        elif path == self.imported:
            self.content = json.dumps(self.details).encode()
        elif path == self.artifact + TARBALL:
            self.content = self.returned
        else:
            assert path == self.route + "collections/richard_lynch/demo/versions/1.2.3/"
            self.status = self.current
            self.content = json.dumps(
                {
                    "artifact": {"sha256": self.existing},
                    "download_url": self.origin + self.artifact + TARBALL,
                }
            ).encode()

    def getresponse(self) -> Registry:
        return self

    def read(self) -> bytes:
        return self.content

    def close(self) -> None:
        return


def test_openartifact_publisher(
    rendered: dict[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Run the rendered publisher script. Intercept HTTPS at the transport boundary."""
    release = Release(rendered["all"], tmp_path)
    assert release.run("tag") == (["tag"], "")
    step = release.jobs["publish-openartifact"]["steps"][-1]
    source = tmp_path / "publisher.py"
    source.write_text(step["run"].split("\n", 1)[1].rstrip().removesuffix("PY"))
    ns, name, version = release.identity["namespace"], release.identity["name"], "1.2.3"
    group = "https://registry.example/repos/group/api/"
    identity = "host.actions.githubusercontent.com"
    audience = "test-publish"
    settings = {
        "OPENARTIFACT_ANSIBLE_URL": group,
        "OPENARTIFACT_ANSIBLE_RELEASE_REPO": "hosted",
        "OPENARTIFACT_PUBLISH_AUDIENCE": audience,
        "OPENARTIFACT_PUBLISH_POLICY": "test",
        "ACTIONS_ID_TOKEN_REQUEST_URL": f"https://{identity}/id?job=1",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": secrets.token_hex(8),
        "OA_ACCESS_ID": secrets.token_hex(8),
        "OA_ACCESS_SECRET": secrets.token_hex(8),
        "NAMESPACE": ns,
        "NAME": name,
        "VERSION": version,
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(tmp_path / "dist")
    server = Registry()
    monkeypatch.setattr(http.client, "HTTPSConnection", server)

    def run() -> None:
        runpy.run_path(str(source))

    run()
    run()
    assert server.uploaded == 1
    server.existing = "a" * 64
    with pytest.raises(SystemExit, match="different bytes"):
        run()
    server.existing, server.returned = DIGEST, b"changed"
    with pytest.raises(SystemExit, match="download digest mismatch"):
        run()
    server.current = 302
    with pytest.raises(SystemExit, match="HTTP 302"):
        run()
    assert server.uploaded == 1
    server.current, server.details["error"] = 404, {"description": "failure"}
    with pytest.raises(SystemExit, match="import task reported an error"):
        run()
    server.current, server.details["error"], server.details["name"] = 404, None, "other"
    with pytest.raises(SystemExit, match="unexpected import result"):
        run()
    server.current, server.location = 404, "https://other.example" + server.imported
    with pytest.raises(SystemExit, match="unexpected import"):
        run()
    monkeypatch.delenv("OA_ACCESS_SECRET")
    with pytest.raises(SystemExit, match="OA_ACCESS_SECRET"):
        run()
    assert release.run("publish-github") == (["draft", "release"], "")
    assert release.run("publish-galaxy") == (["upload"], "")


def test_openartifact_checks_the_release_before_asking_for_access(
    rendered: dict[str, Path], tmp_path: Path
) -> None:
    release = Release(rendered["openartifact"], tmp_path)
    job = "publish-openartifact"
    assert "OPENARTIFACT_ANSIBLE_URL" in release.run(job)[1]
    release.identity["name"] = "../elsewhere"
    assert "not a collection's release" in release.run(job)[1]
    release.identity["name"] = "demo"
    (tmp_path / "dist" / TARBALL).write_bytes(b"other bytes")
    assert "FAILED" in release.run(job)[1]
