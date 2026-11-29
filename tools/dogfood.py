"""Keep this repo's derived files in step with their sources. tests/test_repo.py fails until then.

- The files this repo shares with every generated repo, copied from a fresh render (D38).
- The `hello` example of template/python/, which is python/scaffold/module rendered as `make module
  NAME=hello` would (D64): the module template is the one source, exercised by every render. Its
  `interfaces` conditionals pass through unrendered, as the repo template's own Jinja, so hello
  follows each repo's `interfaces` answer exactly as a module made by `make module` does.

Usage: `make dogfood` after changing either source.
"""

import re
import shutil
import sys
import tempfile
from pathlib import Path

from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]
# Rendered as a python library named like this repo: byte-identical in both places.
SHARED = (
    ".claude/settings.json",
    ".devcontainer/Dockerfile",
    ".editorconfig",
    ".gitattributes",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".github/rulesets/tags.json",
    ".hadolint.yaml",
    "make/bridge.mk",
    "tools/dev.py",
    "tools/stack.py",
    "typos.base.toml",
    "zizmor.yml",
)
ANSWERS = {"project_name": "template-core", "kind": "library"}

SCAFFOLD = ROOT / "template" / "python" / "scaffold" / "module"
HELLO = {
    "name": "hello",
    "description": "A hello-world module: replace its echo tool with your own.",
    "owner": "template",
    "status": "example",
}
ALL_INTERFACES = ["rest", "mcp"]
# A valid package name, swapped for the repo template's own Jinja after rendering.
PACKAGE = "template_package_name_placeholder"
# Where the rendered module lands in template/, as the repo template's paths spell it.
HELLO_DIRS = {
    f"src/{PACKAGE}/modules/hello": "template/python/src/{{ package_name }}/modules/hello",
    "tests/modules/hello": "template/python/tests/modules/hello",
}
# A scaffold tag (a block or an expression): kept for the repo template when it reads `interfaces`.
TAG = re.compile(r"\[%(-?)(.*?)(-?)%\]|\[\[(.*?)\]\]", re.DOTALL)


def render(dst: Path) -> Path:
    run_copy(str(ROOT), dst, data=ANSWERS, vcs_ref="HEAD", defaults=True, quiet=True)
    return dst


def passthrough(text: str) -> str:
    """``text`` with every scaffold tag reading `interfaces` kept for the repo template.

    The tag, and the rest of its if-block, becomes raw text in the repo template's dialect.
    """
    kept: list[bool] = []  # one entry per open if-block: is it passed through?

    def tag(match: re.Match[str]) -> str:
        left, block, right, expression = match.groups()
        words = (block or "").split()
        keep = "interfaces" in (block or expression or "")
        if words and words[0] == "if":
            kept.append(keep)
        elif words and words[0] in {"elif", "else"}:
            keep = kept[-1]
        elif words and words[0] == "endif":
            keep = kept.pop()
        if not keep:
            return match.group(0)
        outer = f"{{%{left}{block}{right}%}}" if expression is None else f"{{{{{expression}}}}}"
        return f"[% raw %]{outer}[% endraw %]"

    return TAG.sub(tag, text)


def render_scaffold(
    dst: Path, data: dict[str, object], interfaces: list[str], *, keep_interfaces: bool
) -> Path:
    """The module template rendered into ``dst`` for an app serving ``interfaces``.

    The module template reads them from the app's ``scaffold/app.yml``, as `make module` does; its
    `interfaces` tags are kept as the repo template's Jinja if asked.
    """
    app = dst / "scaffold" / "app.yml"
    app.parent.mkdir(parents=True, exist_ok=True)
    app.write_text(f"interfaces: [{', '.join(interfaces)}]\n")
    source = SCAFFOLD
    with tempfile.TemporaryDirectory() as tmp:
        if keep_interfaces:
            source = Path(tmp) / "scaffold"
            shutil.copytree(SCAFFOLD, source)
            for path in source.rglob("*.tmpl"):
                path.write_text(passthrough(path.read_text()))
        run_copy(str(source), dst, data=data, defaults=True, quiet=True)
    shutil.rmtree(dst / "scaffold")
    return dst


def hello_sources() -> dict[Path, str]:
    """The hello example's template/ sources, keyed by path relative to this repo."""
    sources: dict[Path, str] = {}
    data: dict[str, object] = {**HELLO, "package_name": PACKAGE}
    with tempfile.TemporaryDirectory() as tmp:
        out = render_scaffold(Path(tmp) / "out", data, ALL_INTERFACES, keep_interfaces=True)
        for path in sorted(p for p in out.rglob("*") if p.is_file()):
            rel = str(path.relative_to(out))
            rendered, target = next(
                (r, t) for r, t in HELLO_DIRS.items() if rel.startswith(f"{r}/")
            )
            text = path.read_text().replace(PACKAGE, "{{ package_name }}")
            suffix = ".jinja" if "{{" in text or "{%" in text else ""
            sources[Path(target + rel.removeprefix(rendered) + suffix)] = text
    return sources


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / "p")
        for path in SHARED:
            (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out / path, ROOT / path)
            print(f"dogfood: {path}")
    for target in HELLO_DIRS.values():
        shutil.rmtree(ROOT / target, ignore_errors=True)
    for path, text in hello_sources().items():
        (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / path).write_text(text)
        print(f"dogfood: {path}")


if __name__ == "__main__":
    sys.exit(main())
