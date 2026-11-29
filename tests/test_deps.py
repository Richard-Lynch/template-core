"""tools/deps.py (`make deps`, `make deps-sync`, the module-deps hook): plan §6, S11.

Sync is the only writer of `depends_on` and is idempotent; a stale record and each forbidden import
fail with the file, the line and the fix.
"""

from pathlib import Path

import pytest

from tools import deps

MODULE_MD = """---
name: {name}
summary: The {name} module.
owner: project
status: active
depends_on: [{depends}]
interfaces: []
---

# {name}

Body text, kept as written.
"""


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """python/src/pkg/modules/ with common, notes (imports common) and games."""
    monkeypatch.setattr(deps, "ROOT", tmp_path)
    for name in ("common", "notes", "games"):
        module(tmp_path, name, {"domain/models.py": "X = 1\n", "ports/inbound.py": "Y = 1\n"})
    write(
        tmp_path, "notes/domain/service.py", "from pkg.modules.common.ports.outbound import Clock\n"
    )
    return tmp_path


def module(root: Path, name: str, sources: dict[str, str], depends: str = "") -> None:
    base = root / "python" / "src" / "pkg" / "modules" / name
    base.mkdir(parents=True, exist_ok=True)
    (base / "MODULE.md").write_text(MODULE_MD.format(name=name, depends=depends))
    for rel, text in sources.items():
        write(root, f"{name}/{rel}", text)


def write(root: Path, rel: str, text: str) -> None:
    path = root / "python" / "src" / "pkg" / "modules" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def md(root: Path, name: str) -> str:
    return (root / "python" / "src" / "pkg" / "modules" / name / "MODULE.md").read_text()


def check(capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = deps.main(["check"])
    return code, capsys.readouterr().err


def test_a_consistent_repo_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check(capsys) == (0, "")


def test_a_new_dependency_is_stale_until_synced(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "games/adapters/rest.py", "from pkg.modules.notes.ports.inbound import Y\n")
    code, err = check(capsys)
    assert code == 1
    assert "MODULE.md is stale for `games` (imports ['notes'] not declared" in err
    assert "run `make deps-sync`" in err

    assert deps.main(["sync"]) == 0
    assert "depends_on: [notes]" in md(repo, "games")
    assert "Body text, kept as written." in md(repo, "games")
    synced = md(repo, "games")
    assert deps.main(["sync"]) == 0  # idempotent
    assert md(repo, "games") == synced
    assert check(capsys)[0] == 0


def test_sync_of_one_module_leaves_the_others(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "games/adapters/rest.py", "from pkg.modules.notes.ports.inbound import Y\n")
    write(repo, "notes/adapters/rest.py", "from pkg.modules.games.ports.inbound import Y\n")
    deps.main(["sync", "notes"])
    assert "depends_on: [games]" in md(repo, "notes")
    assert "depends_on: []" in md(repo, "games")
    with pytest.raises(deps.DepsError, match="no module 'nope'"):
        deps.main(["sync", "nope"])
    capsys.readouterr()


@pytest.mark.parametrize(
    ("rel", "text", "finding"),
    [
        (
            "common/adapters/x.py",
            "from pkg.modules.notes.ports.inbound import Y\n",
            "common imports module notes; common stays generic",
        ),
        (
            "games/adapters/x.py",
            "from pkg.modules.notes.domain.models import X\n",
            "games reaches into notes.domain; go through notes.ports",
        ),
        (
            "games/domain/x.py",
            "import fastapi\n",
            "domain imports fastapi; move it to games/adapters",
        ),
        (
            "games/domain/x.py",
            "from pkg.modules.games.ports.inbound import Y\n",
            "games.domain imports games.ports; define a port",
        ),
    ],
    ids=["common-imports-a-module", "into-internals", "framework-in-domain", "layering"],
)
def test_forbidden_imports_say_where_and_how_to_fix(
    repo: Path, capsys: pytest.CaptureFixture[str], rel: str, text: str, finding: str
) -> None:
    write(repo, rel, text)
    deps.main(["sync"])
    capsys.readouterr()
    code, err = check(capsys)
    assert code == 1
    assert f"python/src/pkg/modules/{rel}:1: " in err
    assert finding in err


@pytest.mark.parametrize(
    ("rel", "text"),
    [
        ("games/adapters/x.py", "from pkg.modules.notes.ports.inbound import Y\n"),
        ("games/domain/x.py", "from pkg.modules.common.ports.outbound import Clock\n"),
        ("games/adapters/x.py", "import fastapi\n"),
        ("games/ports/x.py", "from pkg.modules.games.domain.models import X\n"),
    ],
    ids=["through-ports", "common-anywhere", "framework-in-adapters", "ports-import-domain"],
)
def test_near_misses_are_allowed(
    repo: Path, capsys: pytest.CaptureFixture[str], rel: str, text: str
) -> None:
    write(repo, rel, text)
    deps.main(["sync"])
    capsys.readouterr()
    assert check(capsys) == (0, "")


def test_a_cycle_between_modules_is_caught(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "games/adapters/x.py", "from pkg.modules.notes.ports.inbound import Y\n")
    write(repo, "notes/adapters/x.py", "from pkg.modules.games.ports.inbound import Y\n")
    deps.main(["sync"])
    capsys.readouterr()
    code, err = check(capsys)
    assert code == 1
    assert "cycle between modules: games -> notes -> games" in err


def test_frontmatter_outside_the_flat_subset_is_refused(repo: Path) -> None:
    path = repo / "python" / "src" / "pkg" / "modules" / "games" / "MODULE.md"
    path.write_text(path.read_text().replace("depends_on: []", "depends_on:\n  - notes"))
    with pytest.raises(deps.DepsError, match="not 'key: value'"):
        deps.main(["check"])


def test_show_lists_each_module(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "games/adapters/x.py", "from pkg.modules.notes.ports.inbound import Y\n")
    deps.main(["show"])
    out = capsys.readouterr().out
    assert "games: depends_on [], imports ['notes'] (stale: `make deps-sync`)" in out
    assert "notes: depends_on []\n" in out
