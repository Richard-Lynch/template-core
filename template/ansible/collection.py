# managed by template-core
"""What the ansible stack's make targets run (ansible/stack.mk): `collection.py ROOT ACTION`.

ROOT is the collection's directory (the one with galaxy.yml). ansible-test only works inside
`ansible_collections/<namespace>/<name>/`, so `lint`, `sanity`, `units` and `build` run on a copy
of the files git knows (tracked, and new ones it does not ignore; `build` takes the tracked ones
only, so a local file never reaches Galaxy) at that path under WORKSPACE, with the collections
galaxy.yml depends on installed beside it from Galaxy. The template's own tooling is not the
collection's content and is left out of the copy: this stack's files, and beside a collection at
the repo's root everything else the template put there (TEMPLATE_PATHS). A helper of the collection's
own in the root's tools/ is in the copy when ANSIBLE_INCLUDE names it.

- `lint`: ansible-lint.
- `sanity`: `ansible-test sanity` on this interpreter, in ansible-test's own venv. A test that it
  skips because the test's program is not installed fails: ansible-test itself only warns.
  Then its compile and import tests on each of `--pythons`, the managed hosts': what a module
  must do there is parse and import.
- `units`: `ansible-test units` the same way, on this interpreter and on each of `--pythons`;
  nothing to do without tests/unit. On a Python that ansible-core's controller does not support,
  ansible-test runs the tests of modules and module_utils only.
- `gates`: ansible-devkit's static checks of Ansible content (GATES), each over the same copy.
  What they need to know about the collection is its `devkit.toml`; without one, DEVKIT_TOML.
  Every gate runs; one finding fails.
- `disclose`: ansible-devkit's disclosure gate over the commits this branch, or the one that ends
  at `--commit`, adds to the default branch (on that branch, its last commit; every commit when there
  is none to compare with):
  private addresses, device MACs, email addresses and secret references have no place in a
  published collection's repo. Exemptions are read from `.disclose-allow` as the default branch
  has it, so a branch cannot widen its own.
- `build`: the collection's tarball in ansible/dist/, with its sha256 beside it. The same files give
  the same bytes, whenever and wherever they are built, and what was built is installed from a
  directory outside the checkout. `--committed` (a release) refuses files that differ from HEAD.
- `status`: `namespace=`, `name=`, `version=`, `tag=`, `release=true|false` and `warning=`, one per
  line, for ansible-publish.yml: whether this commit is the one that releases galaxy.yml's version
  to the destinations in `--publish` (needs GH_TOKEN, GITHUB_REPOSITORY and GITHUB_SHA).
- `link`: the collection's code under its import name, `ansible_collections.<namespace>.<name>`, in the
  environment this runs in. Ansible makes that name up when it loads a collection, so without the link
  an editor, a type checker or plain Python finds nothing there. Links, not a copy: it is the code itself.
- `notes`: the CHANGELOG.md section of galaxy.yml's version, for the GitHub release.
"""

import argparse
import gzip
import hashlib
import http.client
import importlib.metadata
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

WORKSPACE = Path(os.environ.get("ANSIBLE_WORKSPACE", "/tmp/ansible-workspace"))  # noqa: S108
# The managed hosts' Pythons, installed by uv beside the image's own, which its user cannot change.
PYTHONS = Path(os.environ.get("ANSIBLE_PYTHONS_DIR", "/tmp/ansible-pythons"))  # noqa: S108
STACK = Path(__file__).resolve().parent
# What a branch is compared with (the workflows run on main too). The full name: a tag called
# `origin/main` would win over the short one, and could make a gate read nothing.
DEFAULT_BRANCH = "refs/remotes/origin/main"
DIST = STACK / "dist"
OWN_FILES = {
    ".python-version",
    "PURPOSE.md",
    "collection.py",
    "collection_source.py",
    "registry_fetch.py",
    "registry.url",
    "collections.lock.json",
    "pyproject.toml",
    "pyrefly.toml",
    "stack.mk",
    "uv.lock",
}
# What `link` puts under the import name: never the whole directory, which holds the environment itself.
LINKED = ("galaxy.yml", "meta", "playbooks", "plugins", "roles", "tests")
# Beside a collection at the repo's root: what the template put there (a test in template-core
# holds the list to a rendered repo). README.md, .gitignore and docs/ of your own are the collection's.
TEMPLATE_PATHS = (
    ".claude", ".copier-answers.yml", ".devcontainer", ".editorconfig", ".gitattributes", ".githooks",
    ".github", ".hadolint.yaml", ".mcp.json", ".pre-commit-config.yaml", ".vscode", "AGENTS.md", "CLAUDE.md",
    "Makefile", "REPO.md", "_typos.toml", "compose.yaml", "data", "docs/PURPOSE.md", "docs/template",
    "logs", "make", "project.mk", "renovate.json5", "tools", "typos.base.toml", "zizmor.yml", STACK.name,
)  # fmt: skip
# The template's own in tools/, where a collection at the repo's root may keep helpers that it ships.
TEMPLATE_TOOLS = ("tools/dev.py", "tools/editor.py", "tools/PURPOSE.md")
# ansible-devkit's checks of Ansible content. Its others are not run: the core's runner-guards.yml
# runs workflow-fork-guard and lab-triggers, and the rest check an estate repo's rulebook, Home
# Assistant plays and hard-coded facts, which a collection has none of.
GATES = (
    "inventory-strict", "silent-guards", "rootfs-seal", "vendored-secrets", "agent-tree-writes",
    "molecule-verify", "no-tracked-ignored", "defaults-resolved", "regex-anchors", "dependencies",
    "diff-leak",
)  # fmt: skip
ON_TARGET = ("modules", "module_utils")  # what of plugins/ runs on the managed host
FIELD = r"^{key}:\s*[\"']?([^\"'\s#]+)[\"']?\s*(?:#.*)?$"
VERSION = re.compile(r"\d+\.\d+\.\d+")
# ansible-test's warning when it skips a sanity test for want of its program (it then exits 0)
NOT_INSTALLED = re.compile(r'Required program "([^"]+)" not found')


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


def run_every_test(*argv: str, cwd: Path, env: dict[str, str]) -> None:
    """`run` for ansible-test's sanity tests: one that was skipped for want of its program fails."""
    print("+", *argv, flush=True)
    missing: set[str] = set()
    with subprocess.Popen(  # noqa: S603
        argv, cwd=cwd, env=os.environ | env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace",
    ) as process:  # fmt: skip
        for line in process.stdout or ():
            print(line, end="", flush=True)
            missing.update(NOT_INSTALLED.findall(line))
    if process.returncode:
        msg = f"`{argv[0]}` failed (exit {process.returncode})"
        raise CollectionError(msg)
    if missing:
        msg = f"{', '.join(sorted(missing))} not installed here, so ansible-test skipped a test of your files"
        raise CollectionError(msg)


# What the gates are told about a collection that has no devkit.toml of its own: where its Ansible
# and Python are, and that no directory on a target is an unprivileged agent's.
DEVKIT_TOML = """\
[paths]
ansible_roots = ["roles", "playbooks"]
vendored = ["tests/output/"]
[silent_guards]
own_collections = "<namespace>.<name>"
vendored_collections_dir = "collections.galaxy"
[regex_anchors]
paths = ["plugins", "tests"]
[agent_tree]
tree_roots = []
concat_roots = []
config_dir_aliases = {}
[molecule]
selector = "ci/affected-scenarios.sh"
"""


def included() -> list[str]:
    """The files in tools/ that project.mk says are the collection's (ANSIBLE_INCLUDE)."""
    return os.environ.get("ANSIBLE_INCLUDE", "").split()


def check_included(root: Path) -> None:
    """Refuse an ANSIBLE_INCLUDE that would ship something else than a named file of the collection's."""
    tracked = (git("ls-files", "-z", cwd=root) or "").split("\0") if included() else []
    for file in included():
        if root == STACK:
            why = "everything git tracks in ansible/ is built already: move the file there"
        elif not file.startswith("tools/") or file in TEMPLATE_TOOLS:
            why = "it takes files of your own in tools/, and the rest of the collection is built already"
        elif file not in tracked:
            why = "git tracks no file of that name (name each file: no directory, no pattern)"
        elif (root / file).is_symlink() or not (root / file).is_file():
            why = "it is a link, or it is gone"
        else:
            continue
        msg = f"ANSIBLE_INCLUDE names {file}: {why}"
        raise CollectionError(msg)


def template_owned(file: str, root: Path) -> bool:
    if root == STACK:
        return Path(file).parts[:1] in [(own,) for own in OWN_FILES]
    if file in included():
        return False
    return any(file == path or file.startswith(f"{path}/") for path in TEMPLATE_PATHS)


def own_ignores(copy: Path, root: Path) -> None:
    """Keep only the collection's own files in the copy's tests/sanity/ignore-*.txt.

    While ansible-devkit's own workflow still runs sanity over the whole repo, those lists name the
    template's files too. They are not in the copy, and ansible-test fails an ignore of a file
    that does not exist.
    """
    for ignores in sorted((copy / "tests" / "sanity").glob("ignore-*.txt")):
        lines = ignores.read_text().splitlines(keepends=True)
        own = [line for line in lines if not (line.split() and template_owned(line.split()[0], root))]
        if own != lines:
            ignores.write_text("".join(own))


def registry_active() -> bool:
    """Only a missing marker disables the reader. A prepared marker keeps the old installer."""
    marker = STACK / "registry.url"
    try:
        marker.lstat()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise CollectionError("cannot inspect ansible/registry.url") from error
    try:
        if marker.is_symlink() or not marker.is_file():
            raise CollectionError("unsafe ansible/registry.url")
        header, state, endpoint = marker.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError) as error:
        raise CollectionError("invalid ansible/registry.url") from error
    import registry_fetch

    group = registry_fetch.GROUP.fullmatch(endpoint)
    if (not header.startswith("#") or state not in {"prepare", "active"}
            or not group or (group[2] and not 1 <= int(group[2]) <= 65535)):
        raise CollectionError("invalid ansible/registry.url")
    return state == "active"


def download_galaxy(folder: Path, versions: dict[str, str], env: dict[str, str]) -> None:
    """Fetch just the locked versions into a new directory, without private credentials."""
    import collection_source

    command = [
        "ansible-galaxy", "collection", "download", "--no-deps", "--no-cache",
        "--download-path", str(folder), *(f"{name}:{version}" for name, version in versions.items()),
    ]
    public = env | {
        "ANSIBLE_GALAXY_SERVER_LIST": "selected",
        "ANSIBLE_GALAXY_SERVER_SELECTED_URL": collection_source.PUBLIC,
    }
    try:
        result = subprocess.run(
            command, cwd=folder.parent, env=public, timeout=180, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as error:
        raise CollectionError("locked Galaxy download timed out") from error
    if result.returncode:
        raise CollectionError("locked Galaxy download failed")
    # Galaxy writes an install plan alongside its tarballs. Only our lock may select files.
    plan = folder / "requirements.yml"
    if not folder.is_symlink() and not plan.is_symlink() and plan.is_file():
        plan.unlink()


def install_lock(directory: Path, wanted: list[str], folder: Path | None) -> None:
    """Bridge only verified original archives across the trust boundary."""
    import registry_fetch

    try:
        pins = registry_fetch.read_lock(STACK / "collections.lock.json")
        expected = {pin.name: pin.version for pin in pins}
        if not pins or not {item.partition(":")[0] for item in wanted} <= expected.keys():
            raise CollectionError("collections.lock.json must include each galaxy.yml dependency")
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            private = base / "originals"
            private.mkdir()
            cfg = base / "ansible.cfg"
            cfg.write_text("[defaults]\n")
            env = {name: os.environ[name] for name in ("PATH", "LANG", "LC_ALL") if name in os.environ}
            env.update(HOME=scratch, ANSIBLE_CONFIG=str(cfg), ANSIBLE_COLLECTIONS_PATH=str(directory),
                       ANSIBLE_COLLECTIONS_SCAN_SYS_PATH="false")
            if folder is None:
                download_galaxy(private, expected, env)
            else:
                registry_fetch.verify(folder, pins)
                for pin in pins:
                    shutil.copyfile(folder / pin.filename, private / pin.filename)
            registry_fetch.verify(private, pins)
            command = ["ansible-galaxy", "collection", "install", "--offline", "-p", str(directory)]
            for args in ([str(private / pin.filename) for pin in pins], wanted):
                result = subprocess.run([*command, *args], cwd=base, env=env, check=False)  # noqa: S603
                if result.returncode:
                    raise CollectionError("offline collection installation or dependency validation failed")
            for pin in pins:
                metadata = directory / "ansible_collections" / Path(*pin.name.split(".")) / "MANIFEST.json"
                info = json.loads(metadata.read_bytes())["collection_info"]
                if info["version"] != pin.version or f"{info['namespace']}.{info['name']}" != pin.name:
                    raise CollectionError("installed collection differs from the lock")
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise CollectionError("could not verify the locked collection originals") from error


def workspace(root: Path, *, install: bool = True, new_files: bool = True) -> tuple[Path, dict[str, str]]:
    """A fresh copy of the collection where ansible-test accepts it, and its dependencies."""
    import collection_source  # not used by the standalone release-status and disclosure scripts

    namespace, name, _version = identity(root)
    locked = install and registry_active()
    selection = os.environ.get("ANSIBLE_COLLECTION_SOURCE", "") or "openartifact"
    if locked and (selection not in ("openartifact", "github", "galaxy") or collection_source.AUTH):
        raise CollectionError("select only one supported collection source, without credentials")
    try:
        source = collection_source.selected() if install and not locked else None
    except collection_source.SourceError as error:
        raise CollectionError(str(error)) from error
    directory = WORKSPACE / source.key if source else WORKSPACE
    if locked:
        directory = WORKSPACE / "verified" / selection
        if directory.exists():
            shutil.rmtree(directory)
    copy = directory / "ansible_collections" / namespace / name
    shutil.rmtree(copy, ignore_errors=True)
    listed = subprocess.run(  # noqa: S603
        ["git", "ls-files", "-z", "--cached", *(["--others", "--exclude-standard"] if new_files else [])],  # noqa: S607
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    check_included(root)
    for file in filter(None, listed.split("\0")):
        original = root / file
        if template_owned(file, root):
            continue
        # a deleted file is still listed until it is staged; a link is copied as a link
        if original.is_symlink() or original.is_file():
            target = copy / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target, follow_symlinks=False)
    if not (copy / "galaxy.yml").is_file():
        msg = "git does not track galaxy.yml: `git add` the collection first (only tracked files are built)"
        raise CollectionError(msg)
    own_ignores(copy, root)
    env = {"ANSIBLE_COLLECTIONS_PATH": str(directory)}
    if install and (wanted := dependencies(root)):
        if locked:
            folder = "registry-ci" if os.environ.get("CI") == "true" else f"registry-{selection}"
            install_lock(directory, wanted, None if selection == "galaxy" else STACK.parent / "logs" / folder)
        elif source:
            try:
                source.install(copy, directory, wanted)
            except collection_source.SourceError as error:
                raise CollectionError(str(error)) from error
        else:
            run("ansible-galaxy", "collection", "install", "-p", str(directory), *wanted, cwd=copy)
    return copy, env


def python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def installed(pythons: list[str]) -> dict[str, str]:
    """The environment in which ansible-test finds ``pythons``, each installed by uv if it isn't."""
    if not pythons:
        return {}
    uv = {"UV_PYTHON_INSTALL_DIR": str(PYTHONS), "UV_PYTHON_PREFERENCE": "only-managed"}
    run("uv", "python", "install", "--no-bin", *pythons, cwd=STACK, env=uv)
    found = [os.environ["PATH"]]  # first: `python` stays this venv's
    for version in pythons:
        done = subprocess.run(  # noqa: S603
            ["uv", "python", "find", "--no-project", version],  # noqa: S607
            cwd=STACK, env=os.environ | uv, capture_output=True, text=True, check=False,
        )  # fmt: skip
        if done.returncode:
            msg = f"uv installed no Python {version}: {done.stderr.strip()}"
            raise CollectionError(msg)
        found.append(str(Path(done.stdout.strip()).parent))
    return {"PATH": os.pathsep.join(found)}


def on_ansible_core() -> None:
    """Say which ansible-core this run is on: `make ansible-sanity` runs once for each it tests."""
    print(f"ansible-core {importlib.metadata.version('ansible-core')}", flush=True)


def others(pythons: list[str]) -> list[str]:
    """``pythons`` without this interpreter's version, which is always tested."""
    return [version for version in pythons if version != python()]


def lint(root: Path) -> None:
    copy, env = workspace(root)
    run("ansible-lint", cwd=copy, env=env)


def sanity(root: Path, pythons: list[str]) -> None:
    on_ansible_core()
    copy, env = workspace(root)
    env |= installed(others(pythons))
    run_every_test("ansible-test", "sanity", "--venv", "--python", python(), "--color", cwd=copy, env=env)
    for version in others(pythons):
        run_every_test(
            "ansible-test", "sanity", "--venv", "--python", version, "--test", "compile", "--test", "import",
            "--color", cwd=copy, env=env,
        )  # fmt: skip


def refuse_unrun_tests(root: Path) -> None:
    """Fail when no unit test of the modules is where ansible-test looks for one.

    On a Python that only a managed host has, it runs the tests in ON_TARGET alone, by their path, and
    skips all others with a warning.
    """
    code = [f for name in ON_TARGET for f in (root / "plugins" / name).rglob("*.py")]
    tests = {f.relative_to(root / "tests" / "unit") for f in (root / "tests" / "unit").rglob("test_*.py")}
    placed = [test for test in tests if test.parts[0] == "plugins" and test.parts[1] in ON_TARGET]
    elsewhere = sorted(str(test) for test in tests if test.parts[0] != "plugins")
    if any(f.name != "__init__.py" for f in code) and elsewhere and not placed:
        msg = (
            "the collection has modules, and ansible-test would run none of its unit tests on a managed"
            " host's Python: it runs those in tests/unit/plugins/modules/ and"
            f" tests/unit/plugins/module_utils/ there. Move the modules' own: {', '.join(elsewhere)}"
        )
        raise CollectionError(msg)


def units(root: Path, pythons: list[str]) -> None:
    if not (root / "tests" / "unit").is_dir():
        print("no tests/unit: nothing to run")
        return
    refuse_unrun_tests(root)
    on_ansible_core()
    copy, env = workspace(root)
    env |= installed(others(pythons))
    for version in [python(), *others(pythons)]:
        run("ansible-test", "units", "--venv", "--python", version, "--color", cwd=copy, env=env)


def as_json(value: object) -> bytes:
    """As ansible-galaxy writes a collection's MANIFEST.json and FILES.json."""
    return json.dumps(value, indent=True, sort_keys=True).encode()


def normalise(tarball: Path) -> None:
    """Rewrite ``tarball`` so that the same files always give the same bytes.

    ansible-galaxy lists files in the directory's order and stamps the archive with the clock. A
    release that is run again has to build what the first run published, or it could not finish it.
    """
    with tarfile.open(tarball, "r:gz") as built:
        members = {member.name: member for member in built.getmembers()}
        # a symlink stays one: it may point at a directory, or at the collection itself
        files_in = [member for member in members.values() if member.isfile() or member.islnk()]
        content = {member.name: file.read() for member in files_in if (file := built.extractfile(member))}
    files = json.loads(content["FILES.json"])
    files["files"].sort(key=lambda entry: entry["name"])
    content["FILES.json"] = as_json(files)
    manifest = json.loads(content["MANIFEST.json"])
    manifest["file_manifest_file"]["chksum_sha256"] = hashlib.sha256(content["FILES.json"]).hexdigest()
    content["MANIFEST.json"] = as_json(manifest)
    first = ["MANIFEST.json", "FILES.json"]  # where ansible-galaxy looks for them
    with (
        tarball.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as packed,
        tarfile.open(fileobj=packed, mode="w") as archive,
    ):
        for name in [*first, *sorted(members.keys() - first)]:
            member = tarfile.TarInfo(name)
            old = members[name]
            if name not in content:
                member.type, member.linkname = old.type, old.linkname
            member.mode = 0o755 if old.isdir() or old.mode & 0o100 else 0o644
            data = content.get(name, b"")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


def try_install(tarball: Path, namespace: str, name: str, version: str) -> None:
    """Install ``tarball`` where neither the checkout nor Galaxy can help it, and check every file."""
    with tempfile.TemporaryDirectory() as scratch:
        there = Path(scratch)
        env = {"ANSIBLE_COLLECTIONS_PATH": scratch}
        # --force: site-packages has this collection already (`link`), and would count as the install
        run(
            "ansible-galaxy", "collection", "install", str(tarball), "-p", scratch, "--offline", "--no-deps",
            "--force", cwd=there, env=env,
        )  # fmt: skip
        manifest = there / "ansible_collections" / namespace / name / "MANIFEST.json"
        found = json.loads(manifest.read_text())["collection_info"] if manifest.is_file() else {}
        if (found.get("namespace"), found.get("name"), found.get("version")) != (namespace, name, version):
            msg = f"{tarball.name} does not install as {namespace}.{name} {version}"
            raise CollectionError(msg)
        run(
            "ansible-galaxy", "collection", "verify", f"{namespace}.{name}", "-p", scratch, "--offline",
            cwd=there, env=env,
        )  # fmt: skip


def build(root: Path, *, committed: bool = False) -> None:
    namespace, name, version = identity(root, release=True)
    if committed:
        changed = git("diff", "--name-only", "HEAD", "--", ".", cwd=root)
        if changed is None or changed:
            msg = f"a release is built from a commit, and these differ from it: {changed or 'no commit here'}"
            raise CollectionError(" ".join(msg.split()))
    copy, env = workspace(root, install=False, new_files=False)
    shutil.rmtree(DIST, ignore_errors=True)
    run("ansible-galaxy", "collection", "build", "--output-path", str(DIST), cwd=copy, env=env)
    tarball = DIST / f"{namespace}-{name}-{version}.tar.gz"
    normalise(tarball)
    try_install(tarball, namespace, name, version)
    digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
    # `sha256` is the name releases had before SHA256SUMS: the same line, for who reads the old one
    for sums in ("SHA256SUMS", "sha256"):
        (DIST / sums).write_text(f"{digest}  {tarball.name}\n")
    print(f"built {tarball} (sha256 {digest})")


def git(*argv: str, cwd: Path) -> str | None:
    """What git printed, or None when it said no."""
    done = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    return None if done.returncode else done.stdout.strip()


def own_baseline(copy: Path, root: Path) -> None:
    """Keep only the collection's own files in the copy's baseline of dependency findings.

    While ansible-devkit's own workflow still checks the whole repo, the baseline holds the
    template's files too. They are not in the copy, so here those entries would be stale.
    """
    try:
        settings = tomllib.loads((copy / "devkit.toml").read_text()).get("dependencies", {})
    except tomllib.TOMLDecodeError as error:
        msg = f"devkit.toml is not valid TOML: {error}"
        raise CollectionError(msg) from None
    baseline = copy / settings.get("baseline", "deps-baseline.json")
    if not baseline.is_file():
        return
    try:
        recorded = json.loads(baseline.read_text())
    except ValueError as error:
        msg = f"{baseline.name} is not valid JSON: {error}"
        raise CollectionError(msg) from None
    for section in ("entries", "reasons"):
        recorded[section] = {
            key: value
            for key, value in (recorded.get(section) or {}).items()
            if not template_owned(key.partition("|")[2].partition("|")[0], root)
        }
    baseline.write_text(json.dumps(recorded, indent=2) + "\n")


def gates(root: Path) -> None:
    copy, _env = workspace(root, install=False)
    if not (copy / "devkit.toml").is_file():
        namespace, name, _version = identity(root)
        (copy / "devkit.toml").write_text(DEVKIT_TOML.replace("<namespace>.<name>", f"{namespace}.{name}"))
    own_baseline(copy, root)
    # the checks ask git what is tracked: the copy is a repository of exactly the collection's files
    run("git", "init", "--quiet", cwd=copy)
    run("git", "add", "--all", "--force", cwd=copy)
    failed = []
    for gate in GATES:
        print("+ devkit check", gate, flush=True)
        done = subprocess.run(  # noqa: S603
            ["devkit", "check", gate], cwd=copy, env=os.environ | {"DEVKIT_ROOT": str(copy)}, check=False  # noqa: S607
        )
        if done.returncode:
            failed.append(gate)
    if failed:
        msg = f"{', '.join(failed)} failed (paths are from the collection's directory)"
        raise CollectionError(msg)


def disclose(_root: Path, commit: str = "HEAD") -> None:
    top = git("rev-parse", "--show-toplevel", cwd=STACK)
    head = git("rev-parse", "--verify", "--quiet", commit + "^{commit}", cwd=STACK)
    if not top or not head:
        msg = "git has no commit to read here (the disclosure gate reads commits, in a git repository)"
        raise CollectionError(msg)
    repo = Path(top)
    scope = ["--allow-missing", "secrets-cache", "--allow-missing", "trufflehog"]
    since = git("merge-base", head, DEFAULT_BRANCH, cwd=repo)
    allowed_at = DEFAULT_BRANCH  # as it is now, not where this branch left it
    if since == head:  # this is main itself: read the commit that was just merged
        since = allowed_at = git("rev-parse", "--verify", "--quiet", f"{head}^", cwd=repo)
    with tempfile.TemporaryDirectory() as scratch:
        if since:
            scope += ["--since", since]
            allow = git("show", f"{allowed_at}:.disclose-allow", cwd=repo)
            if allow is not None:
                (Path(scratch) / "allow").write_text(allow + "\n")
                scope += ["--allow", f"{scratch}/allow"]
        else:
            print(f"no {DEFAULT_BRANCH} to compare with: every commit is read, with no exemptions")
        run("devkit", "disclose", "--repo", str(repo), "--sha", head, *scope, cwd=repo)


def ask(url: str, token: str = "", *, timeout: int = 30, status_only: bool = False) -> tuple[int, object]:
    """The status and optionally JSON that ``url`` answers, or status 0 without an answer."""
    headers = {"Accept": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    try:
        # S310: the address is GitHub's API or the repo's GALAXY_SERVER, never a user's
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as answer:  # noqa: S310
            return answer.status, None if status_only else json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, None
    except (OSError, ValueError, http.client.HTTPException) as error:
        print(f"no answer from {url}: {type(error).__name__}", file=sys.stderr)
        return 0, None


def github(path: str, *, absent: bool = False) -> object:
    """What GitHub's API says of this repo's ``path``; None for a 404 where ``absent`` is an answer.

    Raises:
        CollectionError: GitHub gave no answer to go by.
    """
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    code, answer = ask(f"{api}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}", os.environ["GH_TOKEN"])
    if code == 404 and absent:  # noqa: PLR2004 an HTTP status
        return None
    if code != 200:  # noqa: PLR2004 an HTTP status
        msg = f"GitHub answered {code or 'nothing'} for {path}"
        raise CollectionError(msg)
    return answer


def tagged(tag: str) -> str | None:
    """The commit ``tag`` is at, or None without such a tag."""
    refs = github(f"git/matching-refs/tags/{tag}")  # also finds v1.2.30 for v1.2.3
    if not isinstance(refs, list) or f"refs/tags/{tag}" not in [ref["ref"] for ref in refs]:
        return None
    commit = github(f"commits/tags/{tag}")
    return str(commit["sha"]) if isinstance(commit, dict) else None


def on_galaxy(namespace: str, name: str, version: str) -> bool | None:
    """Whether Galaxy has the version; None when it does not say, which must not stop the others."""
    server = os.environ.get("GALAXY_SERVER") or "https://galaxy.ansible.com"
    index = f"{server}/api/v3/plugin/ansible/content/published/collections/index"
    code, _ = ask(f"{index}/{namespace}/{name}/versions/{version}/", timeout=5, status_only=True)
    return {200: True, 404: False}.get(code)


def status(root: Path, prefix: str, publish: list[str]) -> None:
    """Whether this commit releases galaxy.yml's version.

    A version belongs to the commit its tag is at: that commit releases it, however often it is
    run, and no other does. So an ordinary merge releases nothing, and neither does a merge after a
    release that failed half way: the warning says what is missing.
    """
    if missing := [key for key in ("GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_SHA") if not os.environ.get(key)]:
        msg = f"status needs {', '.join(missing)} (it asks GitHub which commit the version's tag is at)"
        raise CollectionError(msg)
    namespace, name, version = identity(root, release=True)
    tag = f"{prefix}{version}"
    at, warning = tagged(tag), ""
    release = at in (None, os.environ["GITHUB_SHA"])
    if at is None and "galaxy" in publish and on_galaxy(namespace, name, version):
        release = False
        warning = (
            f"Galaxy has {namespace}.{name} {version}, and no tag {tag} says which commit that is:"
            " nothing is released. Release the next version"
        )
    elif not release:
        lacking = []
        if "github" in publish and github(f"releases/tags/{tag}", absent=True) is None:
            lacking.append("GitHub")
        if "galaxy" in publish and on_galaxy(namespace, name, version) is False:
            lacking.append("Galaxy")
        if lacking:
            warning = (
                f"{' and '.join(lacking)} has no release of {version}, whose tag {tag} is at {at}: this push"
                " releases nothing. Re-run that commit's release, or release the next version"
            )
    facts = {"namespace": namespace, "name": name, "version": version, "tag": tag}
    facts |= {"release": "true" if release else "false", "warning": warning}
    print("\n".join(f"{key}={value}" for key, value in facts.items()))


def link(root: Path) -> None:
    """Put the collection's directories where ``ansible_collections.<namespace>.<name>`` is imported from."""
    namespace, name, _version = identity(root)
    if sys.prefix == sys.base_prefix:
        msg = "this Python is no virtual environment: `make setup`, or `make editor` on the host, runs it in one"
        raise CollectionError(msg)
    home = Path(sysconfig.get_path("purelib")) / "ansible_collections"
    for old in home.glob("*/*/*"):  # of an earlier identity too, or that name would still import
        if old.is_symlink() and old.readlink().parent == root:
            old.unlink()
    there = home / namespace / name
    there.mkdir(parents=True, exist_ok=True)
    for entry in LINKED:
        if not (root / entry).exists():
            continue
        if (there / entry).exists() or (there / entry).is_symlink():
            msg = f"{there} holds an installed {namespace}.{name}, which would hide the code here: remove it"
            raise CollectionError(msg)
        (there / entry).symlink_to(root / entry)
    print(f"{namespace}.{name} imports from {root}")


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


ACTIONS = {
    "lint": lint, "gates": gates, "disclose": disclose, "link": link, "notes": notes,
}  # fmt: skip
ON_PYTHONS = {"sanity": sanity, "units": units}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path, help="the collection's directory (galaxy.yml's)")
    parser.add_argument("action", choices=[*ACTIONS, *ON_PYTHONS, "build", "status"])
    parser.add_argument("--pythons", nargs="*", default=[], help="sanity, units: the managed hosts' Pythons")
    parser.add_argument("--tag-prefix", default="v", help="status: the release tag before the version")
    parser.add_argument(
        "--publish", nargs="*", default=[], choices=["github", "galaxy", "openartifact"], help="status: where releases go"
    )
    parser.add_argument("--committed", action="store_true", help="build: refuse files that differ from HEAD")
    parser.add_argument("--commit", default="HEAD", help="disclose: the last commit to read")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        if args.action == "status":
            status(root, args.tag_prefix, args.publish)
        elif args.action == "build":
            build(root, committed=args.committed)
        elif args.action == "disclose":
            disclose(root, args.commit)
        elif args.action in ON_PYTHONS:
            ON_PYTHONS[args.action](root, args.pythons)
        else:
            ACTIONS[args.action](root)
    except CollectionError as error:
        print(f"collection.py {args.action}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
