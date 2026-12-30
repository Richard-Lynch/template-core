# managed by template-core
"""What the ansible-project stack's make targets run (stack.mk here): `project.py ROOT ACTION`.

ROOT is the Ansible project: site.yml, inventory/, roles/, molecule/. Nothing here connects to a
host of its inventory: that is read, never run against. Scenarios run on Molecule's own targets.

- `static`: the project has what the gate needs; requirements.yml pins each collection to one
  version; the inventory resolves; a play or a task takes its hosts from a group, a variable or
  `localhost`, and nothing names one of the inventory's; and every play parses.
- `lint`: ansible-lint, with the project's own .ansible-lint if it has one.
- `test`: each scenario in molecule/ is converged, converged again (a change fails) and verified.
  The three steps are asked for by name, so a scenario's own `test_sequence` can't leave one out,
  and one without a converge.yml or a verify.yml fails.

Inherited ANSIBLE_* and MOLECULE_* variables are dropped, so what passes here passes in CI.
Collections go to CACHE, a directory for each content of requirements.yml; everything else a run
writes goes to a directory of its own, which is removed afterwards.

What is read from a file or a program is checked as it is read (`Collection`, `Scenario`, `Inventory`).
An error says where, never what is there: a value, or a parser's quote of the line, may be a secret.
Only ansible-lint, Molecule and ansible-galaxy print for themselves, and none is given the inventory.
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
from urllib.parse import urlsplit

import yaml

# S108: this user's own cache, in a container or a CI runner of its own; each entry is a rename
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
COLLECTION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*")
# Requirements that something else would install, or that would be passed over, beside requirements.yml.
STRAY = (
    "requirements.yaml", "collections.yml", "collections.yaml", "collections/requirements.yaml",
    "roles/requirements.yml", "roles/requirements.yaml", "molecule/*/requirements.y*ml",
    "molecule/*/collections.y*ml",
)  # fmt: skip
# The controller itself: a play may name it.
CONTROLLER = {"localhost", "127.0.0.1", "::1"}
NAMES_HOSTS = {"hosts", "delegate_to"}
# Where a connection goes, whatever the inventory says.
CONNECTS_TO = {"delegate_to", "ansible_host", "ansible_ssh_host"}
EVERY_HOST = {"all", "ungrouped", "*"}  # patterns that every inventory has
EXPRESSION = re.compile(r"\{\{.*?\}\}", re.DOTALL)
QUOTED = re.compile(r"(?P<before>.*?)(?P<quote>['\"])(?P<text>.*?)(?P=quote)", re.DOTALL)
# What stands before a quoted text that is itself the host: an expression's opening braces,
# `hostvars['x'`, `default('x'`, `or 'x'` and `else 'x'`.
IS_THE_HOST = re.compile(r"(?:\{\{|\bhostvars\s*\[|\b(?:default|d)\(|\bor\b|\belse\b)\s*$")
# Inventory sources that are read from a file. Any other kind asks a service, or is a program.
STATIC_SOURCES = "yaml,ini,constructed"


class ProjectError(Exception):
    """The action can't be carried out, or the project fails it; the message says why."""


@dataclass(frozen=True)
class Collection:
    """An entry of requirements.yml: a collection of a Galaxy server at one version, or a git
    repository at one commit."""

    name: str
    version: str
    source: str | None


@dataclass(frozen=True)
class Scenario:
    """What a molecule.yml says of its targets."""

    platforms: frozenset[str]
    groups: frozenset[str]


@dataclass(frozen=True)
class Inventory:
    """The inventory, resolved: each host with the literal address it is reached at, if it has one."""

    hosts: dict[str, str | None]
    groups: frozenset[str]


@dataclass(frozen=True)
class Targets:
    """What a play or role may name, the inventory's ``groups``, and what nothing may: its hosts'
    ``names`` and ``addresses``. ``synthetic`` hosts and ``theirs``, their groups, are the scenarios'
    own: files in molecule/ may name them, and nothing else may."""

    names: frozenset[str]
    addresses: frozenset[str]
    groups: frozenset[str] = frozenset()
    synthetic: frozenset[str] = frozenset()
    theirs: frozenset[str] = frozenset()


def mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        msg = f"{where} is no mapping of names to values"
        raise ProjectError(msg)
    return {str(key): item for key, item in value.items()}


def sequence(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        msg = f"{where} is no list"
        raise ProjectError(msg)
    return list(value)


def words(value: object, where: str) -> list[str]:
    found = [item for item in sequence(value, where) if isinstance(item, str)]
    if len(found) != len(sequence(value, where)):
        msg = f"{where} is no list of texts"
        raise ProjectError(msg)
    return found


def text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        msg = f"{where} is no text (quote a number)"
        raise ProjectError(msg)
    return value


def read(path: Path, root: Path) -> str:
    try:
        return path.read_text()
    except UnicodeDecodeError:
        msg = f"{path.relative_to(root)} is no UTF-8 text"
        raise ProjectError(msg) from None


def not_yaml(error: yaml.YAMLError, where: Path) -> ProjectError:
    """Where the parser stopped. Its own words quote the line."""
    mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
    place = f":{mark.line + 1}:{mark.column + 1}" if mark else ""
    return ProjectError(f"{where}{place} is no valid YAML")


def load(path: Path, root: Path) -> object:
    where = path.relative_to(root)
    try:
        return yaml.safe_load(read(path, root))
    except yaml.YAMLError as error:
        raise not_yaml(error, where) from None
    except ValueError:  # a value that looks like a date, and is none
        msg = f"{where} has a value that YAML can't read (quote it)"
        raise ProjectError(msg) from None


def places(output: str, root: Path) -> list[str]:
    """`file:line:column` for each place in the project that a program's ``output`` names, and nothing
    else of it: the files are the ones that exist."""
    found = set()
    for path in root.rglob("*"):
        if str(path) in output and path.is_file():
            at = re.compile(re.escape(str(path)) + r"(?::(\d+)(?::(\d+))?|['\"]?[,:]? line (\d+),? column (\d+))?")
            for match in at.finditer(output):
                numbers = [number for number in match.groups() if number]
                found.add(":".join([str(path.relative_to(root)), *numbers]))
    return sorted(found)


def quietly(what: str, *argv: str, cwd: Path, env: dict[str, str]) -> str:
    """The stdout of a program that reads the inventory. When it fails, only where: its messages quote
    lines and values, so whoever runs it by hand sees them, and no log does."""
    print("+", *argv, flush=True)
    # S603: no shell, and every argument is this script's own or a path of the project
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode:
        at = "".join(f"\n  {place}" for place in places(done.stdout + done.stderr, cwd))
        by_hand = f"for the reason, run it yourself in {cwd}: its messages may quote a secret"
        msg = f"{what} (`{argv[0]}` exit {done.returncode}){at}\n{by_hand}"
        raise ProjectError(msg)
    return done.stdout


def run(*argv: str, cwd: Path, env: dict[str, str]) -> None:
    print("+", *argv, flush=True)
    # S603: no shell, and every argument is this script's own or a path of the project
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
    for place in found:
        if lost := [name for name in SCENARIO if not (place / name).is_file()]:
            msg = f"molecule/{place.name} has no {' and no '.join(lost)}: it would prove nothing"
            raise ProjectError(msg)
    return found


def requirements(root: Path) -> Path | None:
    """The project's collection requirements, checked: each names exactly one version."""
    if stray := sorted(str(p.relative_to(root)) for glob in STRAY for p in root.glob(glob)):
        msg = f"{', '.join(stray)}: the gate installs requirements.yml only; name every collection there"
        raise ProjectError(msg)
    both = [root / "requirements.yml", root / "collections" / "requirements.yml"]
    there = [place for place in both if place.is_file()]
    if len(there) > 1:
        msg = "requirements.yml and collections/requirements.yml are both there: keep one"
        raise ProjectError(msg)
    if not there:
        return None
    (path,) = there
    where = str(path.relative_to(root))
    wanted = mapping(load(path, root) or {}, where)
    if wanted.get("roles"):
        msg = f"{where} may hold `collections:` only: the project's roles are its own, in roles/"
        raise ProjectError(msg)
    if unknown := set(wanted) - {"collections", "roles"}:
        msg = f"{where} may hold `collections:` only, and has {len(unknown)} other key(s)"
        raise ProjectError(msg)
    entries = sequence(wanted.get("collections") or [], f"{where}: collections")
    pinned = [collection(entry, f"{where}: collections[{n}]") for n, entry in enumerate(entries)]
    return path if pinned else None


def collection(value: object, where: str) -> Collection:
    """An entry, as ansible-galaxy would read it: every place it takes a version from is checked."""
    if isinstance(value, str):
        msg = f"{where} is not pinned: write `name:` and `version: 1.2.3`"
        raise ProjectError(msg)
    entry = mapping(value, where)
    if set(entry) - {"name", "version", "source", "type"}:
        msg = f"{where} may hold name, version, source and type only"
        raise ProjectError(msg)
    name = text(entry.get("name"), f"{where}.name")
    version = text(entry.get("version"), f"{where}.version")
    source = text(entry["source"], f"{where}.source") if "source" in entry else None
    kind = text(entry["type"], f"{where}.type") if "type" in entry else None
    for key, pointer in (("name", name), ("source", source or "")):
        if "," in pointer:  # `c.git,main`: ansible-galaxy takes the version from here
            msg = f"{where}.{key} has a comma, and what follows it would win over `version`"
            raise ProjectError(msg)
        if carries_login(pointer):
            msg = f"{where}.{key} is no address without a login: a credential never goes in this file"
            raise ProjectError(msg)
    if kind == "git" or (kind is None and (is_git(name) or is_git(source or ""))):
        if not COMMIT.fullmatch(version):
            msg = f"{where}.version is no commit (40 hex digits): a tag or a branch of a git repo can move"
            raise ProjectError(msg)
    elif kind not in {None, "galaxy"}:
        msg = f"{where}.type is neither galaxy nor git: nothing pins what a file or an address holds"
        raise ProjectError(msg)
    elif not COLLECTION.fullmatch(name) or is_git(source or ""):
        msg = f"{where}.name is neither `namespace.name` nor a git repository"
        raise ProjectError(msg)
    elif not EXACT.fullmatch(version):
        msg = f"{where}.version is not one version (`version: 1.2.3`)"
        raise ProjectError(msg)
    return Collection(name, version, source)


def is_git(pointer: str) -> bool:
    bare = pointer.partition("#")[0].rstrip("/")
    return pointer.startswith(("git+", "git@")) or bare.endswith(".git")


def carries_login(pointer: str) -> bool:
    """`https://user:token@host/`, or what can't be read as an address. `git@host` is a user only."""
    try:
        parts = urlsplit(pointer.removeprefix("git+"))
        return bool(parts.password or (parts.username and parts.scheme in {"http", "https"}))
    except ValueError:
        return True


def scenario(path: Path, root: Path) -> Scenario:
    """A molecule.yml's own targets. What would give it others is refused: a scenario never runs on
    the inventory's hosts, and installs nothing that requirements.yml doesn't pin."""
    where = str(path.relative_to(root))
    config = mapping(load(path, root) or {}, where)
    names, groups = set(), set()
    listed = sequence(config.get("platforms"), f"{where}: platforms")
    for n, value in enumerate(listed):
        platform = mapping(value, f"{where}: platforms[{n}]")
        names.add(text(platform.get("name"), f"{where}: platforms[{n}].name"))
        groups |= set(words(platform.get("groups") or [], f"{where}: platforms[{n}].groups"))
    if not names:
        msg = f"{where}: platforms is empty: nothing would be tested"
        raise ProjectError(msg)
    if set(mapping(config.get("dependency") or {}, f"{where}: dependency")) - {"name", "enabled"}:
        msg = f"{where}: dependency may hold name and enabled only: the gate installs requirements.yml"
        raise ProjectError(msg)
    provisioner = mapping(config.get("provisioner") or {}, f"{where}: provisioner")
    inventory = mapping(provisioner.get("inventory") or {}, f"{where}: provisioner.inventory")
    links = mapping(inventory.get("links") or {}, f"{where}: provisioner.inventory.links")
    if "hosts" in inventory or "hosts" in links:
        msg = f"{where}: provisioner.inventory gives it other hosts: a scenario runs on its platforms"
        raise ProjectError(msg)
    if any(re.match(r"-i|--inventory", str(node.value)) for _, node in scalars(composed(path, root))):
        msg = f"{where} passes an inventory of its own: a scenario runs on its platforms"
        raise ProjectError(msg)
    return Scenario(frozenset(names), frozenset(groups))


def environment(root: Path, scratch: Path) -> dict[str, str]:
    """An environment in which only the project configures Ansible, with its collections installed."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANSIBLE_", "MOLECULE_"))}
    path = requirements(root)
    content = path.read_bytes() if path else b""
    collections = CACHE / "collections" / hashlib.sha256(content).hexdigest()[:16]
    scratch.mkdir(parents=True, exist_ok=True)
    nobody = scratch / "nobody.yml"  # in place of ansible.cfg's `inventory`, for all but `static`
    nobody.write_text("all: {}\n")
    env |= {
        "ANSIBLE_HOME": str(scratch / "home"),
        "ANSIBLE_INVENTORY": str(nobody),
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


def resolved(root: Path, env: dict[str, str]) -> Inventory:
    """The inventory's hosts and groups. Its text is never printed: it may hold a secret."""
    for path in sorted((root / "inventory").rglob("*.y*ml")):
        composed(path, root)  # says which line is broken, which ansible-inventory may not
    argv = ("ansible-inventory", "-i", str(root / "inventory"), "--list")
    said = quietly("the inventory does not resolve", *argv, cwd=root, env=env)
    where = "ansible-inventory's list"
    try:
        listed = mapping(json.loads(said), where)
    except json.JSONDecodeError:
        msg = f"{where} is no JSON"
        raise ProjectError(msg) from None
    meta = mapping(listed.pop("_meta", {}), f"{where}: _meta")
    variables = mapping(meta.get("hostvars", {}), f"{where}: hostvars")
    hosts: dict[str, str | None] = {}
    for number, (name, value) in enumerate(variables.items()):
        address = mapping(value, f"{where}: hostvars[{number}]").get("ansible_host")
        hosts[name] = address if isinstance(address, str) and "{" not in address else None
    for number, value in enumerate(listed.values()):  # a host without variables is in its groups only
        group = mapping(value, f"{where}: group {number}")
        for name in words(group.get("hosts", []), f"{where}: group {number}: hosts"):
            hosts.setdefault(name, None)
    if not hosts:
        msg = "the inventory resolves to no host"
        raise ProjectError(msg)
    print(f"the inventory resolves: {len(hosts)} hosts in {len(listed)} groups")
    own = {name: address for name, address in hosts.items() if name not in listed}
    return Inventory(own, frozenset(listed))


def targets(root: Path, env: dict[str, str]) -> Targets:
    """Every host and group of the inventory and of the scenarios."""
    inventory = resolved(root, env)
    known = [scenario(place / "molecule.yml", root) for place in scenarios(root)]
    names = frozenset(inventory.hosts) - CONTROLLER
    return Targets(
        names=names,
        addresses=frozenset(filter(None, inventory.hosts.values())) - CONTROLLER - names,
        groups=inventory.groups,
        synthetic=frozenset().union(*(one.platforms for one in known)),
        theirs=frozenset().union(*(one.groups for one in known)),
    )


def plays(root: Path) -> list[Path]:
    books = root / "playbooks"
    return [root / "site.yml", *sorted([*books.glob("*.yml"), *books.glob("*.yaml")])]


def content(root: Path) -> list[Path]:
    """The plays, the tasks beside them, and every file of the roles and of the scenarios."""
    tasks = [p for d in ("playbooks", "tasks", "handlers") for p in (root / d).rglob("*.y*ml")]
    files = [p for d in ("roles", "molecule") for p in (root / d).rglob("*") if p.is_file()]
    return sorted({*plays(root), *tasks, *files})


Keys = tuple[str, ...]


def scalars(node: yaml.Node | None, keys: Keys = ()) -> Iterator[tuple[Keys, yaml.ScalarNode]]:
    """Every value below ``node`` with the keys it is under, each without its collection's name.
    Nodes, so an Ansible tag is no error."""
    if isinstance(node, yaml.ScalarNode):
        yield keys, node
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from scalars(item, keys)
    elif isinstance(node, yaml.MappingNode):
        for name, value in node.value:
            yield from scalars(name)
            yield from scalars(value, (*keys, str(name.value).rpartition(".")[2]))


def composed(path: Path, root: Path) -> yaml.SequenceNode:
    """The file's documents, one node each, as one list."""
    try:
        documents = list(yaml.compose_all(read(path, root), Loader=yaml.SafeLoader))
    except yaml.YAMLError as error:
        raise not_yaml(error, path.relative_to(root)) from None
    return yaml.SequenceNode("documents", [node for node in documents if node])


def hard_coded(root: Path, known: Targets) -> list[str]:
    """`file:line: what` for each place that names a host: one the inventory or a scenario has,
    anywhere, and in a place that says where a task runs, anything that is not permitted."""
    found: list[str] = []
    read_here = content(root)
    for path in read_here:
        where = path.relative_to(root)
        of_scenario = where.parts[0] == "molecule"
        names = known.names if of_scenario else known.names | known.synthetic
        allowed = CONTROLLER | (known.synthetic if of_scenario else set())
        groups = known.groups | EVERY_HOST | (known.theirs if of_scenario else set())
        names -= known.groups | allowed
        try:
            lines = path.read_text().splitlines()
        except UnicodeDecodeError:  # an image or an archive that a role installs
            print(f"not read for hosts, no text: {where}")
            continue
        for number, line in enumerate(lines, 1):
            parts = set(re.findall(r"[\w.:-]+", line))
            parts |= {part.rpartition(":")[0] for part in parts}
            found += [f"{where}:{number}: the address {one}" for one in parts & known.addresses]
        if path.suffix not in {".yml", ".yaml"} or "templates" in where.parts:
            quoted = [(n, line) for n, line in enumerate(lines, 1) if "{" in line]
            found += [f"{where}:{n}: {name}" for n, line in quoted for name in named(line, names)]
            continue
        for keys, node in scalars(composed(path, root)):
            at = f"{where}:{node.start_mark.line + 1}"
            value, key = node.value, keys[-1] if keys else ""
            parts = re.split(r"[,:]", value) if key in NAMES_HOSTS else []
            direct = {part.strip().lstrip("!&") for part in parts} & names
            if here := direct | set(named(value, names)):
                found += [f"{at}: the host {name}" for name in sorted(here)]
            elif keys == ("hosts",) and not where.is_relative_to("roles"):
                if value not in allowed and not permitted(value, groups | allowed):
                    found.append(f"{at}: `hosts` is no group of the inventory, variable or localhost")
            elif (key in CONNECTS_TO or adds_host(keys, value)) and value not in allowed:
                if value not in known.addresses and not permitted(value, allowed):
                    found.append(f"{at}: `{key}` is no variable and not localhost")
            elif key == "import_playbook" and not reads(path, value, read_here):
                found.append(f"{at}: `import_playbook` is no play of site.yml and playbooks/")
    return sorted(set(found))


def named(value: str, names: frozenset[str]) -> list[str]:
    """The hosts of ``names`` that ``value`` quotes."""
    return sorted({m[2] for m in re.finditer(r"(['\"])([\w.-]+)\1", value)} & names)


def permitted(value: str, allowed: frozenset[str] | set[str]) -> bool:
    """Is each part of a host pattern in ``allowed``, or a variable that no literal host stands in for?"""
    for expression in EXPRESSION.findall(value):
        for quoted in QUOTED.finditer(expression):
            literal, before = quoted["text"], quoted["before"]
            a_key = before.rstrip().endswith("[")
            dotted = re.search(r"\w[.:]\w", literal) and not a_key
            if literal not in allowed and (dotted or IS_THE_HOST.search(before)):
                return False
    rest = re.sub(r"\[-?\d*(?::-?\d*)?\]", "", EXPRESSION.sub("", value))  # `racks[0]` is a group's
    parts = [part.strip().lstrip("!&") for part in re.split(r"[,:]", rest)]
    return bool(value.strip()) and all(not part or part in allowed for part in parts)


def adds_host(keys: Keys, value: str) -> bool:
    """Is it the name that `add_host` puts in the running inventory?"""
    if keys[-1:] == ("add_host",):
        return bool(re.search(r"\b(?:name|host|hostname)=(?!\s*['\"]?\{\{)", value))
    return keys[-2:-1] == ("add_host",) and keys[-1] in {"name", "host", "hostname"}


def reads(play: Path, value: str, files: list[Path]) -> bool:
    """Is the play that ``play`` imports one of ``files``, or of a collection that is pinned?"""
    if re.fullmatch(r"\w+\.\w+\.\w+", value) and not value.endswith((".yml", ".yaml")):
        return True
    return (play.parent / value).resolve() in {file.resolve() for file in files}


def static(root: Path, env: dict[str, str]) -> None:
    if found := hard_coded(root, targets(root, env)):
        msg = "a host is named where a group or a variable belongs:\n  " + "\n  ".join(found)
        raise ProjectError(msg)
    print("no play or role names a host")
    argv = ("ansible-playbook", "--syntax-check", "-i", str(root / "inventory"))
    books = [str(play.relative_to(root)) for play in plays(root)]
    quietly("a play does not parse", *argv, *books, cwd=root, env=env)


def lint(root: Path, env: dict[str, str]) -> None:
    # ansible-lint parses the plays, which need their groups to exist. It prints what it likes, so it
    # gets the names alone, and no value of the inventory.
    known = targets(root, env)
    hosts = dict.fromkeys(sorted(known.synthetic))
    groups = sorted((known.groups | known.theirs) - EVERY_HOST)
    names = {"all": {"children": {group: {"hosts": hosts} for group in groups}}}
    Path(env["ANSIBLE_INVENTORY"]).write_text(json.dumps(names))
    config = next((c for c in (".ansible-lint", ".ansible-lint.yml") if (root / c).is_file()), None)
    options = ["-c", config] if config else []
    paths = [name for name in ("site.yml", "playbooks", "roles", "molecule") if (root / name).exists()]
    run("ansible-lint", "--offline", *options, *paths, cwd=root, env=env)


def test(root: Path, env: dict[str, str]) -> None:
    for place in scenarios(root):
        scenario(place / "molecule.yml", root)
        for step in STEPS:
            run("molecule", step, "--scenario-name", place.name, cwd=root, env=env)
        shutil.rmtree(env["MOLECULE_EPHEMERAL_DIRECTORY"], ignore_errors=True)
        print(f"molecule/{place.name}: converged, changed nothing the second time, verified")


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
