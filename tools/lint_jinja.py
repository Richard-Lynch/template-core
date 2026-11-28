"""Lint the template's Jinja sources: syntax, and that Jinja appears exactly where it should.

What the rendered output must satisfy (Ruff, typos, parsers, the full gate) is checked by rendering
every answer combination in tests/; this checks the sources themselves:

- every ``*.jinja`` file and every templated path parses with copier's Jinja settings;
- every ``*.jinja`` file uses Jinja (otherwise it should be a plain file, copied verbatim);
- no plain file contains copier's Jinja syntax, unless it is a just file (``{{ args }}`` is just's).

Exits non-zero, listing every finding.
"""

import re
import sys
from pathlib import Path

from jinja2 import Environment, StrictUndefined, TemplateSyntaxError

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template"
JINJA = re.compile(r"{{|{%|{#")
# Plain files whose own syntax uses braces: just recipes interpolate {{ var }} themselves.
OWN_BRACES = {".just", ""}  # "" = the justfile has no suffix


def environment() -> Environment:
    """Copier's defaults: standard delimiters, keep_trailing_newline, StrictUndefined."""
    return Environment(keep_trailing_newline=True, undefined=StrictUndefined, autoescape=False)  # ruff: ignore[jinja2-autoescape-false] renders code, not HTML


def lint(root: Path) -> list[str]:
    """Return one finding per problem under ``root``."""
    env = environment()
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root.parent)
        name = str(path.relative_to(root))
        if JINJA.search(path.name):
            try:
                env.parse(path.name)
            except TemplateSyntaxError as exc:
                findings.append(f"{rel}: bad Jinja in path: {exc.message}")
        if not path.is_file():
            continue
        text = path.read_text()
        if path.suffix == ".jinja":
            try:
                env.parse(text, filename=name)
            except TemplateSyntaxError as exc:
                findings.append(f"{rel}:{exc.lineno}: {exc.message}")
            if not JINJA.search(text):
                findings.append(f"{rel}: uses no Jinja; drop the .jinja suffix")
        elif (
            JINJA.search(text)
            and Path(path.name.removesuffix("{% endif %}")).suffix not in OWN_BRACES
        ):
            findings.append(f"{rel}: Jinja syntax in a plain file; add the .jinja suffix")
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
