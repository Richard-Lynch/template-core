"""Unit tests for the template-owned tools/ scripts, as a generated repo ships them.

They are stdlib-only scripts run on hosts and runners, so they are tested here rather than in every
generated repo: rendered once per kind, then imported from the rendered tree.
"""

import importlib.util
import io
import json
import re
import subprocess
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.kit.render import git, render


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("tools")
    return {
        kind: render(root / kind, project_name=f"tools-{kind}", kind=kind)
        for kind in ("app", "library")
    }


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def release(rendered: dict[str, Path]) -> ModuleType:
    return load(rendered["library"] / "python" / "tools" / "release.py")


@pytest.fixture(scope="module")
def dev(rendered: dict[str, Path]) -> ModuleType:
    return load(rendered["app"] / "tools" / "dev.py")


@pytest.fixture(scope="module")
def repo(rendered: dict[str, Path]) -> ModuleType:
    return load(rendered["app"] / "tools" / "repo.py")


# --- release.py -------------------------------------------------------------------------------

versions = st.tuples(*[st.integers(0, 99)] * 3).map(lambda v: ".".join(map(str, v)))
body_lines = st.text(
    st.characters(blacklist_characters="\r\n#[", blacklist_categories=["Cs"]), min_size=1
)
bodies = st.lists(body_lines.filter(str.strip), min_size=1, max_size=5).map("\n".join)


@given(wanted=versions, body=bodies, other=versions)
def test_notes_return_exactly_the_versions_section(
    release: ModuleType, wanted: str, body: str, other: str
) -> None:
    changelog = f"# Changelog\n\n## [{wanted}] - 2026-01-01\n\n{body}\n\n## [{other}x]\n\nolder\n"
    assert release.notes(changelog, wanted) == body.strip()


@pytest.mark.parametrize(
    "changelog",
    ["# Changelog\n", "## [1.0.0]\n\n## [0.9.0]\n\nold\n", "## [1.0.00]\n\nlookalike\n"],
    ids=["no-section", "empty-section", "near-miss-version"],
)
def test_missing_or_empty_notes_fail(release: ModuleType, changelog: str) -> None:
    with pytest.raises(SystemExit, match=r"no non-empty '## \[1\.0\.0\]' section"):
        release.notes(changelog, "1.0.0")


@pytest.mark.parametrize("version", ["1.0", "1.0.0rc1", "v1.0.0", "01.2.x"])
def test_version_must_be_major_minor_patch(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str
) -> None:
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    monkeypatch.setattr(release, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match=r"is not MAJOR\.MINOR\.PATCH"):
        release.version()


def http_error(code: int) -> urllib.error.HTTPError:
    url, reason = "https://api.github.com/repos/o/r/releases/tags/v1.0.0", "stub"
    return urllib.error.HTTPError(url, code, reason, Message(), io.BytesIO())


@pytest.mark.parametrize(("status", "expected"), [(200, True), (404, False)])
def test_released_asks_the_api(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, status: int, expected: bool
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GH_TOKEN", "t")

    def urlopen(request: object, timeout: float) -> io.BytesIO:
        if status != 200:
            raise http_error(status)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    assert release.released("v1.0.0") is expected


def test_released_fails_loudly_on_other_errors(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GH_TOKEN", "t")

    def urlopen(request: object, timeout: float) -> io.BytesIO:
        raise http_error(500)

    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    with pytest.raises(urllib.error.HTTPError, match="stub") as raised:
        release.released("v1.0.0")
    assert raised.value.fp.closed


# --- dev.py ---------------------------------------------------------------------------------------


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout and a git worktree of it."""
    main, worktree = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    git(main, "init", "--quiet", "-b", "main")
    git(main, "commit", "--quiet", "--allow-empty", "-m", "x")
    git(main, "worktree", "add", "--quiet", str(worktree))
    return main.resolve(), worktree.resolve()


def test_a_worktree_mounts_its_main_checkouts_git_dir(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, checkout: tuple[Path, Path]
) -> None:
    main, worktree = checkout
    monkeypatch.setattr(dev, "ROOT", main)
    assert dev.git_common_dir() == main / ".git"
    monkeypatch.setattr(dev, "ROOT", worktree)
    assert dev.git_common_dir() == main / ".git"


def test_each_checkout_is_its_own_compose_project(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Same basename, different paths: different projects (the isolation bug S1a fixed)."""
    names = set()
    for parent in ("a", "b"):
        monkeypatch.setattr(dev, "ROOT", tmp_path / parent / "My.App")
        names.add(dev.project_name())
    assert len(names) == 2
    assert all(re.fullmatch(r"myapp-[0-9a-f]{8}", name) for name in names)


def test_the_config_hash_covers_what_the_dev_container_is_built_from(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for path in (".devcontainer/Dockerfile", "compose.yaml", "README.md", "db/services.yaml"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("v1\n")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    before = dev.config_hash()
    (tmp_path / "README.md").write_text("v2\n")
    assert dev.config_hash() == before, "a change the image doesn't see"
    for path in (".devcontainer/Dockerfile", "compose.yaml", "db/services.yaml"):
        (tmp_path / path).write_text("v2\n")
        assert dev.config_hash() != before, path
        before = dev.config_hash()


class FakeDocker:
    """Stands in for docker: `ps` finds the dev container ``labels`` (None: none)."""

    def __init__(self, labels: dict[str, str] | None) -> None:
        self.labels = labels
        self.ran: list[list[str]] = []

    def capture(self, *argv: str) -> str:
        if argv[:2] == ("docker", "ps"):
            return "" if self.labels is None else "c1"
        if argv[:2] == ("docker", "inspect"):
            return json.dumps([{"Config": {"Labels": self.labels, "Image": "vsc-x-uid"}}])
        return ""

    def run(self, argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.mark.parametrize(
    ("labels", "recreated"),
    [
        (None, False),
        ({"config_hash": "fresh", "devcontainer.local_folder": "/x"}, False),
        ({"config_hash": "stale", "devcontainer.local_folder": "/x"}, True),
        ({"config_hash": "fresh"}, True),  # started by `docker compose up`: no CLI labels
    ],
    ids=["no-container", "fresh", "stale", "not-the-clis"],
)
def test_env_writes_the_project_and_recreates_a_stale_dev_container(
    dev: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    labels: dict[str, str] | None,
    recreated: bool,
) -> None:
    docker = FakeDocker(labels)
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "git_common_dir", lambda: tmp_path / ".git")
    monkeypatch.setattr(dev, "capture", docker.capture)
    monkeypatch.setattr(dev.subprocess, "run", docker.run)
    dev.env()
    written = dict(line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines())
    assert written == {
        "COMPOSE_PROJECT_NAME": dev.project_name(),
        "CONFIG_HASH": "fresh",
        "DEV_WORKSPACE": str(tmp_path),
        "DEV_GIT_COMMON": str(tmp_path / ".git"),
    }
    down = [*dev.compose("down", "--remove-orphans")]
    assert (down in docker.ran) is recreated


@pytest.mark.parametrize(
    ("available", "expected"),
    [({"devcontainer", "npx"}, ["devcontainer"]), ({"npx"}, ["npx", "--yes"])],
)
def test_cli_prefers_an_installed_devcontainer_cli(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, available: set[str], expected: list[str]
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda name: name if name in available else None)
    assert dev.cli()[: len(expected)] == expected


def test_cli_without_node_says_what_is_missing(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda _name: None)
    with pytest.raises(dev.DevError, match="devcontainer CLI or npx"):
        dev.cli()


def test_clean_takes_the_project_down_with_its_volumes_and_images(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """compose down -v --rmi local, then the CLI's images and the checkout-labelled ones (by id)."""
    docker = FakeDocker({"config_hash": "fresh", "devcontainer.local_folder": "/x"})
    present = {"vsc-x-uid", "vsc-x", "f573dc067d97"}  # the last: the smoke image, by id

    def capture(*argv: str) -> str:
        if argv[:2] == ("docker", "images"):
            return "f573dc067d97"
        return docker.capture(*argv)

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if argv[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(argv, 0 if argv[3] in present else 1, "", "")
        return docker.run(argv, **kwargs)

    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "config_hash", lambda: "fresh")
    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev.subprocess, "run", run)
    dev.clean()
    assert dev.compose("down", "--volumes", "--rmi", "local", "--remove-orphans") in docker.ran
    removed = {argv[-1] for argv in docker.ran if argv[:3] == ["docker", "image", "rm"]}
    assert removed == present
    assert not [argv for argv in docker.ran if argv[:2] == ["docker", "volume"]]


def test_inside_the_devcontainer_commands_run_directly(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IN_DEVCONTAINER", "1")
    monkeypatch.setattr(
        dev, "up", lambda: pytest.fail("must not start a container from inside one")
    )
    assert dev.run(["true"]) == 0
    assert dev.run(["false"]) == 1


# --- repo.py --------------------------------------------------------------------------------------

type Api = dict[tuple[str, str], object]


@pytest.fixture
def github(
    repo: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Api], list[tuple[str, str]]]:
    """Point repo.gh at a fake API: GETs answer from the table (else 404); writes are recorded."""

    def install(table: Api) -> list[tuple[str, str]]:
        writes: list[tuple[str, str]] = []

        def gh(method: str, path: str, body: object = None) -> object:
            if method != "GET":
                writes.append((method, path))
                return None
            if (method, path) not in table:
                msg = f"404 {path}"
                raise repo.RepoError(msg)
            return json.loads(json.dumps(table[(method, path)]))

        monkeypatch.setattr(repo, "gh", gh)
        return writes

    return install


def matching_api(repo: ModuleType) -> Api:
    """What GitHub returns when it matches the files exactly."""
    rulesets = repo.rulesets()
    declared = repo.declared()
    table: Api = {
        ("GET", "repos/o/r/rulesets"): [{"name": n, "id": i} for i, n in enumerate(rulesets)]
    }
    for i, ruleset in enumerate(rulesets.values()):
        table["GET", f"repos/o/r/rulesets/{i}"] = {**ruleset, "id": i, "source": "o/r"}
    table["GET", "repos/o/r"] = {**declared["settings"], "full_name": "o/r"}
    return table


def test_a_matching_repository_has_no_differences(
    repo: ModuleType, github: Callable[[Api], list[tuple[str, str]]]
) -> None:
    github(matching_api(repo))
    assert repo.differences("o/r") == []


def test_every_kind_of_drift_is_reported(
    repo: ModuleType, github: Callable[[Api], list[tuple[str, str]]]
) -> None:
    table = matching_api(repo)
    ruleset_ids = table["GET", "repos/o/r/rulesets"]
    assert isinstance(ruleset_ids, list)
    table["GET", "repos/o/r/rulesets"] = ruleset_ids[1:]  # the first ruleset was deleted
    table["GET", "repos/o/r"] = {**repo.declared()["settings"], "allow_merge_commit": True}
    github(table)
    found = repo.differences("o/r")
    assert any("missing" in line for line in found)
    assert "setting allow_merge_commit: want False, live True" in found


def test_rule_order_does_not_count_as_drift(repo: ModuleType) -> None:
    rules = [{"type": "deletion"}, {"type": "non_fast_forward"}]
    assert repo.normalise(rules) == repo.normalise(list(reversed(rules)))


def test_fields_github_adds_are_not_drift_but_changed_or_extra_rules_are(repo: ModuleType) -> None:
    want = [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}]
    defaults = {"required_reviewers": [], "require_extra_approval_for_unattributed_changes": True}
    live = [{"type": "pull_request", "parameters": {**want[0]["parameters"], **defaults}}]
    assert repo.declared_rules(want, live) == want
    changed = [{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}]
    assert repo.declared_rules(want, changed) == changed
    extra = [*live, {"type": "creation"}]
    assert repo.declared_rules(want, extra) == [*want, {"type": "creation"}]


def test_apply_updates_rulesets_in_place_and_creates_missing_ones(
    repo: ModuleType, github: Callable[[Api], list[tuple[str, str]]]
) -> None:
    table = matching_api(repo)
    ruleset_ids = table["GET", "repos/o/r/rulesets"]
    assert isinstance(ruleset_ids, list)
    table["GET", "repos/o/r/rulesets"] = ruleset_ids[:1]
    writes = github(table)
    repo.apply("o/r")
    assert ("PUT", "repos/o/r/rulesets/0") in writes
    assert ("POST", "repos/o/r/rulesets") in writes
    assert ("PATCH", "repos/o/r") in writes
