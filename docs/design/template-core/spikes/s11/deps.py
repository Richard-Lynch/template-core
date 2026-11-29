"""deps: derive MODULE.md depends_on from imports; check forbidden imports (stdlib only).

usage: deps.py ROOT PKG [--check | --sync [MODULE]]
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

LAYERS = {"domain": 0, "ports": 1, "adapters": 2}
FRAMEWORKS = {"fastapi", "fastmcp", "sqlalchemy", "procrastinate", "starlette"}
FM = re.compile(r"\A---\n(.*?\n)---\n", re.S)
KEY = re.compile(r"^([a-z_]+):[ \t]*(.*)$")


def parse_fm(text: str, where: str) -> dict[str, object]:
    """Strict YAML subset: `key: scalar` or `key: [a, b]`, one per line, # comments."""
    m = FM.match(text)
    if not m:
        raise SystemExit(f"{where}: no '---' frontmatter at the top")
    out: dict[str, object] = {}
    for n, line in enumerate(m.group(1).splitlines(), 2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k = KEY.match(line)
        if not k:
            raise SystemExit(
                f"{where}:{n}: not 'key: value' (frontmatter is a flat YAML subset)"
            )
        key, val = k.group(1), k.group(2).split(" #")[0].strip()
        if val.startswith("["):
            if not val.endswith("]"):
                raise SystemExit(f"{where}:{n}: flow list must close on the same line")
            out[key] = [
                v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()
            ]
        elif val in {"true", "false"}:
            out[key] = val == "true"
        else:
            out[key] = val.strip("'\"")
    return out


def set_depends_on(text: str, deps: list[str]) -> str:
    """Rewrite only the depends_on line inside the frontmatter; body and other keys untouched."""
    m = FM.match(text)
    assert m
    fm = re.sub(
        r"(?m)^depends_on:.*$", f"depends_on: [{', '.join(deps)}]", m.group(1), count=1
    )
    if "depends_on:" not in fm:
        fm += f"depends_on: [{', '.join(deps)}]\n"
    return f"---\n{fm}---\n" + text[m.end() :]


def imports(path: Path, pkg: str) -> list[tuple[str, int]]:
    """Absolute dotted targets imported anywhere in the file (incl. function-level), with lines."""
    tree = ast.parse(path.read_bytes(), str(path))
    me = path.with_suffix("").parts
    mod = ".".join(me[me.index(pkg) :])
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(a.name, node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:  # resolve relative imports (ruff bans them; handled anyway)
                pkgparts = mod.split(".")[: None if path.name == "__init__.py" else -1]
                pkgparts = pkgparts[: len(pkgparts) - node.level + 1]
                base = ".".join([*pkgparts, base] if base else pkgparts)
            out += [(f"{base}.{a.name}", node.lineno) for a in node.names]
    return out


def where_in(dotted: str, prefix: str) -> tuple[str, str] | None:
    """('a', 'domain') for pkg.modules.a.domain.x; None outside the modules package."""
    if not dotted.startswith(prefix + "."):
        return None
    rest = dotted[len(prefix) + 1 :].split(".")
    return rest[0], (rest[1] if len(rest) > 1 else "")


def scan(src: Path, pkg: str) -> tuple[dict[str, set[str]], list[str]]:
    prefix, actual, errors = f"{pkg}.modules", {}, []
    mods = sorted(p.parent.name for p in (src / pkg / "modules").glob("*/MODULE.md"))
    for m in mods:
        actual[m] = set()
        for f in sorted((src / pkg / "modules" / m).rglob("*.py")):
            rel = f.relative_to(src.parent)
            layer = f.relative_to(src / pkg / "modules" / m).parts[0]
            for target, line in imports(f, pkg):
                loc, top = f"{rel}:{line}", target.split(".")[0]
                if layer == "domain" and top in FRAMEWORKS:
                    errors.append(
                        f"{loc}: domain imports {top}; move it to {m}/adapters"
                    )
                hit = where_in(target, prefix)
                if not hit:
                    continue
                other, olayer = hit
                if other == m:
                    if LAYERS.get(olayer, -1) > LAYERS.get(layer, 9):
                        errors.append(
                            f"{loc}: {m}.{layer} imports {m}.{olayer}; define a port "
                            f"in {m}/ports and implement it in adapters"
                        )
                elif m == "common":
                    errors.append(
                        f"{loc}: common imports module {other}; common stays generic, "
                        f"move the shared code into common"
                    )
                elif other != "common":
                    actual[m].add(other)
                    if olayer not in {"ports", ""}:
                        errors.append(
                            f"{loc}: {m} reaches into {other}.{olayer}; go through "
                            f"{other}.ports"
                        )
    return actual, errors


def cycles(graph: dict[str, set[str]]) -> list[str]:
    seen, stack, found = set(), [], []

    def visit(n: str) -> None:
        if n in stack:
            found.append(" -> ".join([*stack[stack.index(n) :], n]))
            return
        if n in seen:
            return
        seen.add(n)
        stack.append(n)
        for d in sorted(graph.get(n, ())):
            visit(d)
        stack.pop()

    for n in sorted(graph):
        visit(n)
    return found


def main(argv: list[str]) -> int:
    root, pkg, mode = Path(argv[0]), argv[1], (argv[2] if len(argv) > 2 else "--check")
    only = argv[3] if len(argv) > 3 else None
    src = root / "src"
    actual, errors = scan(src, pkg)
    errors += [
        f"cycle between modules: {c}; break it with a port or move code to common"
        for c in cycles(actual)
    ]
    stale = []
    for m, deps in actual.items():
        md = src / pkg / "modules" / m / "MODULE.md"
        text = md.read_text()
        declared = set(parse_fm(text, str(md)).get("depends_on") or [])  # type: ignore[arg-type]
        if mode == "--sync" and (only in {None, m}):
            new = set_depends_on(text, sorted(deps))
            if new != text:
                md.write_text(new)
                print(f"{md}: depends_on {sorted(declared)} -> {sorted(deps)}")
        elif declared != deps:
            extra, missing = sorted(declared - deps), sorted(deps - declared)
            stale.append(
                f"{md}: MODULE.md is stale for `{m}` (imports {missing or '-'} not "
                f"declared; declares {extra or '-'} not imported): run `make deps-sync`"
            )
    for line in stale + errors:
        print(line, file=sys.stderr)
    return 1 if stale or errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
