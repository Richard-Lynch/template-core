"""Unit tests for the template-owned tools/ scripts, as a generated repo ships them.

They are stdlib-only scripts run on hosts and runners, so they are tested here rather than in every
generated repo: rendered once per kind, then imported from the rendered tree.
"""

import importlib.util
import io
import json
import subprocess
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.conftest import git, render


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
    return load(rendered["library"] / "tools" / "release.py")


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


def test_a_main_checkout_needs_no_extra_mount(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, checkout: tuple[Path, Path]
) -> None:
    main, _ = checkout
    monkeypatch.setattr(dev, "ROOT", main)
    assert dev.git_mounts() == []


def test_a_worktree_mounts_the_main_git_dir_at_its_host_path(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, checkout: tuple[Path, Path]
) -> None:
    main, worktree = checkout
    monkeypatch.setattr(dev, "ROOT", worktree)
    common = main / ".git"
    assert dev.git_mounts() == ["--mount", f"type=bind,source={common},target={common}"]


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


def test_clean_removes_what_this_checkout_made_and_keeps_shared_caches(
    dev: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Containers by the CLI's folder label, their venv volumes and images (and the base the
    UID-remapped image is built from), images by the checkout label; not the uv-cache volume."""
    container = {
        "Config": {"Image": "vsc-app-1a2b-uid"},
        "Mounts": [
            {"Type": "volume", "Name": "venv-1a2b"},
            {"Type": "volume", "Name": "uv-cache"},
            {"Type": "bind", "Name": "", "Source": "/src"},
        ],
    }
    answers = {
        "ps": "c1\n",
        "inspect": json.dumps([container]),
        "images": "smoke-image-id\n",
    }
    asked: list[tuple[str, ...]] = []

    def capture(*argv: str) -> str:
        asked.append(argv)
        return answers.get(argv[1], "")

    removed: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        removed.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(dev, "capture", capture)
    monkeypatch.setattr(dev.subprocess, "run", run)
    dev.clean()

    assert ("docker", "rm", "--force", "c1") in asked
    folder = f"label=devcontainer.local_folder={dev.ROOT}"
    assert ("docker", "ps", "--all", "--quiet", "--filter", folder) in asked
    assert removed == [
        ["docker", "volume", "rm", "venv-1a2b"],
        ["docker", "image", "rm", "smoke-image-id"],
        ["docker", "image", "rm", "vsc-app-1a2b"],
        ["docker", "image", "rm", "vsc-app-1a2b-uid"],
    ]
    assert "removed" in capsys.readouterr().out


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
