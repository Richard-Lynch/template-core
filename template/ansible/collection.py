# managed by template-core
"""What the ansible stack's make targets run (ansible/layer.mk): `collection.py ROOT ACTION`.

ROOT is the collection's directory (the one with galaxy.yml). ansible-test only works inside
`ansible_collections/<namespace>/<name>/`, so `lint`, `sanity`, `units` and `build` run on a copy
of the files git knows (tracked, and new ones it does not ignore) at that path under WORKSPACE,
with the collections galaxy.yml depends on installed beside it from Galaxy. The template's own
tooling is not the collection's content and is left out of the copy: this stack's files, and
beside a collection at the repo's root the template's code directories too.

- `lint`: ansible-lint.
- `sanity`: `ansible-test sanity` on this interpreter, in ansible-test's own venv.
- `units`: `ansible-test units` the same way; nothing to do without tests/unit.
- `build`: the Galaxy tarball in ansible/dist/, with its sha256 beside it.
- `status`: `namespace=`, `name=`, `version=`, `tag=` and `released=true|false` (a GitHub release
  of that tag exists; needs GH_TOKEN and GITHUB_REPOSITORY), one per line, for CI.
- `notes`: the CHANGELOG.md section of galaxy.yml's version, for the GitHub release.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

WORKSPACE = Path(os.environ.get("ANSIBLE_WORKSPACE", "/tmp/ansible-workspace"))  # noqa: S108
STACK = Path(__file__).resolve().parent
DIST = STACK / "dist"
OWN_FILES = {"collection.py", "layer.mk", "pyproject.toml", "uv.lock", "PURPOSE.md"}
TEMPLATE_DIRECTORIES = {STACK.name, ".githooks", "make", "tools"}  # beside a collection at the repo's root
FIELD = r"^{key}:\s*[\"']?([^\"'\s#]+)[\"']?\s*(?:#.*)?$"
VERSION = re.compile(r"\d+\.\d+\.\d+")


class CollectionError(Exception):
    """The action can't be carried out; the message says why."""


def field(galaxy: str, key: str) -> str:
    found = re.search(FIELD.format(key=key), galaxy, re.MULTILINE)
    if not found:
        msg = f"galaxy.yml has no top-level `{key}:`"
        raise CollectionError(msg)
    return found.group(1)


def identity(root: Path, *, release: bool = False) -> tuple[str, str, str]:
    """galaxy.yml's namespace, name and version; a release needs a plain MAJOR.MINOR.PATCH."""
    try:
        galaxy = (root / "galaxy.yml").read_text()
    except FileNotFoundError:
        msg = f"{root} has no galaxy.yml: it is not a collection's directory"
        raise CollectionError(msg) from None
    namespace, name, version = (field(galaxy, key) for key in ("namespace", "name", "version"))
    if release and not VERSION.fullmatch(version):
        msg = f"galaxy.yml's version is {version!r}: a release needs MAJOR.MINOR.PATCH"
        raise CollectionError(msg)
    return namespace, name, version


def dependencies(root: Path) -> list[str]:
    """galaxy.yml's `dependencies:` as `namespace.name:range` (a block mapping or `{}`)."""
    wanted, inside = [], False
    for line in (root / "galaxy.yml").read_text().splitlines():
        if re.match(r"^dependencies:", line):
            inside = True
        elif inside and (entry := re.match(r"^\s+[\"']?([\w.]+)[\"']?:\s*[\"']?([^\"'#]+)", line)):
            wanted.append(f"{entry.group(1)}:{entry.group(2).strip()}")
        elif inside and line.strip() and not line.lstrip().startswith("#"):
            inside = False
    return wanted


def run(*argv: str, cwd: Path, env: dict[str, str] | None = None) -> None:
    print("+", *argv, flush=True)
    done = subprocess.run(argv, cwd=cwd, env=os.environ | (env or {}), check=False)  # noqa: S603
    if done.returncode:
        msg = f"`{argv[0]}` failed (exit {done.returncode})"
        raise CollectionError(msg)


def workspace(root: Path) -> tuple[Path, dict[str, str]]:
    """A fresh copy of the collection where ansible-test accepts it, and its dependencies."""
    namespace, name, _version = identity(root)
    copy = WORKSPACE / "ansible_collections" / namespace / name
    shutil.rmtree(copy, ignore_errors=True)
    listed = subprocess.run(  # noqa: S603
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    for file in filter(None, listed.split("\0")):
        source = root / file
        top = Path(file).parts[0]
        if top in (OWN_FILES if root == STACK else TEMPLATE_DIRECTORIES):
            continue
        # a deleted file is still listed until it is staged; a link is copied as a link
        if source.is_symlink() or source.is_file():
            target = copy / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
    env = {"ANSIBLE_COLLECTIONS_PATH": str(WORKSPACE)}
    if wanted := dependencies(root):
        run("ansible-galaxy", "collection", "install", "-p", str(WORKSPACE), *wanted, cwd=copy)
    return copy, env


def python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def lint(root: Path) -> None:
    copy, env = workspace(root)
    run("ansible-lint", cwd=copy, env=env)


def sanity(root: Path) -> None:
    copy, env = workspace(root)
    run("ansible-test", "sanity", "--venv", "--python", python(), "--color", cwd=copy, env=env)


def units(root: Path) -> None:
    if not (root / "tests" / "unit").is_dir():
        print("no tests/unit: nothing to run")
        return
    copy, env = workspace(root)
    run("ansible-test", "units", "--venv", "--python", python(), "--color", cwd=copy, env=env)


def build(root: Path) -> None:
    namespace, name, version = identity(root, release=True)
    copy, env = workspace(root)
    shutil.rmtree(DIST, ignore_errors=True)
    run("ansible-galaxy", "collection", "build", "--output-path", str(DIST), cwd=copy, env=env)
    tarball = DIST / f"{namespace}-{name}-{version}.tar.gz"
    digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
    (DIST / "sha256").write_text(f"{digest}  {tarball.name}\n")
    print(f"built {tarball} (sha256 {digest})")


def released(tag: str) -> bool:
    """Whether the GitHub release of ``tag`` exists.

    Raises:
        CollectionError: GitHub gave anything but a yes or a no.
    """
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN")
    if not repo or not token:
        msg = "status needs GITHUB_REPOSITORY and GH_TOKEN (it asks GitHub for the release)"
        raise CollectionError(msg)
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = urllib.request.Request(  # noqa: S310
        f"{api}/repos/{repo}/releases/tags/{tag}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
            json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code == 404:  # noqa: PLR2004
            return False
        msg = f"GitHub answered {error.code} for the release {tag}"
        raise CollectionError(msg) from None
    return True


def status(root: Path, prefix: str) -> None:
    namespace, name, version = identity(root, release=True)
    tag = f"{prefix}{version}"
    facts = {"namespace": namespace, "name": name, "version": version, "tag": tag}
    facts["released"] = "true" if released(tag) else "false"
    print("\n".join(f"{key}={value}" for key, value in facts.items()))


def notes(root: Path) -> None:
    version = identity(root)[2]
    changelog = root / "CHANGELOG.md"
    text = changelog.read_text() if changelog.is_file() else ""
    section = re.search(
        rf"^## \[?v?{re.escape(version)}(?![\d.])\]?[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    if not section or not section.group(1).strip():
        msg = f"CHANGELOG.md has no section for {version}: add `## [{version}]` with its notes"
        raise CollectionError(msg)
    print(section.group(1).strip())


ACTIONS = {"lint": lint, "sanity": sanity, "units": units, "build": build, "notes": notes}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path, help="the collection's directory (galaxy.yml's)")
    parser.add_argument("action", choices=[*ACTIONS, "status"])
    parser.add_argument("--tag-prefix", default="v", help="status: the release tag before the version")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        if args.action == "status":
            status(root, args.tag_prefix)
        else:
            ACTIONS[args.action](root)
    except CollectionError as error:
        print(f"collection.py {args.action}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
