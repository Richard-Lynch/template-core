"""Keep this repo's derived files in step with their sources. tests/test_repo.py fails until then.

- The files this repo shares with every generated repo, copied from a fresh render (D38).
- The `hello` example of template/python/, which is python/scaffold/feature rendered as `make module
  NAME=hello` would (D64): the module template is the one source, exercised by every render. Its
  `interfaces`, `db` and `worker` conditionals pass through unrendered, as the repo template's own
  Jinja (`db` as `'db' in stacks`, `worker` as `'worker' in interfaces`), so hello follows each
  repo's answers exactly as a module made by `make module` does: with the db stack its repository,
  and with the worker interface its background job, are the examples.

- The `hello` example of template/web/, which is web/scaffold/feature rendered as `make module
  NAME=hello` renders web's half (no conditionals: every repo with web gets the same).

- The lifecycle docs (README.md's table, the generated repos' docs/template/lifecycles.md), from
  lifecycles.toml and each layer's (tools/lifecycles.py).

- The generated repos' layer docs index (docs/template/README.md), from each layer's PURPOSE.md
  (tools/docs_index.py).

- The combinations the tests render (tests/kit/combos.json), chosen from each layer's axes and
  questions (tests/kit/tiers.py), so that no test process has to search for them.

- The shared workflows the template calls (tests/kit/workflows/), as they are at the pinned tags
  (tools/kept_workflows.py). Only a file at a new pin is downloaded.

Usage: `make dogfood` after changing any of these sources.
"""

import re
import shutil
import sys
import tempfile
from pathlib import Path

from copier import run_copy

from tests.kit import tiers
from tools import docs_index, kept_workflows, lifecycles

ROOT = Path(__file__).resolve().parents[1]
# Rendered as a python library named like this repo: byte-identical in both places.
SHARED = (
    ".claude/settings.json",
    ".devcontainer/Dockerfile",
    ".devcontainer/stop-when-idle.sh",
    ".editorconfig",
    ".gitattributes",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".github/rulesets/tags.json",
    ".hadolint.yaml",
    "make/bridge.mk",
    "make/prek_lint.py",
    "tools/dev.py",
    "typos.base.toml",
    "zizmor.yml",
)
ANSWERS = {"project_name": "template-core", "kind": "library"}

SCAFFOLD = ROOT / "template" / "python" / "scaffold" / "feature"
HELLO = {
    "name": "hello",
    "description": "A hello-world module: replace its echo tool with your own.",
    "owner": "template",
    "status": "example",
}
ALL_INTERFACES = ["rest", "mcp", "cli", "worker"]  # every interface a module can follow
# A valid package name, swapped for the repo template's own Jinja after rendering.
PACKAGE = "template_package_name_placeholder"
# Where the rendered module lands in template/, as the repo template's paths spell it.
HELLO_DIRS = {
    f"src/{PACKAGE}/modules/hello": "template/python/src/{{ package_name }}/modules/hello",
    "tests/modules/hello": "template/python/tests/modules/hello",
}
WEB_SCAFFOLD = ROOT / "template" / "web" / "scaffold" / "feature"
WEB_HELLO = {
    "name": "hello",
    "description": "A hello-world module: replace its echo page with your own.",
}
WEB_HELLO_DIR = "template/web/src/modules/hello"
# A scaffold tag (a block or an expression): kept for the repo template when it reads `interfaces`
# or `db`; the scaffold's `db` (`make module` passes it with the db stack) is the repo's stack.
TAG = re.compile(r"\[%(-?)(.*?)(-?)%\]|\[\[(.*?)\]\]", re.DOTALL)
DB = re.compile(r"\bdb\b")
WORKER = re.compile(r"\bworker\b")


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
        read = block or expression or ""
        keep = (
            "interfaces" in read or DB.search(read) is not None or WORKER.search(read) is not None
        )
        if block:
            block = WORKER.sub("'worker' in interfaces", DB.sub("'db' in stacks", block))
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
    dst: Path,
    data: dict[str, object],
    interfaces: list[str],
    *,
    keep_interfaces: bool,
) -> Path:
    """The module template rendered into ``dst`` for an app serving ``interfaces``.

    They are passed as `make module` (`dk module new`) passes the app's answer; the `interfaces`
    tags are kept as the repo template's Jinja if asked.
    """
    source = SCAFFOLD
    with tempfile.TemporaryDirectory() as tmp:
        if keep_interfaces:
            source = Path(tmp) / "scaffold"
            shutil.copytree(SCAFFOLD, source)
            for path in source.rglob("*.tmpl"):
                path.write_text(passthrough(path.read_text()))
        run_copy(
            str(source),
            dst,
            # Every option on unless ``data`` says otherwise: kept tags decide in the repo template.
            data={
                **(options := {"db": True, "worker": True, **data}),
                "interfaces": interfaces,
                "stacks": ["python", "db"] if options["db"] else ["python"],
            },
            defaults=True,
            quiet=True,
        )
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


def web_hello_sources() -> dict[Path, str]:
    """The web hello example's template/ sources, keyed by path relative to this repo."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        run_copy(str(WEB_SCAFFOLD), out, data=WEB_HELLO, defaults=True, quiet=True)
        rendered = out / "src" / "modules" / "hello"
        return {
            Path(WEB_HELLO_DIR) / path.relative_to(rendered): path.read_text()
            for path in sorted(p for p in rendered.rglob("*") if p.is_file())
        }


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / "p")
        for path in SHARED:
            (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out / path, ROOT / path)
            print(f"dogfood: {path}")
    # Each stack can be rendered alone. Keep imports local to the stack the host checked.
    installer = ROOT / "template" / "ansible" / "collection_source.py"
    shutil.copy2(installer, installer.parents[1] / "deploy" / installer.name)
    print("dogfood: template/deploy/collection_source.py")
    for target in HELLO_DIRS.values():
        shutil.rmtree(ROOT / target, ignore_errors=True)
    for path, text in hello_sources().items():
        (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / path).write_text(text)
        print(f"dogfood: {path}")
    shutil.rmtree(ROOT / WEB_HELLO_DIR, ignore_errors=True)
    for path, text in web_hello_sources().items():
        (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / path).write_text(text)
        print(f"dogfood: {path}")
    for written in [*lifecycles.write(), *docs_index.write(), *kept_workflows.write()]:
        print(f"dogfood: {written.relative_to(ROOT)}")
    tiers.COMBOS_FILE.write_text(tiers.dumps())
    print(f"dogfood: {tiers.COMBOS_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
