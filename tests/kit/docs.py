"""Docs assertions: REPO.md, PURPOSE.md and MODULE.md frontmatter against their schemas.

The frontmatter parser is tools/deps.py's (the one `make deps` uses); the schemas are JSON Schema
2020-12, checked here with the small subset they use. Both move into devkit-core's `dk docs`.
"""

import json
import re
from pathlib import Path

from tools.deps import frontmatter as parse

SCHEMAS = Path(__file__).resolve().parent / "schemas"

type Value = str | bool | list[str]


def frontmatter(path: Path) -> dict[str, Value]:
    return parse(path.read_text(), str(path))


def schema(name: str) -> dict[str, object]:
    loaded = json.loads((SCHEMAS / f"{name}.schema.json").read_text())
    assert isinstance(loaded, dict)
    return loaded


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
