"""The lifecycles (spec R10, plan §9): read lifecycles.toml and each layer's, write their docs.

`lifecycles.toml` (the core's rows and template-core's own) and `template/<layer>/lifecycles.toml`
(a layer's) are the one source. From them `make dogfood` writes:

- README.md's lifecycles table (between its `lifecycles:start` and `lifecycles:end` markers);
- `template/docs/template/lifecycles.md.jinja`, a generated repo's owned copy: the rows that run in
  a generated repo, each behind its layer (and `when`) condition, so a repo lists exactly its own.

tests/test_lifecycles.py checks the rows against the real targets, skills and tests, and that both
docs are fresh.
"""

import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
GENERATED_DOC = ROOT / "template" / "docs" / "template" / "lifecycles.md.jinja"
START, END = "<!-- lifecycles:start (make dogfood) -->", "<!-- lifecycles:end -->"
RUNS = {"generated": "a generated repo", "template": "template-core", "tools": "each tool repo"}


@dataclass(frozen=True)
class Lifecycle:
    """One row of a lifecycles.toml."""

    id: str
    name: str
    layer: str
    runs: str
    targets: tuple[str, ...]
    verifies: str
    how: str
    tests: tuple[str, ...]
    skill: str = ""
    when: str = ""
    repos: tuple[str, ...] = ()
    ask: tuple[str, ...] = ()
    one_off: bool = False

    @property
    def kind(self) -> str:
        """L for a repo's lifecycle, F for a fleet workflow (fleet.toml)."""
        return self.id[0]

    @property
    def number(self) -> int:
        found = re.fullmatch(r"[LF](\d+)[a-z]?", self.id)
        assert found, self.id
        return int(found.group(1))

    @property
    def condition(self) -> str:
        """The copier condition a generated repo has this row under ('' for every repo)."""
        parts = [] if self.layer in {"core", "fleet"} else [f"'{self.layer}' in stacks"]
        return " and ".join([*parts, *([f"({self.when})"] if self.when else [])])


def sources() -> dict[str, Path]:
    """Each layer's lifecycles.toml (the core's, the root file, first), then fleet.toml."""
    layers = sorted((ROOT / "template").glob("*/lifecycles.toml"))
    found = {"core": ROOT / "lifecycles.toml"} | {path.parent.name: path for path in layers}
    return found | {"fleet": ROOT / "fleet.toml"}


def parse(layer: str, raw: dict[str, object]) -> Lifecycle:
    """One row, its fields checked: a misspelt key or a wrong type fails here."""
    known = {f.name for f in fields(Lifecycle)} - {"layer"}
    if unknown := raw.keys() - known:
        msg = f"{layer} lifecycle {raw.get('id')}: unknown {sorted(unknown)}"
        raise ValueError(msg)

    def text(key: str) -> str:
        value = raw.get(key, "")
        if not isinstance(value, str):
            msg = f"{layer} lifecycle {raw.get('id')}: {key} is not a string"
            raise TypeError(msg)
        return value

    def items(key: str) -> tuple[str, ...]:
        value = raw.get(key, [])
        if not isinstance(value, list):
            msg = f"{layer} lifecycle {raw.get('id')}: {key} is not a list"
            raise TypeError(msg)
        return tuple(str(item) for item in value)

    return Lifecycle(
        id=text("id"),
        name=text("name"),
        layer=layer,
        runs=text("runs"),
        targets=items("targets"),
        verifies=text("verifies"),
        how=text("how"),
        tests=items("tests"),
        skill=text("skill"),
        when=text("when"),
        repos=items("repos"),
        ask=items("ask"),
        one_off=raw.get("one_off", False) is True,
    )


def load() -> list[Lifecycle]:
    """Every row, in lifecycle order (L1, L2, ... L9a, L9b ...)."""
    rows = []
    for layer, path in sources().items():
        rows += [parse(layer, raw) for raw in tomllib.loads(path.read_text())["lifecycle"]]
    return sorted(rows, key=lambda row: (row.kind != "L", row.number, row.id))


def targets_cell(row: Lifecycle) -> str:
    return " ".join(f"`make {target}`" for target in row.targets) or "a checklist"


def table_row(row: Lifecycle, *, runs: bool) -> str:
    cells = [row.id, row.name]
    if runs:
        repos = f" ({', '.join(row.repos)})" if row.repos else ""
        cells.append(f"{RUNS[row.runs]}{repos}")
    cells += [targets_cell(row), row.how, row.verifies, f"`{row.skill}`" if row.skill else "none"]
    return "| " + " | ".join(cells) + " |"


def readme_table(rows: list[Lifecycle]) -> str:
    head = ["ID", "Lifecycle", "Runs in", "Target", "How", "Verifies", "Skill"]
    return "\n".join(
        [
            "| " + " | ".join(head) + " |",
            "|" + " --- |" * len(head),
            *(table_row(row, runs=True) for row in rows),
        ]
    )


def generated_doc(rows: list[Lifecycle]) -> str:
    """A generated repo's docs/template/lifecycles.md, as copier source."""
    head = ["ID", "Lifecycle", "Target", "How", "Verifies", "Skill"]
    lines = [
        "# Lifecycles (template-core)",
        "",
        "<!-- managed by template-core: generated from its lifecycles.toml, updated with it. -->",
        "",
        "Each operation in this repo's life, from creation to cleanup: the `make` target that does",
        "it, and the Claude Code skill (`.claude/skills/template-*`) that drives that target. Use",
        "the target, never the tools underneath it.",
        "",
        "| " + " | ".join(head) + " |",
        "|" + " --- |" * len(head),
    ]
    for row in rows:
        if row.runs != "generated":
            continue
        line = table_row(row, runs=False)
        if row.condition:
            lines += [f"{{%- if {row.condition} %}}", line, "{%- endif %}"]
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def readme_with_table(text: str, rows: list[Lifecycle]) -> str:
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    return f"{before}{START}\n{readme_table(rows)}\n{END}{after}"


def write() -> list[Path]:
    """Rewrite both docs from the rows; the paths written."""
    rows = load()
    README.write_text(readme_with_table(README.read_text(), rows))
    GENERATED_DOC.write_text(generated_doc(rows))
    return [README, GENERATED_DOC]
