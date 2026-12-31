"""The contracts between generated repos and the shared workflows they call, at the pinned tags.

A library's `release.yml` and workflows-python's `build.yml` (#98):

`release.yml` calls `build.yml` at `workflows_ref` and downloads its artifacts by name. Nothing
else checks that `build.yml` uploads them: at v3.2.0 it uploaded only `notes`, so every library's
`testpypi` job failed with "Artifact not found for name: dist" and nothing ever published.

The shared files are read from the copies in tests/kit/workflows/, never over the network (D177). A
bump of a pin needs `make dogfood`, which fetches the files it would ship, and is checked against
them.
"""

import itertools
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from tests.conftest import DEFAULT_ANSWERS
from tests.kit.render import TEMPLATE, render
from tools import kept_workflows

# `name: x` downloads x; a name-less download takes every artifact into <path>/<name>/, and
# `gh release create` reads them back as artifacts/<name>/...
ARTIFACT_PATH = re.compile(r"\bartifacts/([\w.-]+)/")


def shared(file: str) -> str:
    """workflows-python's ``file`` at `workflows_ref`."""
    owner, repo, ref = (
        DEFAULT_ANSWERS[name] for name in ("shared_owner", "workflows_repo", "workflows_ref")
    )
    return kept_workflows.kept(f"{owner}/{repo}/.github/workflows/{file}@{ref}").read_text()


def build_uploads(build: str) -> set[str]:
    workflow = yaml.safe_load(build)
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    return {
        step["with"]["name"]
        for step in steps
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    }


def release_downloads(release: Path) -> set[str]:
    workflow = yaml.safe_load(release.read_text())
    names: set[str] = set()
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            uses = str(step.get("uses", ""))
            if uses.startswith("actions/download-artifact@") and "name" in step["with"]:
                names.add(step["with"]["name"])
            names |= set(ARTIFACT_PATH.findall(str(step.get("run", ""))))
    return names


@pytest.fixture(scope="module")
def release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("lib") / "demo-proj", kind="library")
    return out / ".github" / "workflows" / "release.yml"


def test_the_copies_are_those_of_the_pinned_workflows() -> None:
    """A moved pin, a new call or a copy nothing calls any more."""
    have = {*kept_workflows.KEPT.rglob("*.yml")}
    assert have == {kept_workflows.kept(call) for call in kept_workflows.calls()}, (
        "run `make dogfood`"
    )


def test_a_full_run_fails_on_a_copy_that_is_not_githubs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[str] = []
    edited = ""

    def fetch(call: str) -> str:
        asked.append(call)
        return kept_workflows.kept(call).read_text() + ("# new\n" if call == edited else "")

    monkeypatch.setattr(kept_workflows, "fetch", fetch)
    assert kept_workflows.main() == 0
    assert sorted(asked) == sorted(kept_workflows.calls()), "each is fetched once"
    edited = asked[0]
    assert kept_workflows.main() == 1
    assert f"is not {edited}: delete it" in capsys.readouterr().out


def test_a_full_run_fails_when_github_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    curl = tmp_path / "curl"
    curl.write_text("#!/bin/sh\nexit 22\n")  # what `curl --fail` does on a 429 it gave up on
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(subprocess.CalledProcessError):
        kept_workflows.main()


@pytest.mark.parametrize("first", ["breaks off", "429", "redirect"])
def test_a_download_is_the_whole_file_or_an_error(
    monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    """The first answer isn't the file; the second is. A redirect isn't followed or tried again."""
    asked: list[str] = []
    done = threading.Event()

    class GitHub(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            again = len(asked) > 1
            short = first == "breaks off" and not again
            self.send_response(200 if again else {"429": 429, "redirect": 302}.get(first, 200))
            self.send_header("Content-Length", "9")
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            self.wfile.write(b"the " if short else b"the file\n")
            if short:
                done.wait(20)  # the rest never comes

    monkeypatch.setattr(kept_workflows, "TIMEOUT", 3)
    with ThreadingHTTPServer(("127.0.0.1", 0), GitHub) as server:
        threading.Thread(target=server.serve_forever).start()
        monkeypatch.setattr(kept_workflows, "RAW", f"http://127.0.0.1:{server.server_port}")
        try:
            if first == "redirect":
                with pytest.raises(RuntimeError, match="answered 302"):
                    kept_workflows.fetch("o/r/.github/workflows/x.yml@v1")
            else:
                assert kept_workflows.fetch("o/r/.github/workflows/x.yml@v1") == "the file\n"
        finally:
            done.set()
            server.shutdown()
    assert asked == ["/o/r/v1/.github/workflows/x.yml"] * (1 if first == "redirect" else 2)


def test_release_downloads_only_what_build_uploads(release: Path) -> None:
    downloads = release_downloads(release)
    assert downloads == {"dist", "notes"}, "the parse found every download"
    missing = downloads - build_uploads(shared("build.yml"))
    assert not missing, f"build.yml never uploads {sorted(missing)}: release.yml fails"


def test_the_check_sees_the_v3_2_0_gap(release: Path) -> None:
    """The near-miss that must fail: v3.2.0 was released without the upload of `dist`."""
    without = shared("build.yml").replace("name: dist\n", "name: other\n")
    assert release_downloads(release) - build_uploads(without) == {"dist"}


def test_bootstrap_retries_the_job_workflows_python_names() -> None:
    """`make bootstrap` reruns only the image-cache job, by name: it must still exist.

    https://github.com/Richard-Lynch/template-core/issues/222
    """
    workflow = yaml.safe_load(shared("python.yml"))
    dev_py = (TEMPLATE / "template" / "tools" / "dev.py").read_text()
    retry = re.search(r'^CI_RETRY_JOB = "(.+)"$', dev_py, re.MULTILINE)
    assert retry is not None
    assert workflow["jobs"]["image"]["name"] == retry.group(1)


def test_no_shipped_workflow_or_hook_passes_args(tmp_path: Path) -> None:
    """D172: with ARGS typed, a test target drops the coverage floor. Neither what the template
    ships nor the workflows it calls, at their pinned tags, may do that."""
    owners = [str(DEFAULT_ANSWERS[name]) for name in ("github_owner", "shared_owner")]
    source = DEFAULT_ANSWERS["shared_owner"]
    called: set[str] = set()
    for owner, kind in itertools.product(owners, ("app", "library")):
        project = tmp_path / owner / kind
        out = render(project, kind=kind, stacks=["python", "web"], repo_owner=owner)
        shipped = [*out.glob(".github/workflows/*.yml"), *out.glob(".githooks/*")]
        shipped += out.glob("**/.pre-commit-config.yaml")
        for path in shipped:
            text = path.read_text()
            assert not re.search(r"\bARGS\b", text), path
            called |= set(re.findall(rf"uses: ({source}/[\w./-]+\.yml@.+)$", text, re.MULTILINE))
    assert called == kept_workflows.calls(), "a copy of every workflow a rendered repo calls"
    runs = "\n".join(kept_workflows.kept(call).read_text() for call in called)
    for command in ('make "$TARGET"', "make test-on PYTHON=", 'make "$STACK-test"'):
        assert command in runs, "the gates were read"
    assert not re.search(r"\bARGS\b", runs)
