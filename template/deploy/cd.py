# managed by template-core
"""What a change deploys, and how: the units of deploy.toml (docs/template/deploy.md).

    cd.py check          deploy.toml is right, and every file here belongs to a unit
    cd.py lint           ansible-lint over what this branch changes, and the plays that use it
    cd.py plan           the units this branch affects, in the order a merge deploys them
    cd.py plan --live    in cd.yml: the units to deploy now, since the last deploy that worked
    cd.py verify         in cd.yml: this run is the newest, its commit a merged pull request's, and
                         main's rules want an approval
    cd.py deploy         UNIT="a b" [APPLY=1]: preview each unit; or deploy it, dev before prod
    cd.py report         in cd.yml: the issue about a failed run

A unit is affected by every commit that touches one of its files, not by the difference between two
commits: a revert after a failed deploy leaves no difference, and has to be deployed all the same.
Stdlib only: `plan` and `report` run on a plain GitHub-hosted runner.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

import play
from play import DEPLOY, ROOT, Refused

STAGES = ("dev", "prod")  # the order they deploy in
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# What `plan --live` answers for no unit, and for a commit that a newer one has overtaken. An empty
# answer is a mistake, not a plan.
NOTHING, SUPERSEDED = "none", "superseded"
DEPLOYED = "deployed"  # the job of cd.yml that only a run which left nothing undone gets to
PATIENCE = (5, 15)  # seconds: GitHub may not know a merge's pull request at once
FULL_SHA = re.compile(r"[0-9a-f]{40}")
HOSTED = re.compile(
    r"(ubuntu|windows|macos)-(latest|slim|\d+(\.\d+)?)(-(arm|intel|large|xlarge|vs\d+))?"
)
STEP = re.compile(r"[a-z][a-z ]{0,39}")  # a step's name, as `report` is given it
UNITS, LOCK = "deploy.toml", "uv.lock"
# What every unit is made from, so a change affects them all: the collections, ansible's settings,
# the hosts and their variables, and the locked packages a deploy runs with (`runtime`).
SHARED = ("requirements.yml", "ansible.cfg", LOCK, "inventory/*")
# What no unit is made from: the stack's own tools, the checks, and what ssh and git read.
NOT_DEPLOYED = (
    "PURPOSE.md", "README.md", ".gitignore", ".ansible-lint", "play.py", "cd.py", "importable.py",
    "stack.mk", "collection_source.py",
    "pyproject.toml", "known_hosts", UNITS, "tests/*", "runner/*",
)  # fmt: skip
FIELDS: dict[str, type] = {
    "stage": str, "playbook": str, "vars_file": str, "apply_vars": dict, "prove": str,
    "paths": list, "rollback": str,
}  # fmt: skip
# A change to one of these is a deploy. `paths` too: a file that was removed, or that no unit has
# any more, is in no list that could match it.
RUNS = ("playbook", "vars_file", "apply_vars", "prove", "paths")
TITLE = "A deploy failed"
BOT = "github-actions[bot]"


@dataclass(frozen=True)
class Unit:
    """One entry of deploy.toml."""

    name: str
    stage: str
    playbook: str
    vars_file: str = ""
    apply_vars: dict[str, object] = field(default_factory=dict)
    prove: str = ""
    paths: tuple[str, ...] = ()
    rollback: str = ""

    @property
    def files(self) -> list[str]:
        """The files it names; a change to one affects it, as does one that ``paths`` matches."""
        return [name for name in (self.playbook, self.vars_file, self.prove) if name]

    def uses(self, path: str) -> bool:
        return path in self.files or matches(path, self.paths)

    @property
    def variables(self) -> list[str]:
        return [f"@{DEPLOY / self.vars_file}"] if self.vars_file else []


def matches(path: str, patterns: Iterable[str]) -> bool:
    """A `*` matches any characters, `/` among them."""
    return any(fnmatchcase(path, pattern) for pattern in patterns)


# --- deploy.toml ---


def unit_problems(name: str, entry: object) -> list[str]:
    if not NAME.fullmatch(name) or name in {NOTHING, SUPERSEDED}:
        return ["its name must be lowercase letters, digits and dashes"]
    if not isinstance(entry, dict):
        return ["it must be a table"]
    found = [f"unknown field {key!r}" for key in entry if key not in FIELDS]
    found += [
        f"{key} must be a {kind.__name__}"
        for key, kind in FIELDS.items()
        if key in entry and not isinstance(entry[key], kind)
    ]
    if entry.get("stage") not in STAGES:
        found.append(f"stage must be one of {', '.join(STAGES)}")
    if not entry.get("playbook"):
        found.append("it needs a playbook")
    paths = entry.get("paths", [])
    if isinstance(paths, list) and not all(isinstance(path, str) for path in paths):
        found.append("paths must be strings")
    try:
        json.dumps(entry.get("apply_vars"))
    except TypeError:
        found.append("apply_vars must be plain values")
    return found


def load() -> tuple[list[Unit], list[str]]:
    """The units in the order they deploy, and the files listed as `manual`."""
    try:
        declared = tomllib.loads((DEPLOY / UNITS).read_text())
    except tomllib.TOMLDecodeError as error:
        msg = f"{UNITS}: {error}"
        raise Refused(msg) from None
    entries, manual = declared.pop("units", {}), declared.pop("manual", [])
    problems = [f"unknown entry {key!r}" for key in declared]
    if not isinstance(manual, list) or not all(isinstance(path, str) for path in manual):
        problems.append("manual must be a list of paths")
    if not isinstance(entries, dict):
        problems.append("units must be tables, [units.<name>]")
        entries = {}
    for name, entry in entries.items():
        problems += [f"unit {name!r}: {problem}" for problem in unit_problems(name, entry)]
    if problems:
        raise Refused("\n".join(f"{UNITS}: {problem}" for problem in problems))
    units = [
        Unit(name, **entry | {"paths": tuple(entry.get("paths", []))})
        for name, entry in entries.items()
    ]
    return sorted(units, key=lambda unit: STAGES.index(unit.stage)), manual


def runner_problems() -> list[str]:
    """Each job but cd.yml's deploy that asks for anything except a literal GitHub-hosted label,
    since an expression, a group or `self-hosted` can all mean the deploy runner; and cd.yml if
    anything but a push to main starts it. A called workflow (`uses`) has its own jobs."""
    import yaml  # ansible-core's: only this check needs it, and `plan` has the stdlib alone

    folder, found = ROOT / ".github" / "workflows", []
    cd = yaml.safe_load((folder / "cd.yml").read_text())
    if cd.get("on", cd.get(True)) != {"push": {"branches": ["main"]}}:  # YAML reads `on` as true
        found.append("cd.yml: it must start on a push to main and on nothing else")
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        for name, job in (yaml.safe_load(path.read_text()) or {}).get("jobs", {}).items():
            asked = job.get("runs-on")
            asked = asked if isinstance(asked, list) else [asked]
            hosted = asked and all(isinstance(x, str) and HOSTED.fullmatch(x) for x in asked)
            if (path.name, name) != ("cd.yml", "apply") and "uses" not in job and not hosted:
                problem = "runs-on must be a literal GitHub-hosted label, such as ubuntu-latest"
                found.append(f"{path.name}: job {name!r}: {problem}")
    return [f".github/workflows/{problem}" for problem in found]


def check() -> int:
    """Every file a unit names is there, every pattern matches one, every file has a unit; and only
    cd.yml has the runner."""
    units, manual = load()
    files = listed("ls-files", "--cached", "--others", "--exclude-standard")
    files = {name for name in files if (DEPLOY / name).is_file()}
    problems = [
        f"unit {unit.name!r}: no file {name!r}"
        for unit in units
        for name in unit.files
        if name not in files
    ]
    patterns = [(f"unit {unit.name!r}: paths", path) for unit in units for path in unit.paths]
    patterns += [("manual", path) for path in manual]
    problems += [
        f"{where}: {pattern!r} matches no file"
        for where, pattern in patterns
        if not any(fnmatchcase(name, pattern) for name in files)
    ]
    problems += [
        f"no unit uses {name!r}: add it to a unit's paths, or to `manual` if no merge deploys it"
        for name in sorted(files)
        if not matches(name, (*SHARED, *NOT_DEPLOYED, *manual))
        and not any(unit.uses(name) for unit in units)
    ]
    if problems := [f"{UNITS}: {problem}" for problem in problems] + runner_problems():
        raise Refused("\n".join(problems))
    print(f"{UNITS}: {len(units)} unit(s), every file accounted for")
    return 0


# --- what a change affects ---


def git(*args: str) -> str:
    """Git's output in deploy/, always from the checkout's own repository (`.git` is a file in a
    linked worktree). A failure stops: it must never read as "nothing changed"."""
    here = (f"--git-dir={ROOT / '.git'}", f"--work-tree={ROOT}")
    argv = ["git", "-C", str(DEPLOY), *here, *args]
    done = subprocess.run(argv, capture_output=True, text=True, errors="replace", check=False)
    if done.returncode != 0:
        msg = f"git {args[0]} failed: {done.stderr.strip()}"
        raise Refused(msg)
    return done.stdout


def listed(*args: str) -> set[str]:
    """The file names a git command prints, relative to deploy/, whatever characters they have."""
    return {name for name in git(*args, "-z").split("\0") if name}


@dataclass(frozen=True)
class Change:
    """From one commit to another, or to the files as they are here (``after`` is "")."""

    before: str
    after: str = ""

    def files(self) -> set[str]:
        options = ("--name-only", "--no-renames", "--relative")
        if self.after:
            return listed("diff-tree", "-r", *options, self.before, self.after)
        new = listed("ls-files", "--others", "--exclude-standard")
        return listed("diff", *options, self.before) | new

    @staticmethod
    def text(commit: str, name: str) -> str:
        """A file as ``commit`` has it, "" where it has none."""
        if not commit:
            return (DEPLOY / name).read_text() if (DEPLOY / name).is_file() else ""
        path = f"./{name}"
        return git("show", f"{commit}:{path}") if git("ls-tree", commit, "--", path) else ""

    def differs(self, name: str, view: Callable[[str], object]) -> bool:
        return view(self.text(self.before, name)) != view(self.text(self.after, name))


def runtime(lock: str) -> object:
    """The packages of uv.lock that a deploy runs with: the project's dependencies and theirs, not
    the `dev` group's. The whole text when it can't be read that way."""
    try:
        packages = tomllib.loads(lock)["package"]
        found, names = [], [p["name"] for p in packages if "virtual" in p["source"]]
        for name in names:  # it grows as their dependencies are met
            for package in (p for p in packages if p["name"] == name):
                found.append((name, package.get("version"), str(package["source"])))
                needs = [package.get("dependencies", [])]
                needs += package.get("optional-dependencies", {}).values()
                names += {n["name"] for group in needs for n in group} - set(names)
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        return lock
    return sorted(found) or lock


def runs(units: str) -> dict[str, list[object]]:
    """What each unit of a deploy.toml runs. An unreadable one has none, so every unit differs."""
    try:
        entries = tomllib.loads(units).get("units", {})
        return {name: [entry.get(key) for key in RUNS] for name, entry in entries.items()}
    except (tomllib.TOMLDecodeError, AttributeError):
        return {}


def affected(units: list[Unit], changes: Iterable[Change]) -> dict[str, str]:
    """The affected units' names, in the order they deploy, each with a file that made it so."""
    why: dict[str, str] = {}
    for change in changes:
        files = change.files()
        if LOCK in files and not change.differs(LOCK, runtime):
            files.remove(LOCK)
        for unit in units:
            reason = min((f for f in files if matches(f, SHARED) or unit.uses(f)), default="")
            if (
                not reason
                and UNITS in files
                and change.differs(UNITS, lambda text, name=unit.name: runs(text).get(name))
            ):
                reason = UNITS
            if reason:
                why.setdefault(unit.name, reason)
    return {unit.name: why[unit.name] for unit in units if unit.name in why}


def branch() -> Change | None:
    """This checkout against where it left main; None on main itself, or with no main to ask."""
    main = play.git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")
    if not main:
        return None
    change = Change(git("merge-base", main, "HEAD").strip())
    on_main = change.before == git("rev-parse", "HEAD").strip()
    return None if on_main and not change.files() else change


def lint() -> int:
    """The files this branch changes and the plays of the units it affects; all of them on main, and
    when what they share or the linter changes. ansible-lint checks the syntax of each play, with
    all that it includes."""
    env = play.ansible_env()
    play.install_collections(env)
    change, targets = branch(), []
    files = change.files() if change else set()
    if change and not any(matches(name, (*SHARED, ".ansible-lint")) for name in files):
        units, _ = load()
        names = affected(units, [change])
        plays = {name for unit in units if unit.name in names for name in unit.files}
        changed = {name for name in files if name.endswith((".yml", ".yaml"))}
        changed = {name for name in changed if not name.startswith("tests/")}
        targets = sorted(name for name in plays | changed if (DEPLOY / name).is_file())
        if not targets:
            print("ansible-lint: this branch changes no play")
            return 0
    print(f"+ ansible-lint {' '.join(targets) or '(everything)'}", flush=True)
    argv = ["ansible-lint", "--", *targets]
    return subprocess.run(argv, cwd=DEPLOY, env=env, check=False).returncode


# --- GitHub ---


def api(path: str, body: dict[str, str] | None = None) -> object:
    """GitHub's answer for this repo; anything but a success stops."""
    request = urllib.request.Request(  # noqa: S310 GitHub's own address
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        data=json.dumps(body).encode() if body else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 as above
            return json.load(answer)
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        msg = f"asking GitHub for {path.partition('?')[0]} failed: {error}"
        raise Refused(msg) from None


def output(**values: str) -> None:
    """This step's outputs, for the jobs after it."""
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a") as file:
            file.writelines(f"{name}={value}\n" for name, value in values.items())


def summary(text: str) -> None:
    """A part of the run's page. Units' names only: a file's name could be anything."""
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a") as file:
            file.write(f"{text}\n")


def current() -> bool:
    """Whether this run is the one to deploy: main's newest commit is its own, or no later commit has
    a run (`[skip ci]` starts none). When one has, it deploys both, so this one has nothing to do. A re-run
    is refused then: it keeps its commit, and "Re-run failed jobs" its plan too, which would put an
    old commit back over a newer one."""
    commit = os.environ["GITHUB_SHA"]
    if git("rev-parse", "HEAD").strip() != commit:
        msg = f"the commit checked out is not this run's, {commit}"
        raise Refused(msg)
    main = api(f"compare/{commit}...refs/heads/main?per_page=100")
    if main["status"] == "identical":
        return True
    if main["status"] != "ahead":
        msg = f"{commit} is not on main ({main['status']})"
        raise Refused(msg)
    later = {one["sha"] for one in main["commits"]}
    query = "branch=main&event=push&per_page=100"
    runs = api(f"actions/workflows/cd.yml/runs?{query}")["workflow_runs"]
    own = int(os.environ["GITHUB_RUN_ID"])
    if len(later) != main["total_commits"] or own not in {run["id"] for run in runs}:
        msg = "main has moved on, and GitHub's lists don't show whether a later commit has a run"
        raise Refused(msg)
    # By commit, not by id: two merges' runs may be created in the other order.
    if not any(run["head_sha"] in later for run in runs):
        return True
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1":
        msg = "main has moved on since this run: re-run the newest cd run instead"
        raise Refused(msg)
    print("main has moved on: the newer run deploys this commit too")
    summary("Nothing deployed here: main has moved on, and the newer run does it.")
    return False


def merged(commit: str) -> None:
    """Refuse a commit that no pull request into main was merged as."""
    repo = os.environ["GITHUB_REPOSITORY"].lower()
    for pause in (0, *PATIENCE):
        time.sleep(pause)
        for pull in api(f"commits/{commit}/pulls?per_page=100"):
            into = pull["base"]
            if (
                pull["merged_at"]
                and pull["merge_commit_sha"] == commit
                and into["ref"] == "main"
                and into["repo"]["full_name"].lower() == repo
            ):
                return
    msg = f"{commit} is not the merge of a pull request into main, so it is not deployed"
    raise Refused(msg)


def approved() -> None:
    """Refuse unless main's rules, as they are now, want an approval that a push takes back, and by
    someone other than who pushed last: without it, one identity can merge, and so deploy, alone."""
    for rule in api("rules/branches/main?per_page=100"):
        wants = rule.get("parameters", {}) if rule["type"] == "pull_request" else {}
        if (
            wants.get("required_approving_review_count", 0) >= 1
            and wants.get("dismiss_stale_reviews_on_push") is True
            and wants.get("require_last_push_approval") is True
        ):
            return
    msg = (
        "no rule on main wants an approval that a new push dismisses and whoever pushed last can't"
        " give, so nothing is deployed (docs/template/deploy.md, Who can deploy)"
    )
    raise Refused(msg)


def verify() -> int:
    """Before the deploy job reads a secret, whatever the plan said."""
    if current():
        merged(os.environ["GITHUB_SHA"])
        approved()
        output(go="yes")
    return 0


def last_deployed() -> str:
    """The commit of the newest run that left nothing undone, "" for none. A run that was overtaken
    is a success to GitHub, but it never got to the job DEPLOYED."""
    query = "branch=main&event=push&status=success&per_page=20"
    for run in api(f"actions/workflows/cd.yml/runs?{query}")["workflow_runs"]:
        jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        if any(job["name"] == DEPLOYED and job["conclusion"] == "success" for job in jobs):
            return run["head_sha"]
    return ""


def live() -> str:
    """The commit that is deployed: the last good run's, or DEPLOY_FROM if that is later."""
    base = os.environ["DEPLOY_FROM"]
    if not FULL_SHA.fullmatch(base):
        msg = f"the variable DEPLOY_FROM must be a full commit id, not {base!r}"
        raise Refused(msg)
    history = git("rev-list", "HEAD").split()  # newest first
    known = [commit for commit in (last_deployed(), base) if commit in history]
    if not known:
        msg = (
            f"neither the last good run's commit nor DEPLOY_FROM ({base}) is in main's history:"
            " set DEPLOY_FROM to the commit that is live"
        )
        raise Refused(msg)
    return min(known, key=history.index)


def plan(*, from_live: bool) -> int:
    units, _ = load()
    if from_live:
        if not current():
            output(units=SUPERSEDED)
            return 0
        base = live()
        print(f"deployed: {base}")
        commits = git("rev-list", "--first-parent", "--reverse", f"{base}..HEAD").split()
        for commit in commits:  # a deploy is of the whole tree, so of every one of them
            merged(commit)
        why = affected(units, [Change(f"{commit}^1", commit) for commit in commits])
    else:
        change = branch()
        why = affected(units, [change] if change else [])
    rows = ["| | Unit | Stage | Steps |", "| --- | --- | --- | --- |"]
    chosen = [unit for unit in units if unit.name in why]
    for number, unit in enumerate(chosen, 1):
        steps = ", ".join(step.name for step in steps_of(unit, apply=True))
        print(f"{number}. {unit.name} ({unit.stage}): {steps}; because of {why[unit.name]!r}")
        rows.append(f"| {number} | `{unit.name}` | {unit.stage} | {steps} |")
    if not chosen:
        print("no unit is affected: nothing to deploy")
    title = "## Deploying" if from_live else "## What a merge of this deploys"
    summary("\n".join([title, "", *(rows if chosen else ["Nothing: no unit is affected."])]))
    if from_live:
        output(units=" ".join(why) or NOTHING)
    return 0


# --- a deploy ---


@dataclass(frozen=True)
class Step:
    """One run of one play."""

    name: str
    playbook: str
    variables: list[str]
    check: bool = False
    settled: bool = False


def steps_of(unit: Unit, *, apply: bool) -> list[Step]:
    """The preview is the play without its apply_vars or, when it has none, ansible's check mode."""
    applying = [*unit.variables, *([json.dumps(unit.apply_vars)] if unit.apply_vars else [])]
    steps = [Step("preview", unit.playbook, unit.variables, check=not unit.apply_vars)]
    if apply:
        steps += [
            Step("apply", unit.playbook, applying),
            Step("second run", unit.playbook, applying, settled=True),
        ]
        steps += [Step("proof", unit.prove, unit.variables)] if unit.prove else []
    return steps


def deploy() -> int:
    """Every named unit, dev before prod, step by step; the first failure is the end of the run."""
    names, apply = os.environ.get("UNIT", "").split(), os.environ.get("APPLY") == "1"
    units, _ = load()
    known = [unit.name for unit in units]
    if not names or set(names) - set(known):
        msg = f"UNIT must be one or more of: {', '.join(known)}"
        raise Refused(msg)
    credentials = play.credentials()
    play.install_collections(credentials)
    summary(f"## {'Deploy' if apply else 'Preview'}\n")
    summary("| Unit | Step | Result |\n| --- | --- | --- |")
    with play.private_directory(credentials) as env:
        for unit in (unit for unit in units if unit.name in names):
            for step in steps_of(unit, apply=apply):
                title = f"{unit.name}: {step.name}"
                print(f"::group::{title}" if play.in_actions() else f"== {title}", flush=True)
                result = play.run(DEPLOY / step.playbook, env, step.variables, check=step.check)
                if play.in_actions():
                    print("::endgroup::", flush=True)
                problem = result.problem(settled=step.settled)
                summary(f"| `{unit.name}` | {step.name} | {'**failed**' if problem else 'ok'} |")
                if problem:
                    output(unit=unit.name, step=step.name)
                    msg = f"{title} failed: {problem}. Nothing after it ran"
                    raise Refused(msg)
    print(f"{'deployed' if apply else 'previewed'}: {', '.join(n for n in known if n in names)}")
    return 0


def report() -> int:
    """Open the issue about this failed run, or comment on the one that is open. The unit and the
    step can come from a deploy service, so what doesn't look like one is not repeated."""
    env = os.environ
    commit = env["GITHUB_SHA"]
    name, step = env.get("FAILED_UNIT", ""), env.get("FAILED_STEP", "")
    repo = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}"
    where = "It failed outside a unit's steps, or was stopped: the run says where."
    rollback = ""
    if NAME.fullmatch(name) and STEP.fullmatch(step):
        where = f"Unit `{name}` failed at its {step}. Nothing after that was deployed."
        with suppress(Refused):  # a service may have deployed a newer commit than this one
            rollback = next((unit.rollback for unit in load()[0] if unit.name == name), "")
    lines = [
        f"The deploy of {commit} failed. {where}",
        "",
        f"- Run: {repo}/actions/runs/{env['GITHUB_RUN_ID']}",
        "- Fix it forward, or roll back: revert the merge. The revert's own merge deploys again"
        " every unit that the merges since the last good deploy touched.",
        *([f"- To roll `{name}` back: {rollback}"] if rollback else []),
    ]
    lines += ["", "Close this once a deploy has succeeded."]
    query = urllib.parse.urlencode({"state": "open", "creator": BOT, "per_page": 100})
    opened = [i["number"] for i in api(f"issues?{query}") if i["title"] == TITLE]
    path, body = (f"issues/{opened[0]}/comments", {}) if opened else ("issues", {"title": TITLE})
    print(api(path, body | {"body": "\n".join(lines)})["html_url"])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="cd.py", description=__doc__.partition("\n")[0])
    actions = {"check": check, "lint": lint, "verify": verify, "deploy": deploy, "report": report}
    parser.add_argument("action", choices=[*actions, "plan"])
    parser.add_argument("--live", action="store_true", help="plan: since the last good deploy")
    args = parser.parse_args()
    try:
        return plan(from_live=args.live) if args.action == "plan" else actions[args.action]()
    except Refused as error:
        print(f"{args.action}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
