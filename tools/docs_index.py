"""The layer docs index (briefs/08 8.3, D150): one line per layer, generated from the layers.

A generated repo's `docs/template/README.md` (owned) lists the layers it has, each with a one-line
summary and a link to its doc, `docs/template/<layer>.md`. The seeded README.md, AGENTS.md and
REPO.md link this index instead of describing each layer behind a Jinja conditional, so they stay
true when `make add-stack` or `make remove-stack` changes the layers (a seed is never rewritten).

The sources: the core's line below, and each layer's `template/<layer>/PURPOSE.md` `purpose`, for
every layer with a `layer.toml`. `make dogfood` writes `template/docs/template/README.md.jinja`;
tests/test_repo.py checks it is fresh.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template"
GENERATED_DOC = TEMPLATE / "docs" / "template" / "README.md.jinja"
CORE_SUMMARY = (
    "What every repo has - the Makefile and its composite targets, the devcontainer, CI, the "
    "template's updates and the self-describing docs."
)
PURPOSE = re.compile(r"^purpose:[ \t]*(.+)$", re.MULTILINE)


def layers() -> dict[str, str]:
    """Each stack or service layer's name and one-line summary, by name."""
    found = {}
    for declared in sorted(TEMPLATE.glob("*/layer.toml")):
        purpose = PURPOSE.search((declared.parent / "PURPOSE.md").read_text())
        if purpose is None:
            msg = f"{declared.parent.name}/PURPOSE.md: no `purpose:` line"
            raise ValueError(msg)
        found[declared.parent.name] = purpose.group(1).strip()
    return found


def row(name: str, summary: str) -> str:
    return f"| [{name}]({name}.md) | {summary} |"


def generated_doc() -> str:
    """A generated repo's docs/template/README.md, as copier source."""
    lines = [
        "# The layers of this repo (template-core)",
        "",
        "<!-- managed by template-core: generated from its layers, updated with it. -->",
        "",
        "This repo is template-core's core plus the layers below. Each layer's doc says what it",
        "adds, how to work in it (its `make` targets) and the rules for agents. Read the doc of",
        "every layer a change touches. [lifecycles.md](lifecycles.md) lists every lifecycle with",
        "its target and skill.",
        "",
        "| Layer | What it is |",
        "| --- | --- |",
        row("core", CORE_SUMMARY),
    ]
    for name, summary in layers().items():
        lines += [f"{{%- if '{name}' in stacks %}}", row(name, summary), "{%- endif %}"]
    return "\n".join(lines) + "\n"


def write() -> list[Path]:
    """Rewrite the index's copier source; the paths written."""
    GENERATED_DOC.write_text(generated_doc())
    return [GENERATED_DOC]
