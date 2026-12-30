"""Which commit releases a collection's version: `collection.py status`, against a pretend GitHub
and Galaxy (https://github.com/Richard-Lynch/template-core/issues/503). No docker, no network."""

import contextlib
import importlib.util
import io
import json
import types
import urllib.request
from pathlib import Path

import pytest

from tests.kit.render import render

HERE, OTHER = "a" * 40, "b" * 40
GALAXY = "https://galaxy.example"
BOTH = ["github", "galaxy"]


class Response(io.BytesIO):
    def __init__(self, status: int, content: bytes) -> None:
        super().__init__(content)
        self.status = status


class World:
    """What GitHub and Galaxy answer, and the addresses they were asked."""

    def __init__(self, script: types.ModuleType, root: Path) -> None:
        self.script, self.root = script, root
        self.tag: str | None = None
        self.release = False
        self.galaxy = 404
        self.github = 200
        self.asked: list[str] = []

    def open(self, request: urllib.request.Request, *, timeout: int) -> Response:
        url = request.full_url
        self.asked.append(url)
        if url.startswith(GALAXY):
            assert timeout == 5
            assert not request.has_header("Authorization")
            assert url.endswith("/index/me/demo/versions/1.2.3/")
            if not self.galaxy:
                raise TimeoutError
            return Response(self.galaxy, b"")  # the status alone protects an existing version
        assert timeout == 30
        assert request.has_header("Authorization")
        status, data = self.github_answer(url)
        return Response(status, json.dumps(data).encode())

    def github_answer(self, url: str) -> tuple[int, object]:
        assert url.startswith("https://api.github.com/repos/o/r/")
        if self.github != 200:
            return self.github, None
        if "/matching-refs/" in url:
            names = ["v1.2.30", *(["v1.2.3"] if self.tag else [])]
            return 200, [{"ref": f"refs/tags/{name}"} for name in names]
        if "/commits/tags/v1.2.3" in url:
            return 200, {"sha": self.tag}
        assert url.endswith("/releases/tags/v1.2.3")
        return (200, {}) if self.release else (404, None)

    def status(self, publish: list[str]) -> tuple[bool, str]:
        """Whether this commit releases the version, and the warning."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.script.status(self.root, "v", publish)
        facts = dict(line.split("=", 1) for line in said.getvalue().splitlines())
        release, warning = facts.pop("release"), facts.pop("warning")
        assert facts == {"namespace": "me", "name": "demo", "version": "1.2.3", "tag": "v1.2.3"}
        return release == "true", warning


@pytest.fixture(scope="module")
def collection_py(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = render(tmp_path_factory.mktemp("status") / "p", stacks=["ansible"])
    return out / "ansible" / "collection.py"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, collection_py: Path) -> World:
    (tmp_path / "galaxy.yml").write_text("namespace: me\nname: demo\nversion: 1.2.3\n")
    given = {"GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t", "GITHUB_SHA": HERE}
    for name, value in (given | {"GALAXY_SERVER": GALAXY}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    spec = importlib.util.spec_from_file_location("collection", collection_py)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    world = World(script, tmp_path)
    monkeypatch.setattr(urllib.request, "urlopen", world.open)
    return world


@pytest.mark.parametrize("galaxy", [404, 503, 0])
@pytest.mark.parametrize("tag", [None, HERE])
def test_the_commit_that_brings_or_has_the_tag_releases(
    world: World, tag: str | None, galaxy: int
) -> None:
    """A re-run too, whatever is published: each job finds that out. Galaxy down stops nothing."""
    world.tag, world.galaxy = tag, galaxy
    assert world.status(BOTH) == (True, "")


def test_an_unchanged_version_releases_nothing(world: World) -> None:
    world.tag, world.release, world.galaxy = OTHER, True, 200
    assert world.status(BOTH) == (False, "")


@pytest.mark.parametrize(
    ("there", "publish", "lacking"),
    [
        ((False, 200), BOTH, "GitHub has"),  # or a draft, which GitHub does not show
        ((True, 404), BOTH, "Galaxy has"),  # a failed job, or the answer was just turned on
        ((False, 404), BOTH, "GitHub and Galaxy has"),
        ((False, 503), BOTH, "GitHub has"),
        ((True, 0), BOTH, ""),  # not known to be missing
        ((True, 404), ["github"], ""),
        ((False, 200), ["galaxy"], ""),
    ],
)
def test_a_later_commit_never_finishes_a_version_and_says_what_is_missing(
    world: World, there: tuple[bool, int], publish: list[str], lacking: str
) -> None:
    world.tag = OTHER
    world.release, world.galaxy = there
    done, warning = world.status(publish)
    assert not done
    assert warning.startswith(lacking)
    assert bool(warning) is bool(lacking)
    assert not lacking or OTHER in warning


def test_a_version_galaxy_has_without_a_tag_is_not_released_again(world: World) -> None:
    world.galaxy = 200
    done, warning = world.status(BOTH)
    assert not done
    assert "Release the next version" in warning


@pytest.mark.parametrize("tag", [None, HERE, OTHER])
def test_galaxy_is_not_asked_when_nothing_goes_there(world: World, tag: str | None) -> None:
    world.tag = tag
    world.status(["github"])
    assert world.asked
    assert not [url for url in world.asked if url.startswith(GALAXY)]


def test_an_error_of_github_s_is_no_answer(world: World) -> None:
    world.github = 500
    with pytest.raises(world.script.CollectionError, match="GitHub answered 500"):
        world.status(BOTH)


@pytest.mark.parametrize("name", ["GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_SHA"])
def test_a_missing_variable_is_named(
    world: World, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(world.script.CollectionError, match=f"status needs {name} "):
        world.status(BOTH)
