# managed by template-core
"""Run one play against real hosts, logged: `make play PLAYBOOK=deploy/playbooks/<play>.yml`.

cd.py runs every play of a deploy through `run` here, so a play by hand, a deploy by hand and the
deploy of a merge are the same command with the same configuration:

- ansible.cfg is the only configuration: inherited ANSIBLE_* variables are dropped;
- the SSH key (ANSIBLE_PRIVATE_KEY_FILE) and the 1Password token (OP_SERVICE_ACCOUNT_TOKEN) come
  from ~/.config/<project>/deploy.env; in GitHub Actions from the environment. A missing one is an
  error: there is no fallback to a desktop login;
- neither they nor the programs that get them are in the checkout, which the devcontainer writes
  to: stack.mk keeps the venv and the collections under ~/.cache/<project>/ (DEPLOY_STATE);
- host keys are checked against deploy/known_hosts;
- requirements.yml's collections are installed before the first play;
- DEPLOY_TMP is a directory of the run's own, for what a play must not leave behind, and
  OP_CREDENTIALS_CACHE_FILE a file in it, for richard_lynch.common's onepassword_cached;
- in GitHub Actions there is no diff, and what `op` answered is printed as ***;
- logs/ansible-runs/ gets the run's log, and runs.jsonl a line saying what ran, from which commit.

A run counts as good only if ansible-playbook says so and its recap names a host where something
ran: no host matched, and none reached, are failures. Stdlib only; ansible comes from uv.lock.
"""

import contextlib
import csv
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import collection_source

DEPLOY = Path(__file__).resolve().parent
ROOT = DEPLOY.parent
LOGS = ROOT / "logs" / "ansible-runs"
KEY, TOKEN = "ANSIBLE_PRIVATE_KEY_FILE", "OP_SERVICE_ACCOUNT_TOKEN"
COLLECTIONS = "ANSIBLE_COLLECTIONS_PATH"
TMP, CACHE = "DEPLOY_TMP", "OP_CREDENTIALS_CACHE_FILE"
# `op` for a play in GitHub Actions: the real one, its answer kept where Mask finds it, and only then
# passed on
OP = """#!/bin/sh
umask 077
said=$(mktemp {folder}/XXXXXXXX) || exit 1
{op} "$@" > "$said"
status=$?
mv "$said" "$said.said" && cat "$said.said" && exit "$status"
"""
# How a value is written inside quotes: JSON, with and without \u escapes, Python and YAML
QUOTES = (
    lambda text: json.dumps(text)[1:-1],
    lambda text: json.dumps(text, ensure_ascii=False)[1:-1],
    lambda text: repr(text)[1:-1],
    lambda text: text.replace("'", "''"),
)
# ansible's own ssh arguments, the repo's host keys instead of the machine's, and no key of an agent's
SSH_ARGS = (
    "-C -o ControlMaster=auto -o ControlPersist=60s"
    " -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null"
    " -o IdentitiesOnly=yes -o IdentityAgent=none"
)
VARIABLE = re.compile(r"(?!ansible_)[a-z_][a-z0-9_]*")
VALUE = re.compile(r"[A-Za-z0-9_.:/@-]*")
HOST = re.compile(r"(\S+)\s+: ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)\s")


class Refused(Exception):
    """The run can't start, or can't be trusted; the message says why."""


@dataclass(frozen=True)
class Host:
    """One host's line of the recap."""

    ok: int
    changed: int
    unreachable: int
    failed: int


@dataclass
class Result:
    """What ansible-playbook said: its exit code and its recap (None: it never printed one)."""

    returncode: int
    recap: dict[str, Host] | None = field(default=None)

    def problem(self, *, settled: bool = False) -> str:
        """Why this run is a failure, or "". ``settled``: it may not have changed anything."""
        hosts = self.recap or {}
        if self.returncode != 0:
            return f"ansible-playbook exited {self.returncode}"
        if lost := [name for name, host in hosts.items() if host.unreachable or host.failed]:
            return f"failed or unreachable: {', '.join(lost)}"
        if not any(host.ok for host in hosts.values()):
            return "nothing ran: the recap names no host with a finished task"
        if settled and (moved := [name for name, host in hosts.items() if host.changed]):
            return f"a second run still changes {', '.join(moved)}: the play is not idempotent"
        return ""


def in_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def git(*args: str) -> str:
    """Git's output in this repo, or "" if it fails."""
    argv = ["git", "-C", str(ROOT), *args]
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def selected_source() -> collection_source.Source | None:
    try:
        return collection_source.selected()
    except collection_source.SourceError as error:
        raise Refused(str(error)) from error


def ansible_env(inherited: Mapping[str, str] = os.environ) -> dict[str, str]:
    """An environment in which ansible.cfg is the only configuration of ansible, and collections
    come from DEPLOY_STATE alone, a directory for each content of requirements.yml."""
    state = Path(os.environ.get("DEPLOY_STATE", DEPLOY))
    env = {k: v for k, v in inherited.items() if not k.startswith("ANSIBLE_")}
    wanted = hashlib.sha256((DEPLOY / "requirements.yml").read_bytes()).hexdigest()[:16]
    if source := selected_source():
        wanted = f"{wanted}-{source.key}"
    return env | {
        "ANSIBLE_CONFIG": str(DEPLOY / "ansible.cfg"),
        COLLECTIONS: str(state / "collections" / wanted),
    }


def sourced(path: Path, inherited: Mapping[str, str]) -> dict[str, str]:
    """The environment after a shell has read ``path``."""
    argv = ["bash", "-c", 'set -a && . "$1" && env -0', "headless", str(path)]
    done = subprocess.run(argv, env=dict(inherited), capture_output=True, text=True, check=False)
    if done.returncode != 0:
        msg = f"reading {path} failed (exit {done.returncode})"
        raise Refused(msg)
    return dict(entry.split("=", 1) for entry in done.stdout.split("\0") if "=" in entry)


def outside(name: str, path: Path) -> Path:
    """The file ``path`` really is, refused in this checkout or its main one: the devcontainer has
    both mounted, so whatever runs there could read it."""
    real = path.expanduser().resolve()
    if not real.is_file():
        msg = f"{name}: there is no file {path} (docs/template/deploy.md)"
        raise Refused(msg)
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    mounted = [ROOT, *([Path(common).resolve().parent] if common else [])]
    if inside := [str(place) for place in mounted if real.is_relative_to(place)]:
        msg = f"{name}: {real} is inside {inside[0]}, which the devcontainer can read: move it out"
        raise Refused(msg)
    return real


def credentials() -> dict[str, str]:
    """The environment of a run: ansible_env plus the key and the token, both there."""
    if os.environ.get("IN_DEVCONTAINER") == "1":
        msg = "this runs on the host: the devcontainer has neither the SSH key nor the token"
        raise Refused(msg)
    if "DEPLOY_STATE" not in os.environ:
        msg = "run this through `make play` or `make deploy`, which say where its programs are"
        raise Refused(msg)
    if in_actions():
        found, source = dict(os.environ), "the environment"
    else:
        path = outside("the credentials", Path(os.environ["DEPLOY_CREDENTIALS"]))
        if path.stat().st_mode & 0o077:
            msg = f"others can read {path}: chmod 600 it"
            raise Refused(msg)
        clean = {k: v for k, v in ansible_env().items() if k != TOKEN}
        found, source = sourced(path, clean), str(path)
    if missing := [name for name in (KEY, TOKEN) if not found.get(name)]:
        msg = f"{source} does not set {' and '.join(missing)}"
        raise Refused(msg)
    key = outside(KEY, Path(found[KEY]))
    known_hosts = shlex.quote(f"UserKnownHostsFile={DEPLOY / 'known_hosts'}")
    return ansible_env(found) | {
        KEY: str(key),
        TOKEN: found[TOKEN],
        "ANSIBLE_SSH_ARGS": f"{SSH_ARGS} -o {known_hosts}",
    }


@contextlib.contextmanager
def private_directory(env: Mapping[str, str]) -> Iterator[dict[str, str]]:
    """``env`` with DEPLOY_TMP, a new directory outside the checkout that only this user can read. It
    is gone afterwards, also when a signal ends the run."""

    def stop(number: int, _frame: object) -> None:
        for each in before:  # nothing interrupts the clean-up
            signal.signal(each, signal.SIG_IGN)
        sys.exit(128 + number)

    state = Path(os.environ["DEPLOY_STATE"])
    state.mkdir(parents=True, exist_ok=True)
    stops = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = {number: signal.getsignal(number) for number in stops}
    for number in stops:
        signal.signal(number, stop)
    try:
        with tempfile.TemporaryDirectory(prefix="tmp-", dir=state) as tmp:
            new = dict(env) | {TMP: tmp, CACHE: str(Path(tmp) / "credentials.json")}
            if in_actions() and (op := shutil.which("op", path=env.get("PATH"))):
                wrapper = Path(tmp) / "op" / "op"
                wrapper.parent.mkdir()
                folder = shlex.quote(str(wrapper.parent))
                wrapper.write_text(OP.format(folder=folder, op=shlex.quote(op)))
                wrapper.chmod(0o700)
                new["PATH"] = f"{wrapper.parent}{os.pathsep}{env['PATH']}"
            yield new
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


class Mask:
    """Replaces what `op` answered so far, in this run, by ***. GitHub's own ::add-mask:: is no use to
    a play: nothing it prints is a workflow command (plain_output). The answers are kept as long as
    the cache of credentials (CACHE), so a value a later step reads from there is known too."""

    def __init__(self, env: Mapping[str, str]) -> None:
        self.folder = Path(env[TMP]) / "op"
        self.read: set[Path] = set()
        self.words: set[str] = set()
        self.pattern: re.Pattern[str] | None = None

    def learn(self, said: str) -> None:
        """Each line of the answer and of each value in it, as is and as JSON, YAML and Python quote
        it, once or twice. A line of under 4 characters stays: without it a log could not be read."""
        texts: list[object] = [said]

        def values(item: dict[str, object]) -> dict[str, object]:
            texts.extend((item.get("value"), item.get("totp")))
            return item

        try:
            answer = json.loads(said, object_hook=values)
        except ValueError:
            answer = said
        if not isinstance(answer, dict | list):
            # `op read`, or `op item get --fields a,b`: a line of CSV. One quoted field is JSON too.
            texts.append(answer)
            with contextlib.suppress(csv.Error):
                texts.extend(part for row in csv.reader(said.splitlines(True)) for part in row)
        lines = {line.strip() for text in texts if text for line in str(text).splitlines()}
        for line in (line for line in lines if len(line) >= 4):  # noqa: PLR2004 said above
            forms = {line}
            for _ in range(2):
                forms |= {quote(form) for form in forms for quote in QUOTES}
            self.words |= forms

    def __call__(self, text: str) -> str:
        if new := set(self.folder.glob("*.said")) - self.read:
            for answer in new:
                self.learn(answer.read_text(errors="replace"))
            self.read |= new
            longest_first = sorted(self.words, key=len, reverse=True)
            self.pattern = re.compile("|".join(map(re.escape, longest_first)) or "(?!)")
        return self.pattern.sub("***", text) if self.pattern else text


def install_collections(env: Mapping[str, str]) -> None:
    """requirements.yml's collections where ``env`` has them, unless they are there: whole or not
    at all, as the last step is a rename."""
    target = Path(env[COLLECTIONS])
    if target.is_dir():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch, plain_output():
        new = Path(scratch) / "new"
        new.mkdir()
        argv = ["ansible-galaxy", "collection", "install", "-r", "requirements.yml", "-p", str(new)]
        if source := selected_source():
            try:
                collection_source.validate_requirements(DEPLOY / "requirements.yml")
                source.install(DEPLOY, new, ["-r", "requirements.yml"])
            except collection_source.SourceError as error:
                raise Refused(str(error)) from error
        elif subprocess.run(argv, env=dict(env), cwd=DEPLOY, check=False).returncode != 0:
            msg = "installing requirements.yml's collections failed"
            raise Refused(msg)
        try:
            new.rename(target)
        except OSError:
            if not target.is_dir():  # another run's, from the same file
                raise


@contextlib.contextmanager
def plain_output() -> Iterator[None]:
    """In GitHub Actions, no line printed inside is a workflow command, whatever a host sends."""
    token = secrets.token_hex(16)
    if in_actions():
        print(f"::stop-commands::{token}", flush=True)
    try:
        yield
    finally:
        if in_actions():
            print(f"::{token}::", flush=True)


def run(
    playbook: Path, env: Mapping[str, str], variables: list[str], *, check: bool = False
) -> Result:
    """Run ``playbook`` with each of ``variables`` as an `-e`: its output shown, logged and read. A
    check in GitHub Actions names what would change, without the diff: that can show a secret."""
    LOGS.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    log = LOGS / f"{started}-{playbook.stem}.log"
    options = [word for value in variables for word in ("-e", value)]
    options += ["--check"] if check else []
    options += ["--diff"] if check and not in_actions() else []
    settings = {"ANSIBLE_LOG_PATH": str(log), "PYTHONUNBUFFERED": "1"}
    if in_actions():  # no diff whatever ansible.cfg says, and no value split over two lines
        settings |= {
            "ANSIBLE_DIFF_ALWAYS": "false",
            "ANSIBLE_CALLBACK_YAML_LINE_WIDTH": "no-break",
        }
    masked = Mask(env)
    line = {
        "timestamp": started,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "commit": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "playbook": str(playbook.relative_to(ROOT)),
        "options": options,
        "log": str(log.relative_to(ROOT)),
    }
    with (LOGS / "runs.jsonl").open("a") as runs:
        runs.write(json.dumps(line) + "\n")
    recap: dict[str, Host] | None = None
    with (
        plain_output(),
        subprocess.Popen(
            ["ansible-playbook", str(playbook), *options],
            cwd=DEPLOY,
            env=dict(env) | settings,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as process,
    ):
        assert process.stdout is not None  # noqa: S101 it is a pipe
        try:
            for text in process.stdout:
                print(masked(text), end="", flush=True)
                if text.startswith("PLAY RECAP "):
                    recap = {}  # the last one is ansible's own: nothing a task prints comes after it
                elif recap is not None and (host := HOST.match(text)):
                    recap[host[1]] = Host(*map(int, host.groups()[1:]))
        except BaseException:  # a signal: ansible stops first, or it would go on without us
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            raise
    return Result(process.returncode, recap)


def chosen_playbook(value: str) -> Path:
    path = (ROOT / value).resolve()
    if not path.is_file() or DEPLOY / "playbooks" not in path.parents:
        msg = f"PLAYBOOK must be a file under deploy/playbooks/, not {value!r}"
        raise Refused(msg)
    return path


def extra(value: str) -> list[str]:
    """EXTRA's `name=value` words as one JSON object: ansible splits `k=v` text again, so a quoted
    value could smuggle in a second variable."""
    pairs = {}
    for word in value.split():
        name, equals, text = word.partition("=")
        if not equals or not VARIABLE.fullmatch(name) or not VALUE.fullmatch(text):
            msg = f"EXTRA takes name=value with a plain value, and no ansible_*, not {word!r}"
            raise Refused(msg)
        pairs[name] = text
    return [json.dumps(pairs)] if pairs else []


def main() -> int:
    try:
        playbook = chosen_playbook(os.environ.get("PLAYBOOK", ""))
        variables = extra(os.environ.get("EXTRA", ""))
        base = credentials()
        install_collections(base)
    except Refused as error:
        print(f"make play: {error}", file=sys.stderr)
        return 2
    with private_directory(base) as env:
        result = run(playbook, env, variables, check=os.environ.get("CHECK") == "1")
    if problem := result.problem():
        print(f"make play: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
