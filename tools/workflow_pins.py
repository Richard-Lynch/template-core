"""The commit of each release the template calls, written beside its tag and proven at its origin.

A tag can be moved, and GitHub serves a fork's commits under the upstream's name, so neither a tag
nor a commit alone says what code runs. Each release constant in the copier question files is
therefore a pair, `<name>_ref` (the tag, with its Renovate comment) and `<name>_sha` (the full
commit, with the tag as its comment), and a pair counts only once the trusted repo itself has said
that the tag is at that commit, and handed over that commit: an id alone
may be a tree's or a tag's.

- `update` (`make workflow-pins`) asks each repo for its tag's commit and writes them all, or none:
  when a file can't be written, the others are put back.
- `check` (`make workflow-pins-check`, in `make check`) refuses a pair that is missing, malformed or
  from another repo, and asks GitHub about each one that origin/main doesn't have already.
- `check-all` (`make workflow-pins-check-all`, in a full run) asks GitHub about every pair.

No answer is never a yes: without one, nothing is written and the check fails. A message names the
constant, not the value found there.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from tools import kept_workflows
from tools.fleet import without_url_credentials

ROOT = Path(__file__).resolve().parents[1]
GITHUB = "https://github.com"
MAIN = "origin/main"
TIMEOUT = 30  # seconds, each git command
GIT_CA = {"GIT_SSL_CAINFO", "GIT_SSL_CAPATH"}  # all that git keeps of this environment's GIT_*
# The one repo each release may come from, by the constants' name without `_ref` or `_sha`.
TRUSTED = {
    "workflows": "Richard-Lynch/workflows-python",
    "org_workflows": "code-is-magic/workflows-python",
    "workflows_web": "Richard-Lynch/workflows-web",
    "org_workflows_web": "code-is-magic/workflows-web",
    "ansible_devkit": "code-is-magic/devkit-core",
}
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
SHA = re.compile(r"[0-9a-f]{40}")
MARK = "renovate:"
# The commit's value and comment may be wrong or absent here: `Pin.of` refuses them, `update` writes
# them. `[#]`, as Renovate takes a plain one in a Python file for a pin.
PAIR = re.compile(
    r"^(?P<name>\w+)_ref:(?: #[^\n]*)?\n"
    r"  type: str\n"
    r"  default: (?P<tag>\S+) [#] renovate: datasource=github-tags depName=(?P<repo>\S+)\n"
    r"  when: false\n"
    r"(?P=name)_sha:(?: #[^\n]*)?\n"
    r"  type: str\n"
    r"  default:(?P<commit>(?: (?P<sha>[^\s#]+))?(?: # ?(?P<release>[^\n]*))?)\n"
    r"  when: false$",
    re.MULTILINE,
)
# What a workflow takes from another repo, with the comment beside it: `uses:`, or a tool from git.
FROM = r"^[^#\n]*?(?:\buses: *|\bgit\+https://github\.com/)"
USES = re.compile(FROM + r"(\S[^\n]*)", re.MULTILINE)
OURS = re.compile(FROM + r"([^#\n]*\{\{[^\n]+)", re.MULTILINE)  # by a constant


class PinError(Exception):
    """A pin that is not proven, and why."""


@dataclass(frozen=True)
class Constant:
    """A pair as a question file has it: nothing about it is checked yet."""

    file: str
    name: str
    repo: str
    tag: str
    sha: str | None
    release: str | None  # the comment beside the commit
    lines: range
    commit: slice  # where the commit and its comment are in the file


@dataclass(frozen=True)
class Pin:
    """A release of a trusted repo and its full commit; `prove` says if they belong together."""

    name: str
    repo: str
    tag: str
    sha: str

    @classmethod
    def of(cls, constant: Constant) -> Pin:
        """The pin a trusted constant holds.

        Raises:
            PinError: its commit is not a full one, or the comment beside it is not its release.
        """
        where = f"{constant.file}: {constant.name}_sha"
        if constant.sha is None or SHA.fullmatch(constant.sha) is None:
            msg = f"{where} is not a full commit id: run `make workflow-pins`"
            raise PinError(msg)
        if constant.release != constant.tag:
            msg = (
                f"{where}'s comment is not the release in {constant.name}_ref:"
                " run `make workflow-pins`"
            )
            raise PinError(msg)
        return cls(constant.name, constant.repo, constant.tag, constant.sha)

    def __str__(self) -> str:
        """As a workflow names it, the release in the comment."""
        return f"{self.repo}@{self.sha} # {self.tag}"


def documents(file: str, text: str) -> list[yaml.Node]:
    """The file's YAML documents, without building anything from their tags.

    Raises:
        PinError: it is not YAML. The parser's own message quotes the file: only the line is given.
    """
    try:
        return list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        msg = f"{file}: not YAML{f', line {mark.line + 1}' if mark else ''}"
        raise PinError(msg) from None


def question_files() -> dict[str, str]:
    """copier.yml and every file it includes: path from the root -> text."""
    main = (ROOT / "copier.yml").read_text()
    included = [
        path
        for node in documents("copier.yml", main)
        if isinstance(node, yaml.ScalarNode) and node.tag == "!include"
        for path in sorted(ROOT.glob(node.value))
    ]
    return {"copier.yml": main} | {
        path.relative_to(ROOT).as_posix(): path.read_text() for path in included
    }


def constants(files: dict[str, str]) -> list[Constant]:
    """Every pair in ``files``, as written."""
    found = []
    for file, text in files.items():
        for match in PAIR.finditer(text):
            first = text.count("\n", 0, match.start()) + 1
            found.append(
                Constant(
                    file=file,
                    name=match["name"],
                    repo=match["repo"],
                    tag=match["tag"],
                    sha=match["sha"],
                    release=match["release"],
                    lines=range(first, first + match[0].count("\n") + 1),
                    commit=slice(*match.span("commit")),
                )
            )
    return found


def questions(files: dict[str, str]) -> dict[str, list[yaml.Node]]:
    """What YAML makes of each top-level key, however it is spelt: a key given twice has two."""
    found: dict[str, list[yaml.Node]] = {}
    for file, text in files.items():
        for document in documents(file, text):
            if isinstance(document, yaml.MappingNode):
                for key, value in document.value:
                    found.setdefault(str(key.value), []).append(value)
    return found


def says(nodes: list[yaml.Node], default: str | None) -> bool:
    """Whether copier reads one fleet constant here, with ``default`` (None: any)."""
    if len(nodes) != 1 or not isinstance(nodes[0], yaml.MappingNode):
        return False
    fields = [(key.value, value) for key, value in nodes[0].value]
    if [key for key, _ in fields] != ["type", "default", "when"]:
        return False
    kind, value, when = (node for _, node in fields)
    return (
        (kind.value, when.value) == ("str", "false")
        and (default is None or value.value == default)
        and (default is None or value.tag == "tag:yaml.org,2002:str")
    )


def trusted(files: dict[str, str]) -> list[Constant]:
    """Every release constant, each once and naming an exact release of its own trusted repo.

    Raises:
        PinError: one is missing, has no commit constant, is given twice, or names another repo.
    """
    found = constants(files)
    for file, text in files.items():
        paired = {line for c in found if c.file == file for line in c.lines}
        for number, line in enumerate(text.splitlines(), start=1):
            if MARK in line and "default:" in line and number not in paired:
                msg = (
                    f"{file}:{number}: a release with no commit: right below its `<name>_ref`"
                    " goes a `<name>_sha` of the same shape (type, default, when), which"
                    " `make workflow-pins` fills in"
                )
                raise PinError(msg)
    names = Counter(c.name for c in found)
    if missing := sorted(TRUSTED.keys() - names):
        msg = f"no release constant and commit for: {', '.join(missing)}"
        raise PinError(msg)
    read = questions(files)
    for c in found:
        if TRUSTED.get(c.name) != c.repo:
            msg = (
                f"{c.file}: {c.name}_ref names a repo that is not its trusted origin"
                " (TRUSTED in tools/workflow_pins.py)"
            )
            raise PinError(msg)
        if VERSION.fullmatch(c.tag) is None:
            msg = f"{c.file}: {c.name}_ref is not an exact release, vX.Y.Z"
            raise PinError(msg)
        ref, sha = read.get(f"{c.name}_ref", []), read.get(f"{c.name}_sha", [])
        full = c.sha if c.sha and SHA.fullmatch(c.sha) else None  # `Pin.of` refuses another
        if names[c.name] != 1 or not says(ref, c.tag) or not says(sha, full):
            msg = (
                f"{c.file}: copier reads another {c.name}_ref or {c.name}_sha than the pair"
                " written there: is one given twice?"
            )
            raise PinError(msg)
    return found


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)


def on_main(files: Iterable[str]) -> dict[tuple[str, str], str]:
    """The commit main has for each (repo, tag). Whatever can't be read there is not proven yet."""
    if git("rev-parse", "--verify", "--quiet", f"{MAIN}^{{commit}}").returncode != 0:
        print(f"workflow-pins: no {MAIN} to compare with, so every pin is checked", file=sys.stderr)
        return {}
    shown = {file: git("show", f"{MAIN}:{file}") for file in files}
    texts = {file: result.stdout for file, result in shown.items() if result.returncode == 0}
    return {(c.repo, c.tag): c.sha for c in constants(texts) if c.sha}


def isolated(store: str, *args: str) -> str:
    """The output of a git command run in ``store``, with no git config but the store's own.

    Raises:
        PinError: it failed, or took too long.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in GIT_CA}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    with subprocess.Popen(
        ["git", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        cwd=store,  # not in the checkout, which has a config too
        env=env,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)  # git's http helper would outlive git
            msg = f"no answer in {TIMEOUT}s"
            raise PinError(msg) from None
    if process.returncode != 0:
        why = without_url_credentials(" ".join(stderr.split()))
        msg = f"git {args[0]} exited {process.returncode}: {why}"
        raise PinError(msg)
    return stdout


def lookup(repo: str, tag: str) -> str:
    """The commit ``tag`` is at in ``repo`` itself, as the repo answers now.

    The tag is fetched into an empty store, so git has the objects and not only their ids: a list of
    the repo's refs doesn't say whether an id is a commit's. Only the repo's own ref is asked for,
    which a fork can't add to. No git config is read: it could send the URL elsewhere.

    Raises:
        PinError: the repo has no such tag, the tag is at no commit, or there was no full answer.
    """
    ref = f"refs/tags/{tag}"
    # A git that was just killed may still be writing there: what is left is only a temporary file.
    with tempfile.TemporaryDirectory(prefix="workflow-pins-", ignore_cleanup_errors=True) as store:
        try:
            isolated(store, "init", "--quiet", "--bare", "--template=", "--object-format=sha1")
            url = f"{GITHUB}/{repo}"
            options = ("--quiet", "--depth=1", "--no-tags", "--no-auto-gc")
            isolated(store, "fetch", *options, url, f"{ref}:{ref}")
            return isolated(store, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
        except PinError as error:
            msg = f"cannot verify {repo} {tag}: {error}"
            raise PinError(msg) from None


def unmoved(pin: Pin, main: dict[tuple[str, str], str]) -> None:
    """A release keeps the commit main has for it.

    Raises:
        PinError: it doesn't: the tag was moved, or the commit was edited.
    """
    if main.get((pin.repo, pin.tag), pin.sha) != pin.sha:
        msg = (
            f"{pin.name}: {MAIN} has {pin.repo} {pin.tag} at another commit, and a release never"
            " moves: take a new release instead"
        )
        raise PinError(msg)


def prove(pin: Pin) -> None:
    """Ask the pin's own repo.

    Raises:
        PinError: the release is at another commit there, or the repo doesn't confirm it.
    """
    if (commit := lookup(pin.repo, pin.tag)) != pin.sha:
        msg = f"{pin.name}_sha is not the commit of {pin.repo} {pin.tag}, which is {commit}"
        raise PinError(msg)


def uncovered(pins: list[Pin]) -> list[str]:
    """What the template's workflows take from our own repos, but not at a pinned release.

    That is its commit, with its tag as the comment.

    Ours: by the owner's name, or because the call is made of the template's constants, whatever
    owner those name.
    """
    # The tool's Git fragment selects a package within the same release. Keep it in the
    # comparison so neither the root project nor a different subdirectory is accepted.
    pinned = {
        (
            pin.repo,
            pin.sha + ("#subdirectory=ansible-tools" if pin.name == "ansible_devkit" else ""),
            pin.tag,
        )
        for pin in pins
    }
    owners = {repo.split("/")[0].lower() for repo in TRUSTED.values()}
    ours, found = kept_workflows.calls(OURS), set()
    for call in kept_workflows.calls(USES):
        name, _, release = call.partition(" #")
        path, _, ref = name.strip().strip("\"'").partition("@")
        owner, *rest = path.split("/")
        own = call in ours or owner.lower() in owners
        if own and ("/".join([owner, *rest[:1]]), ref, release.strip()) not in pinned:
            found.add(path)
    return sorted(found)


def check(*, every: bool) -> None:
    """Fail unless every release the template calls has its proven commit.

    Raises:
        PinError: the first that hasn't.
    """
    files = question_files()
    pins = [Pin.of(constant) for constant in trusted(files)]
    if calls := uncovered(pins):
        msg = (
            f"called at something else than a pinned release: {', '.join(calls)}"
            " (write `@{{ <name>_sha }} # {{ <name>_ref }}`)"
        )
        raise PinError(msg)
    main = on_main(files)
    for pin in pins:
        unmoved(pin, main)
    asked = [pin for pin in pins if every or (pin.repo, pin.tag) not in main]
    for pin in asked:
        prove(pin)
        print(f"workflow-pins: {pin}")
    print(f"workflow-pins: ok, {len(asked)} checked on GitHub, {len(pins) - len(asked)} as on main")


def write(new: dict[str, str], old: dict[str, str]) -> None:
    """Write the files that differ from ``old``, or leave each as it was.

    Raises:
        PinError: one can't be written; the message names any that couldn't be put back either.
    """
    changed = [file for file, text in new.items() if text != old[file]]
    for file in changed:
        try:
            (ROOT / file).write_text(new[file])
        except OSError as error:
            msg = f"cannot write {file}: {error.strerror}"
            if lost := [f for f in changed if not put_back(f, old[f])]:
                msg = f"{msg}; restore from git: {', '.join(lost)}"
            else:
                msg = f"{msg}; no pin changed"
            raise PinError(msg) from error


def put_back(file: str, text: str) -> bool:
    """Whether ``file`` has this text again. If it still has it, nothing is written."""
    path = ROOT / file
    try:
        if path.read_text() != text:
            path.write_text(text)
    except OSError as error:
        print(f"workflow-pins: cannot put {file} back: {error.strerror}", file=sys.stderr)
        return False
    return True


def update() -> None:
    """Write each release's commit, once every one of them is known and the result is valid."""
    files = question_files()
    found, main = trusted(files), on_main(files)
    pins = {c: Pin(c.name, c.repo, c.tag, lookup(c.repo, c.tag)) for c in found}
    new = dict(files)
    for constant in reversed(found):  # from the end, so that the places before it stay right
        pin, text = pins[constant], new[constant.file]
        unmoved(pin, main)
        before, after = text[: constant.commit.start], text[constant.commit.stop :]
        new[constant.file] = f"{before} {pin.sha} # {pin.tag}{after}"
    if [Pin.of(constant) for constant in trusted(new)] != list(pins.values()):
        msg = "the files would not hold the commits found: nothing was written"
        raise PinError(msg)
    write(new, files)
    for pin in pins.values():
        print(f"workflow-pins: {pin}")


COMMANDS = {
    "update": update,
    "check": lambda: check(every=False),
    "check-all": lambda: check(every=True),
}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in COMMANDS:
        print(f"usage: python -m tools.workflow_pins {'|'.join(COMMANDS)}", file=sys.stderr)
        return 2
    try:
        COMMANDS[argv[0]]()
    except PinError as error:
        print(f"workflow-pins: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
