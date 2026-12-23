"""The contracts between generated repos and workflows-python, read at the pinned tag.

A library's `release.yml` and workflows-python's `build.yml` (#98):

`release.yml` calls `build.yml` at `workflows_ref` and downloads its artifacts by name. Nothing
else checks that `build.yml` uploads them: at v3.2.0 it uploaded only `notes`, so every library's
`testpypi` job failed with "Artifact not found for name: dist" and nothing ever published. The
other repo is read at the pinned tag over the network, so a Renovate bump of `workflows_ref` is
checked against the build.yml it would ship.
"""

import re
import urllib.request
from pathlib import Path

import pytest
import yaml

from tests.conftest import DEFAULT_ANSWERS
from tests.kit.render import TEMPLATE, render

# `name: x` downloads x; a name-less download takes every artifact into <path>/<name>/, and
# `gh release create` reads them back as artifacts/<name>/...
ARTIFACT_PATH = re.compile(r"\bartifacts/([\w.-]+)/")


def build_uploads(ref: str) -> set[str]:
    owner, repo = DEFAULT_ANSWERS["github_owner"], DEFAULT_ANSWERS["workflows_repo"]
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/.github/workflows/build.yml"
    with urllib.request.urlopen(url, timeout=30) as response:
        workflow = yaml.safe_load(response.read())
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


def test_release_downloads_only_what_build_uploads(release: Path) -> None:
    downloads = release_downloads(release)
    assert downloads == {"dist", "notes"}, "the parse found every download"
    ref = str(DEFAULT_ANSWERS["workflows_ref"])
    missing = downloads - build_uploads(ref)
    assert not missing, f"build.yml@{ref} never uploads {sorted(missing)}: release.yml fails"


def test_the_check_sees_the_v3_2_0_gap(release: Path) -> None:
    """The near-miss that must fail: v3.2.0 is the release that shipped without `dist`."""
    assert release_downloads(release) - build_uploads("v3.2.0") == {"dist"}


def test_bootstrap_retries_the_job_workflows_python_names() -> None:
    """`make bootstrap` reruns only the image-cache job, by name: it must still exist.

    https://github.com/Richard-Lynch/template-core/issues/222
    """
    owner, repo = DEFAULT_ANSWERS["github_owner"], DEFAULT_ANSWERS["workflows_repo"]
    ref = DEFAULT_ANSWERS["workflows_ref"]
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/.github/workflows/python.yml"
    with urllib.request.urlopen(url, timeout=30) as response:
        workflow = yaml.safe_load(response.read())
    dev_py = (TEMPLATE / "template" / "tools" / "dev.py").read_text()
    retry = re.search(r'^CI_RETRY_JOB = "(.+)"$', dev_py, re.MULTILINE)
    assert retry is not None
    assert workflow["jobs"]["image"]["name"] == retry.group(1)
