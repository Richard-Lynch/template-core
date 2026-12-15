"""File assertions: what a render or an update must have written, and nothing else."""

import fnmatch
import json
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path

import json5
import yaml

from tests.kit.render import git


def assert_exists(root: Path, *paths: str) -> None:
    missing = [p for p in paths if not (root / p).exists()]
    assert not missing, f"missing under {root}: {missing}"


def assert_absent(root: Path, *paths: str) -> None:
    present = [p for p in paths if (root / p).exists()]
    assert not present, f"unexpected under {root}: {present}"


def assert_text(path: Path, *fragments: str) -> None:
    """``path`` contains every fragment."""
    text = path.read_text()
    missing = [f for f in fragments if f not in text]
    assert not missing, f"{path} lacks {missing}"


def assert_line(path: Path, line: str) -> None:
    """``path`` has ``line`` as a whole line (not merely a substring of one)."""
    assert line in path.read_text().splitlines(), f"{path} has no line {line!r}"


def subset(want: object, have: object, where: str = "") -> list[str]:
    """Where ``have`` differs from ``want``, treating mappings as subsets (extra keys allowed)."""
    if isinstance(want, Mapping):
        if not isinstance(have, Mapping):
            return [f"{where or '.'}: {have!r} is not a mapping"]
        return [
            problem
            for key, value in want.items()
            for problem in (
                subset(value, have[key], f"{where}.{key}")
                if key in have
                else [f"{where}.{key}: missing"]
            )
        ]
    return [] if want == have else [f"{where or '.'}: {have!r} != {want!r}"]


def load(path: Path) -> object:
    text = path.read_text()
    match path.suffix:
        case ".toml":
            return tomllib.loads(text)
        case ".yml" | ".yaml":
            return yaml.safe_load(text)
        case ".json5":
            return json5.loads(text)
        case _:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return json5.loads(text)  # JSONC (devcontainer.json)


def compose_exports(root: Path) -> dict[str, str]:
    """What every compose service of the checkout at ``root`` gets (D151): the `.exports` its own
    `tools/dev.py env` writes from each `<layer>/exports`, parsed, without docker."""
    # Executed from source, not imported: an import would leave __pycache__ in the render.
    path = root / "tools" / "dev.py"
    dev: dict[str, object] = {"__name__": "rendered_dev", "__file__": str(path)}
    code = compile(path.read_text(), str(path), "exec")
    exec(code, dev)  # ruff: ignore[exec-builtin] the render's own dev.py, from the template
    dev["ROOT"] = root  # its functions read their module globals: this dict
    exports = dev["exports"]
    assert callable(exports)
    text = exports()
    assert isinstance(text, str)
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    return {key: value for key, _, value in (line.partition("=") for line in lines)}


def assert_toml(path: Path, want: Mapping[str, object]) -> None:
    problems = subset(want, load(path))
    assert not problems, f"{path}: {problems}"


assert_yaml = assert_toml
assert_json = assert_toml


def changed(repo: Path) -> set[str]:
    """Paths that differ from HEAD, untracked ones included."""
    out = git(repo, "status", "--porcelain", "--untracked-files=all", "--no-renames")
    return {line[3:].strip('"') for line in out.splitlines()}


def assert_changed_only(repo: Path, allowed: Iterable[str]) -> None:
    """Every path changed since HEAD matches one of the ``allowed`` globs."""
    patterns = list(allowed)
    stray = sorted(p for p in changed(repo) if not any(fnmatch.fnmatch(p, g) for g in patterns))
    assert not stray, f"changed outside {patterns}: {stray}"
