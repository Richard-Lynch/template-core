"""Docs assertions: REPO.md, PURPOSE.md and MODULE.md frontmatter against devkit-core's schemas.

`dk docs check` is the real check (the rendered projects run it in `make lint`); these helpers let a
test assert one doc's fields. The schemas come from `dk docs schema`, the one copy; the parser reads
the flat subset the docs use (`key: scalar` or `key: [a, b]`, one per line).
"""

import functools
import json
import re
import subprocess
from pathlib import Path

FRONTMATTER = re.compile(r"\A---\n(.*?\n)---\n", re.DOTALL)
KEY = re.compile(r"^([a-z_]+):[ \t]*(.*)$")
LINK = re.compile(r"\]\(([^)\s]+)\)")

type Value = str | bool | list[str]


def unquote(text: str) -> str:
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        return str(json.loads(text))
    return text.strip("'")


def frontmatter(path: Path) -> dict[str, Value]:
    """The flat frontmatter of ``path`` (a test helper; dk's parser is the strict one)."""
    found = FRONTMATTER.match(path.read_text())
    assert found, f"{path}: no '---' frontmatter at the top"
    out: dict[str, Value] = {}
    for line in found.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pair = KEY.match(line)
        assert pair, f"{path}: {line!r} is not 'key: value'"
        value = re.sub(r"\s+#[^\"']*$", "", pair.group(2)).strip()
        if value.startswith("["):
            out[pair.group(1)] = [unquote(v) for v in value[1:-1].split(",") if v.strip()]
        elif value in {"true", "false"}:
            out[pair.group(1)] = value == "true"
        else:
            out[pair.group(1)] = unquote(value)
    return out


@functools.cache
def schema(name: str) -> dict[str, object]:
    """The doc's JSON Schema, as devkit-core ships it."""
    printed = subprocess.run(
        ["dk", "docs", "schema", name], capture_output=True, text=True, check=True
    ).stdout
    loaded = json.loads(printed)
    assert isinstance(loaded, dict)
    return loaded


def assert_docs_check(root: Path) -> str:
    """`dk docs check` passes on the repo at ``root``; its output."""
    result = subprocess.run(
        ["dk", "docs", "check", "--root", str(root)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def string_problems(value: str, spec: dict[str, object], where: str) -> list[str]:
    found = []
    pattern = spec.get("pattern")
    if isinstance(pattern, str) and not re.search(pattern, value):
        found.append(f"{where}: {value!r} does not match {pattern}")
    shortest = spec.get("minLength", 0)
    if isinstance(shortest, int) and len(value) < shortest:
        found.append(f"{where}: empty")
    return found


def array_problems(value: list[object], spec: dict[str, object], where: str) -> list[str]:
    found = []
    items = spec.get("items")
    if isinstance(items, dict):
        for i, item in enumerate(value):
            found += problems(item, items, f"{where}[{i}]")
    if spec.get("uniqueItems") and len(set(map(str, value))) != len(value):
        found.append(f"{where}: repeated items")
    fewest = spec.get("minItems", 0)
    if isinstance(fewest, int) and len(value) < fewest:
        found.append(f"{where}: fewer than {fewest} items")
    return found


def object_problems(value: dict[str, object], spec: dict[str, object], where: str) -> list[str]:
    properties = spec.get("properties")
    required = spec.get("required")
    assert isinstance(properties, dict)
    assert isinstance(required, list)
    found = [f"{where}: missing {key!r}" for key in required if key not in value]
    if spec.get("additionalProperties") is False:
        found += [f"{where}: unknown {key!r}" for key in value if key not in properties]
    for key, sub in properties.items():
        if key in value:
            found += problems(value[key], sub, f"{where}.{key}")
    return found


def problems(value: object, spec: dict[str, object], where: str) -> list[str]:
    """Where ``value`` breaks ``spec`` (the JSON Schema subset the doc schemas use)."""
    kind = spec.get("type")
    checks = {"object": dict, "array": list, "string": str, "boolean": bool}
    if isinstance(kind, str) and not isinstance(value, checks[kind]):
        return [f"{where}: {value!r} is not {kind}"]
    enum = spec.get("enum")
    found = (
        [f"{where}: {value!r} not one of {enum}"]
        if isinstance(enum, list) and value not in enum
        else []
    )
    if isinstance(value, str):
        found += string_problems(value, spec, where)
    elif isinstance(value, list):
        found += array_problems(value, spec, where)
    elif isinstance(value, dict):
        found += object_problems(value, spec, where)
    return found


def assert_frontmatter(path: Path, schema_name: str) -> dict[str, Value]:
    """``path``'s frontmatter is valid against the named schema; the frontmatter."""
    data = frontmatter(path)
    found = problems(data, schema(schema_name), path.name)
    assert not found, f"{path}: {found}"
    return data


def relative_links(path: Path) -> list[str]:
    """The relative Markdown link targets in ``path`` (no URL, no anchor-only link)."""
    targets = (target.split("#", 1)[0] for target in LINK.findall(path.read_text()))
    return [target for target in targets if target and "://" not in target]


def assert_links_resolve(path: Path) -> list[str]:
    """Every relative link in the Markdown file ``path`` names a file that exists; the links."""
    links = relative_links(path)
    broken = [link for link in links if not (path.parent / link).exists()]
    assert not broken, f"{path}: broken links {broken}"
    return links
