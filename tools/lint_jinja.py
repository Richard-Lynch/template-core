"""Lint the template's Jinja sources: syntax, and that Jinja appears exactly where it should.

What the rendered output must satisfy (Ruff, typos, parsers, the full gate) is checked by rendering
every answer combination in tests/; this checks the sources themselves:

- every ``*.jinja`` file and every templated path parses with copier's Jinja settings;
- every ``*.jinja`` file uses Jinja (otherwise it should be a plain file, copied verbatim);
- no plain file contains copier's Jinja syntax (it would be copied unrendered).

A copier template nested inside (a directory with its own ``copier.yml``, such as the module
template `make module` renders, D64) is held to the same rules in its own dialect: the delimiters of
its ``_envops`` and its ``_templates_suffix``. To the outer template its files are plain.

Exits non-zero, listing every finding.
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined, TemplateSyntaxError, defaults

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template"


@dataclass(frozen=True)
class Dialect:
    """How one copier template spells Jinja: its environment, file suffix and start delimiters."""

    env: Environment
    suffix: str
    jinja: re.Pattern[str]


def dialect(envops: dict[str, object] | None = None, suffix: str = ".jinja") -> Dialect:
    """Copier's settings (keep_trailing_newline, StrictUndefined) with a template's delimiters."""
    ops = envops or {}

    def delimiter(option: str, default: str) -> str:
        return str(ops.get(option, default))

    env = Environment(
        block_start_string=delimiter("block_start_string", defaults.BLOCK_START_STRING),
        block_end_string=delimiter("block_end_string", defaults.BLOCK_END_STRING),
        variable_start_string=delimiter("variable_start_string", defaults.VARIABLE_START_STRING),
        variable_end_string=delimiter("variable_end_string", defaults.VARIABLE_END_STRING),
        comment_start_string=delimiter("comment_start_string", defaults.COMMENT_START_STRING),
        comment_end_string=delimiter("comment_end_string", defaults.COMMENT_END_STRING),
        keep_trailing_newline=True,
        undefined=StrictUndefined,
        autoescape=False,  # ruff: ignore[jinja2-autoescape-false] renders code, not HTML
    )
    starts = [env.block_start_string, env.variable_start_string, env.comment_start_string]
    return Dialect(env, suffix, re.compile("|".join(re.escape(start) for start in starts)))


def nested(root: Path) -> dict[Path, Dialect]:
    """Each copier template inside ``root``, by directory, with the dialect its copier.yml sets."""
    found: dict[Path, Dialect] = {}
    for config in sorted(root.rglob("copier.yml")):
        data = yaml.safe_load(config.read_text()) or {}
        found[config.parent] = dialect(data.get("_envops"), data.get("_templates_suffix", ".jinja"))
    return found


def declaration(path: Path) -> bool:
    """A declaration (copier.yml, copier.<layer>.yml, layer.toml): read, never rendered."""
    copier = re.fullmatch(r"copier(\.[\w-]+)?\.yml", path.name)
    return path.name == "layer.toml" or copier is not None


def lint_tree(root: Path, base: Path, spelling: Dialect, skip: set[Path]) -> list[str]:
    """Findings for the files under ``root`` (not under ``skip``) in one dialect."""
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        if any(path == s or s in path.parents for s in skip) or declaration(path):
            continue
        rel = path.relative_to(base)
        if spelling.jinja.search(path.name):
            try:
                spelling.env.parse(path.name)
            except TemplateSyntaxError as exc:
                findings.append(f"{rel}: bad Jinja in path: {exc.message}")
        if not path.is_file():
            continue
        text = path.read_text()
        if path.name.endswith(spelling.suffix):
            try:
                spelling.env.parse(text, filename=str(path.relative_to(root)))
            except TemplateSyntaxError as exc:
                findings.append(f"{rel}:{exc.lineno}: {exc.message}")
            if not spelling.jinja.search(text):
                findings.append(f"{rel}: uses no Jinja; drop the {spelling.suffix} suffix")
        elif spelling.jinja.search(text):
            findings.append(
                f"{rel}: Jinja syntax in a plain file; add the {spelling.suffix} suffix"
            )
    return findings


def lint(root: Path) -> list[str]:
    """Return one finding per problem under ``root``, nested templates in their own dialect."""
    inner = nested(root)
    findings = lint_tree(root, root.parent, dialect(), skip=set())
    for directory, spelling in inner.items():
        others = {d for d in inner if d != directory and directory in d.parents}
        findings += lint_tree(directory, root.parent, spelling, skip=others)
    return findings


def main() -> None:
    """Lint template/ and exit non-zero on any finding."""
    findings = lint(TEMPLATE)
    for finding in findings:
        print(finding)
    if findings:
        sys.exit(1)
    print(f"jinja lint: {TEMPLATE.relative_to(ROOT)}/ clean")


if __name__ == "__main__":
    main()
