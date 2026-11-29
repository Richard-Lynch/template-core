"""Keep this repo's derived files in step with their sources. tests/test_repo.py fails until then.

- The files this repo shares with every generated repo, copied from a fresh render (D38).
- The seeded `hello` module of template/, which is scaffold/module rendered as `make module
  NAME=hello` would (D64): the module template is the one source, exercised by every render.

Usage: `make dogfood` after changing either source.
"""

import shutil
import sys
import tempfile
from pathlib import Path

from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]
# Rendered as a library named like this repo: byte-identical in both places.
SHARED = (
    "Dockerfile",
    "make/bridge.mk",
    "tools/make_help.py",
    ".python-version",
    ".claude/settings.json",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    "tools/dev.py",
    "tools/repo.py",
    ".github/rulesets/tags.json",
)
ANSWERS = {"project_name": "template-python-app", "kind": "library"}

SCAFFOLD = ROOT / "template" / "{% if kind == 'app' %}scaffold{% endif %}" / "module"
HELLO = {
    "name": "hello",
    "description": "A hello-world module: replace its echo tool with your own.",
}
# A valid package name, swapped for the repo template's own Jinja after rendering.
PACKAGE = "template_package_name_placeholder"
# Where the rendered module lands in template/, as the repo template's paths spell it.
APP_ONLY = "{% if kind == 'app' %}modules{% endif %}"
HELLO_DIRS = {
    f"src/{PACKAGE}/modules/hello": f"template/src/{{{{ package_name }}}}/{APP_ONLY}/hello",
    "tests/modules/hello": f"template/tests/{APP_ONLY}/hello",
}


def render(dst: Path) -> Path:
    run_copy(str(ROOT), dst, data=ANSWERS, vcs_ref="HEAD", defaults=True, quiet=True)
    return dst


def hello_sources() -> dict[Path, str]:
    """The seeded hello module's template/ sources, keyed by path relative to this repo."""
    sources: dict[Path, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        run_copy(
            str(SCAFFOLD), out, data={**HELLO, "package_name": PACKAGE}, defaults=True, quiet=True
        )
        for path in sorted(p for p in out.rglob("*") if p.is_file()):
            rel = str(path.relative_to(out))
            rendered, target = next(
                (r, t) for r, t in HELLO_DIRS.items() if rel.startswith(f"{r}/")
            )
            text = path.read_text().replace(PACKAGE, "{{ package_name }}")
            suffix = ".jinja" if "{{ package_name }}" in text else ""
            sources[Path(target + rel.removeprefix(rendered) + suffix)] = text
    return sources


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / "p")
        for path in SHARED:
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
