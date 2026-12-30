"""File assertions: what a render or an update must have written, and nothing else."""

import fnmatch
import json
import re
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


def ca_check_script(dockerfile: Path) -> str:
    """https://github.com/Richard-Lynch/template-core/issues/401: an app's ``python/Dockerfile``
    installs the system's CA certificates in its prod stage, and that stage's last build step, as
    the app's user and offline, is a script that fails without them. Returns the script."""
    prod = dockerfile.read_text().partition(" AS prod\n")[2]
    assert re.search(r"^ +&& apt-get install .* ca-certificates ", prod, re.MULTILINE), dockerfile
    before, _, rest = prod.partition("RUN --network=none python - <<'EOF'\n")
    script, end, after = rest.partition("\nEOF\n")
    assert end, f"{dockerfile} has no build step that checks the CA certificates"
    assert re.findall(r"^USER .*", before, re.MULTILINE) == ["USER 10001:10001"]
    assert not re.search(r"^(ADD|COPY|FROM|RUN|USER) ", after, re.MULTILINE)
    return script
