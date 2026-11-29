"""Module dependencies: MODULE.md `depends_on` from the code's imports, and the import rules.

managed by template-core (moves into devkit-core's `dk deps` later). Stdlib only.

    python3 tools/deps.py check           fail on a stale depends_on or a forbidden import
    python3 tools/deps.py sync [MODULE]   rewrite depends_on from the imports (its only writer)
    python3 tools/deps.py show            each module's declared and actual dependencies

`make deps`, `make deps-sync [MODULE=]`, and the `module-deps` prek hook run it. Modules are the
directories with a MODULE.md under `<stack>/src/<package>/modules/`. The rules, each reported with
the file, the line and the fix:

- a module imports another only through that module's `ports` (or its package), and only as
  declared in `depends_on` (`common` is implicit; `make deps-sync` declares the rest);
- `common` imports no other module;
- inside a module, domain < ports < adapters (import-linter checks it too);
- `domain` imports no framework;
- modules form no cycle.
"""

import ast
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMON = "common"
LAYERS = {"domain": 0, "ports": 1, "adapters": 2}
FRAMEWORKS = {"fastapi", "fastmcp", "httpx2", "procrastinate", "sqlalchemy", "starlette", "typer"}
FRONTMATTER = re.compile(r"\A---\n(.*?\n)---\n", re.DOTALL)
KEY = re.compile(r"^([a-z_]+):[ \t]*(.*)$")


class DepsError(Exception):
    """A MODULE.md that can't be read."""


def frontmatter(text: str, where: str) -> dict[str, str | bool | list[str]]:
    """The flat YAML subset: `key: scalar` or `key: [a, b]`, one per line, `#` comments."""
    found = FRONTMATTER.match(text)
    if not found:
        msg = f"{where}: no '---' frontmatter at the top"
        raise DepsError(msg)
    out: dict[str, str | bool | list[str]] = {}
    for number, line in enumerate(found.group(1).splitlines(), 2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pair = KEY.match(line)
        if not pair:
            msg = f"{where}:{number}: not 'key: value' (frontmatter is a flat YAML subset)"
            raise DepsError(msg)
        key, value = pair.group(1), pair.group(2).split(" #")[0].strip()
        if value.startswith("["):
            if not value.endswith("]"):
                msg = f"{where}:{number}: a list must close on the same line"
                raise DepsError(msg)
            out[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        elif value in {"true", "false"}:
            out[key] = value == "true"
        else:
            out[key] = value.strip("'\"")
    return out


def with_depends_on(text: str, deps: list[str]) -> str:
    """``text`` with only the frontmatter's depends_on line rewritten."""
    found = FRONTMATTER.match(text)
    if not found:
        return text
    line = f"depends_on: [{', '.join(deps)}]"
    head = found.group(1)
    if re.search(r"(?m)^depends_on:", head):
        head = re.sub(r"(?m)^depends_on:.*$", line, head, count=1)
    else:
        head += line + "\n"
    return f"---\n{head}---\n" + text[found.end() :]


@dataclass
class Module:
    """One module: where it is, what it declares, what it imports."""

    name: str
    path: Path
    declared: set[str]
    actual: set[str] = field(default_factory=set)


@dataclass
class Package:
    """A stack's package with modules: ``<stack>/src/<package>/modules``."""

    name: str
    modules_dir: Path
    modules: dict[str, Module] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def imports(path: Path, dotted: str) -> list[tuple[str, int]]:
    """Absolute dotted names imported anywhere in ``path`` (function-level too), with lines."""
    tree = ast.parse(path.read_bytes(), str(path))
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:  # Ruff bans relative imports; resolve them anyway
                parts = dotted.split(".")[: None if path.name == "__init__.py" else -1]
                parts = parts[: len(parts) - node.level + 1]
                base = ".".join([*parts, base] if base else parts)
            out += [(f"{base}.{alias.name}", node.lineno) for alias in node.names]
    return out


def check_import(package: Package, module: Module, layer: str, target: str, where: str) -> None:
    """Record ``target`` as a dependency of ``module``, or an error if it breaks a rule."""
    top = target.split(".", 1)[0]
    if layer == "domain" and top in FRAMEWORKS:
        package.errors.append(f"{where}: domain imports {top}; move it to {module.name}/adapters")
    prefix = f"{package.name}.modules."
    if not target.startswith(prefix):
        return
    other, _, rest = target.removeprefix(prefix).partition(".")
    other_layer = rest.split(".", 1)[0]
    if other == module.name:
        if LAYERS.get(other_layer, -1) > LAYERS.get(layer, len(LAYERS)):
            package.errors.append(
                f"{where}: {module.name}.{layer} imports {module.name}.{other_layer}; define a "
                f"port in {module.name}/ports and implement it in adapters"
            )
    elif module.name == COMMON:
        package.errors.append(
            f"{where}: common imports module {other}; common stays generic: move the shared "
            "code into common"
        )
    elif other != COMMON:
        module.actual.add(other)
        if other_layer not in {"ports", ""}:
            package.errors.append(
                f"{where}: {module.name} reaches into {other}.{other_layer}; go through "
                f"{other}.ports"
            )


def scan(modules_dir: Path) -> Package:
    package = Package(modules_dir.parent.name, modules_dir)
    for md in sorted(modules_dir.glob("*/MODULE.md")):
        declared = frontmatter(md.read_text(), str(md.relative_to(ROOT))).get("depends_on")
        if not isinstance(declared, list):
            msg = f"{md.relative_to(ROOT)}: depends_on must be a list: run `make deps-sync`"
            raise DepsError(msg)
        module = Module(md.parent.name, md.parent, set(declared))
        package.modules[module.name] = module
        for source in sorted(module.path.rglob("*.py")):
            layer = source.relative_to(module.path).parts[0].removesuffix(".py")
            dotted = ".".join(source.relative_to(modules_dir.parent.parent).with_suffix("").parts)
            for target, line in imports(source, dotted):
                where = f"{source.relative_to(ROOT)}:{line}"
                check_import(package, module, layer, target, where)
    return package


def cycles(graph: dict[str, set[str]]) -> list[str]:
    seen: set[str] = set()
    stack: list[str] = []
    found: list[str] = []

    def visit(node: str) -> None:
        if node in stack:
            found.append(" -> ".join([*stack[stack.index(node) :], node]))
            return
        if node in seen:
            return
        seen.add(node)
        stack.append(node)
        for dep in sorted(graph.get(node, ())):
            visit(dep)
        stack.pop()

    for node in sorted(graph):
        visit(node)
    return found


def packages() -> list[Package]:
    return [scan(d) for d in sorted(ROOT.glob("*/src/*/modules")) if d.is_dir()]


def check(package: Package) -> list[str]:
    graph = {name: module.actual for name, module in package.modules.items()}
    problems = [
        f"cycle between modules: {cycle}; break it with a port or move the code into common"
        for cycle in cycles(graph)
    ]
    for module in package.modules.values():
        if module.declared != module.actual:
            missing = sorted(module.actual - module.declared) or "-"
            extra = sorted(module.declared - module.actual) or "-"
            problems.append(
                f"{(module.path / 'MODULE.md').relative_to(ROOT)}: MODULE.md is stale for "
                f"`{module.name}` (imports {missing} not declared; declares {extra} not "
                "imported): run `make deps-sync`"
            )
    return problems + package.errors


def sync(package: Package, only: str | None) -> None:
    if only is not None and only not in package.modules:
        msg = f"no module {only!r} in {package.modules_dir.relative_to(ROOT)}"
        raise DepsError(msg)
    for module in package.modules.values():
        if only not in {None, module.name}:
            continue
        md = module.path / "MODULE.md"
        text = md.read_text()
        new = with_depends_on(text, sorted(module.actual))
        if new != text:
            md.write_text(new)
            before, after = sorted(module.declared), sorted(module.actual)
            print(f"{md.relative_to(ROOT)}: depends_on {before} -> {after}")


def show(package: Package) -> None:
    for module in package.modules.values():
        line = f"{module.name}: depends_on {sorted(module.declared)}"
        if module.declared != module.actual:
            line += f", imports {sorted(module.actual)} (stale: `make deps-sync`)"
        print(line)


def main(argv: list[str]) -> int:
    match argv:
        case ["check"] | []:
            problems = [p for package in packages() for p in check(package)]
            for problem in problems:
                print(problem, file=sys.stderr)
            return 1 if problems else 0
        case ["sync", *only] if len(only) <= 1:
            for package in packages():
                sync(package, only[0] if only else None)
        case ["show"]:
            for package in packages():
                show(package)
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except DepsError as error:
        sys.exit(f"deps.py: {error}")
