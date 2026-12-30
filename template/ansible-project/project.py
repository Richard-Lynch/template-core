# managed by template-core
"""What the ansible-project stack's make targets run (stack.mk here): `project.py ROOT ACTION`.

ROOT is the Ansible project: site.yml, inventory/, roles/, molecule/. Nothing here connects to a
host of its inventory: that is read, never run against. Scenarios run on Molecule's own targets.

- `static`: the project has what the gate needs; requirements.yml pins each collection to one
  version; the inventory resolves; no play or role names one of its hosts, or a host of a scenario,
  where a group or a variable belongs; and every play parses.
- `lint`: ansible-lint, with the project's own .ansible-lint if it has one.
- `test`: each scenario in molecule/ is converged, converged again (a change fails) and verified.
  The three steps are asked for by name, so a scenario's own `test_sequence` can't leave one out,
  and one without a converge.yml or a verify.yml fails.

Inherited ANSIBLE_* and MOLECULE_* variables are dropped, so what passes here passes in CI.
Collections go to CACHE, a directory for each content of requirements.yml; everything else a run
writes goes to a directory of its own, which is removed afterwards.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

CACHE = Path(os.environ.get("ANSIBLE_PROJECT_CACHE", "/tmp/ansible-project"))  # noqa: S108
# What the gate can't work without, and what each is for.
NEEDED = {
    "site.yml": "the site play",
    "inventory": "the inventory",
    "roles": "the project's own roles",
    "molecule": "the scenarios that `make ansible-project-test` runs",
}
SCENARIO = ("molecule.yml", "converge.yml", "verify.yml")
STEPS = ("converge", "idempotence", "verify")
EXACT = re.compile(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?")
COMMIT = re.compile(r"[0-9a-f]{40}")
# The controller itself: a play may name it.
CONTROLLER = {"localhost", "127.0.0.1", "::1"}
NAMES_HOSTS = {"hosts", "delegate_to"}
# Inventory sources that are read from a file. Any other kind asks a service, or is a program.
STATIC_SOURCES = "yaml,ini,constructed"


class ProjectError(Exception):
    """The action can't be carried out, or the project fails it; the message says why."""


@dataclass(frozen=True)
class Targets:
    """The hosts a play or role may not name: their names, and the addresses they are reached at."""

    names: frozenset[str]
    addresses: frozenset[str]


def run(*argv: str, cwd: Path, env: dict[str, str]) -> None:
    print("+", *argv, flush=True)
    done = subprocess.run(argv, cwd=cwd, env=env, check=False)  # noqa: S603
    if done.returncode:
        msg = f"`{' '.join(argv[:2])}` failed (exit {done.returncode})"
        raise ProjectError(msg)


def require_layout(root: Path) -> None:
    missing = [f"{name} ({why})" for name, why in NEEDED.items() if not (root / name).exists()]
    if missing:
        msg = f"{root} has no {', no '.join(missing)}: see docs/template/ansible-project.md"
        raise ProjectError(msg)
    scenarios(root)


def scenarios(root: Path) -> list[Path]:
    """Every scenario, each with all it needs to prove something."""
    found = sorted(path.parent for path in (root / "molecule").glob("*/molecule.yml"))
    if not found:
        msg = f"{root / 'molecule'} has no scenario (<name>/molecule.yml): nothing would be tested"
        raise ProjectError(msg)
    for scenario in found:
        if lost := [name for name in SCENARIO if not (scenario / name).is_file()]:
            msg = f"molecule/{scenario.name} has no {' and no '.join(lost)}: it would prove nothing"
            raise ProjectError(msg)
    return found


def requirements(root: Path) -> Path | None:
    """The project's collection requirements, checked: each names exactly one version."""
    places = (root / "requirements.yml", root / "collections" / "requirements.yml")
    path = next((place for place in places if place.is_file()), None)
    if path is None:
        return None
    wanted = yaml.safe_load(path.read_text()) or {}
    if not isinstance(wanted, dict) or wanted.get("roles"):
        msg = f"{path.name} may hold `collections:` only: the project's roles are its own, in roles/"
        raise ProjectError(msg)
    entries = wanted.get("collections") or []
    loose = [
        str(entry.get("name", entry) if isinstance(entry, dict) else entry)
        for entry in entries
        if not isinstance(entry, dict) or not pinned(str(entry.get("version", "")))
    ]
    if loose:
        msg = f"{path.name} does not pin {', '.join(loose)} to one version (`version: 1.2.3`)"
        raise ProjectError(msg)
    return path if entries else None


def pinned(version: str) -> bool:
    return bool(EXACT.fullmatch(version) or COMMIT.fullmatch(version))


def environment(root: Path, scratch: Path) -> dict[str, str]:
    """An environment in which only the project configures Ansible, with its collections installed."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANSIBLE_", "MOLECULE_"))}
    path = requirements(root)
    content = path.read_bytes() if path else b""
    collections = CACHE / "collections" / hashlib.sha256(content).hexdigest()[:16]
    env |= {
        "ANSIBLE_HOME": str(scratch / "home"),
        "ANSIBLE_COLLECTIONS_PATH": str(collections),
        "ANSIBLE_ROLES_PATH": str(root / "roles"),
        "ANSIBLE_INVENTORY_ENABLED": STATIC_SOURCES,
        "ANSIBLE_INVENTORY_ANY_UNPARSED_IS_FAILED": "true",
        "ANSIBLE_NOCOWS": "1",
        "MOLECULE_EPHEMERAL_DIRECTORY": str(scratch / "molecule"),
    }
    if (root / "ansible.cfg").is_file():
        env["ANSIBLE_CONFIG"] = str(root / "ansible.cfg")
    if path and not collections.is_dir():
        install(path, collections, env)
    return env


def install(path: Path, collections: Path, env: dict[str, str]) -> None:
    """``path``'s collections in ``collections``: whole or not at all, as the last step is a rename."""
    collections.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=collections.parent) as partial:
        new = Path(partial) / "new"
        argv = ("ansible-galaxy", "collection", "install", "-r", str(path), "-p", str(new))
        run(*argv, cwd=path.parent, env=env)
        new.rename(collections)


def resolved(root: Path, env: dict[str, str]) -> dict[str, dict[str, object]]:
    """The inventory's hosts and their variables. Its text is never printed: it may hold a secret."""
    argv = ["ansible-inventory", "-i", str(root / "inventory"), "--list"]
    print("+", *argv, flush=True)
    done = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode:
        msg = f"the inventory does not resolve:\n{done.stderr.strip()}"
        raise ProjectError(msg)
    listed = json.loads(done.stdout)
    hosts: dict[str, dict[str, object]] = dict(listed["_meta"]["hostvars"])
    for group in listed.values():  # a host without variables is in its groups only
        hosts |= {name: {} for name in group.get("hosts", []) if name not in hosts}
    if not hosts:
        msg = "the inventory resolves to no host"
        raise ProjectError(msg)
    groups = set(listed) - {"_meta"}
    print(f"the inventory resolves: {len(hosts)} hosts in {len(groups)} groups")
    return {name: variables for name, variables in hosts.items() if name not in groups}


def targets(root: Path, env: dict[str, str]) -> Targets:
    """Every host of the inventory and of the scenarios."""
    hosts = resolved(root, env)
    names = set(hosts)
    for scenario in scenarios(root):
        config = yaml.safe_load((scenario / "molecule.yml").read_text()) or {}
        names |= {str(platform["name"]) for platform in config.get("platforms") or []}
    addresses = {str(v["ansible_host"]) for v in hosts.values() if v.get("ansible_host")}
    addresses = {address for address in addresses if "{" not in address}
    return Targets(frozenset(names - CONTROLLER), frozenset(addresses - CONTROLLER - names))


def plays(root: Path) -> list[Path]:
    books = root / "playbooks"
    return [root / "site.yml", *sorted([*books.glob("*.yml"), *books.glob("*.yaml")])]


def content(root: Path) -> list[Path]:
    """The plays, and every file of the roles."""
    return plays(root) + sorted(path for path in (root / "roles").rglob("*") if path.is_file())


def scalars(node: yaml.Node | None, key: str = "") -> Iterator[tuple[str, yaml.ScalarNode]]:
    """Every value below ``node`` with the key it is under. Nodes, so an Ansible tag is no error."""
    if isinstance(node, yaml.ScalarNode):
        yield key, node
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from scalars(item, key)
    elif isinstance(node, yaml.MappingNode):
        for name, value in node.value:
            yield from scalars(name)
            yield from scalars(value, str(name.value).rpartition(".")[2])


def hard_coded(root: Path, known: Targets) -> list[str]:
    """`file:line: what` for each place that names a host: `hosts:` and `delegate_to:` of one, a
    quoted name in an expression (`inventory_hostname == 'x'`), and an address anywhere."""
    found: list[str] = []
    for path in content(root):
        try:
            text = path.read_text()
        except UnicodeDecodeError:  # an image or an archive that a role installs
            print(f"not read for hosts, no text: {path.relative_to(root)}")
            continue
        where = path.relative_to(root)
        for number, line in enumerate(text.splitlines(), 1):
            words = set(re.findall(r"[\w.:-]+", line))
            words |= {word.rpartition(":")[0] for word in words}
            found += [f"{where}:{number}: the address {word}" for word in words & known.addresses]
        if path.suffix not in {".yml", ".yaml"} or "templates" in where.parts:
            quoted = [(n, line) for n, line in enumerate(text.splitlines(), 1) if "{" in line]
            found += [f"{where}:{n}: {name}" for n, line in quoted for name in named(line, known)]
            continue
        try:
            documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
        except yaml.YAMLError as error:
            msg = f"{where} is no YAML: {error}"
            raise ProjectError(msg) from None
        for key, node in (pair for document in documents for pair in scalars(document)):
            number = node.start_mark.line + 1
            parts = re.split(r"[,:]", node.value) if key in NAMES_HOSTS else []
            direct = {part.strip().lstrip("!&") for part in parts} & known.names
            names = direct | set(named(node.value, known))
            found += [f"{where}:{number}: the host {name}" for name in sorted(names)]
    return sorted(set(found))


def named(text: str, known: Targets) -> list[str]:
    """The hosts that ``text`` quotes."""
    return sorted({m[2] for m in re.finditer(r"(['\"])([\w.-]+)\1", text)} & known.names)


def static(root: Path, env: dict[str, str]) -> None:
    if found := hard_coded(root, targets(root, env)):
        msg = "a host is named where a group or a variable belongs:\n  " + "\n  ".join(found)
        raise ProjectError(msg)
    print("no play or role names a host")
    argv = ("ansible-playbook", "--syntax-check", "-i", str(root / "inventory"))
    run(*argv, *(str(play.relative_to(root)) for play in plays(root)), cwd=root, env=env)


def lint(root: Path, env: dict[str, str]) -> None:
    config = next((c for c in (".ansible-lint", ".ansible-lint.yml") if (root / c).is_file()), None)
    options = ["-c", config] if config else []
    paths = [name for name in ("site.yml", "playbooks", "roles", "molecule") if (root / name).exists()]
    run("ansible-lint", "--offline", *options, *paths, cwd=root, env=env)


def test(root: Path, env: dict[str, str]) -> None:
    for scenario in scenarios(root):
        for step in STEPS:
            run("molecule", step, "--scenario-name", scenario.name, cwd=root, env=env)
        shutil.rmtree(env["MOLECULE_EPHEMERAL_DIRECTORY"], ignore_errors=True)
        print(f"molecule/{scenario.name}: converged, changed nothing the second time, verified")


ACTIONS = {"static": static, "lint": lint, "test": test}


def main() -> int:
    parser = argparse.ArgumentParser(description="the Ansible project's gate")
    parser.add_argument("root", type=Path)
    parser.add_argument("action", choices=ACTIONS)
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        require_layout(root)
        with tempfile.TemporaryDirectory(prefix="ansible-project-") as scratch:
            ACTIONS[args.action](root, environment(root, Path(scratch)))
    except ProjectError as error:
        print(f"ansible-project {args.action}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
