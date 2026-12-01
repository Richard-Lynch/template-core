"""Walk the fleet (fleet.toml's `[[repo]]` rows): its state, its pins, and what is left behind.

Usage, on the host (`gh` as you, `git` and `docker` on this machine):

- `make fleet-status [ARGS=--strict]`: per repo, main's latest CI run, open Renovate PRs, and for
  a generated repo whether its `.copier-answers.yml` is on the newest template-core tag.
  `--strict` exits 1 if a main is red, a repo is behind, or `gh` failed for one.
- `make fleet-pins`: every `uses: Richard-Lynch/<repo>@<ref>` in a fleet workflow whose ref is not
  an exact vX.Y.Z or a commit SHA; exits 1 if any.
- `make fleet-clean [ARGS=--apply]`: in each fleet checkout under ~/code (`--root`), the clean
  worktrees and the branches merged into origin/main or whose upstream is gone, and the
  devcontainers (and their compose volumes) of folders under the root that no longer exist.
  Without `--apply` it only reports. It never forces: `git worktree remove`, `git branch -d`.
"""

import argparse
import base64
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLEET = ROOT / "fleet.toml"
OWNER = "Richard-Lynch"
TEMPLATE = f"{OWNER}/template-core"
ROLES = ("template", "tool", "generated")
VERSION = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
SHA = re.compile(r"[0-9a-f]{40}")
USES = re.compile(
    rf"""^\s*(?:-\s*)?uses:\s*["']?(?P<uses>{OWNER}/[\w.-]+(?:/[^@\s"']*)?@(?P<ref>[^\s"'#]+))""",
    re.IGNORECASE,
)
FOLDER_LABEL = "devcontainer.local_folder"
PROJECT_LABEL = "com.docker.compose.project"
LABELS = (FOLDER_LABEL, PROJECT_LABEL)
PROTECTED = frozenset({"main", "master"})


@dataclass(frozen=True)
class Repo:
    """A `[[repo]]` row of fleet.toml."""

    name: str
    role: str
    note: str = ""

    @property
    def slug(self) -> str:
        return f"{OWNER}/{self.name}"


def load(path: Path) -> list[Repo]:
    rows = tomllib.loads(path.read_text()).get("repo", [])
    return [Repo(str(r["name"]), str(r["role"]), str(r.get("note", ""))) for r in rows]


def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Every command this tool runs goes through here (the tests replace it)."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)


class CommandError(Exception):
    """A command failed; its message is the command and its stderr."""


def out(argv: list[str]) -> str:
    result = run(argv)
    if result.returncode != 0:
        command = " ".join(a for a in argv[:5] if not a.startswith("/"))
        why = result.stderr.strip() or f"exit {result.returncode}"
        msg = f"{command}: {why}"
        raise CommandError(msg)
    return result.stdout


def contents(slug: str, path: str) -> str | None:
    """A file of a repo's default branch, or None if it does not exist."""
    result = run(["gh", "api", f"repos/{slug}/contents/{path}"])
    if result.returncode != 0:
        if "HTTP 404" in result.stderr:
            return None
        msg = f"gh api {path}: {result.stderr.strip()}"
        raise CommandError(msg)
    data = json.loads(result.stdout)
    assert isinstance(data, dict)
    return base64.b64decode(str(data["content"])).decode()


# --- status ---------------------------------------------------------------------------------


def semver(tag: str) -> tuple[int, int, int] | None:
    found = VERSION.fullmatch(tag)
    if found is None:
        return None
    major, minor, patch = (int(part) for part in found.groups())
    return major, minor, patch


def newest(tags: list[str]) -> str | None:
    """The highest vX.Y.Z tag by semver (not by string: v10 > v2)."""
    versions = {tag: v for tag in tags if (v := semver(tag)) is not None}
    return max(versions, key=versions.__getitem__) if versions else None


def ci_state(runs: list[dict[str, object]]) -> str:
    """green, red, running or none, from `gh run list --limit 1`."""
    if not runs:
        return "none"
    latest = runs[0]
    if latest.get("status") != "completed":
        return "running"
    return "green" if latest.get("conclusion") == "success" else "red"


def answers(text: str) -> dict[str, str]:
    """The top-level `key: value` pairs of a .copier-answers.yml (quotes stripped)."""
    pairs = (line.split(":", 1) for line in text.splitlines() if ":" in line and line[:1].strip())
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def on_template(text: str | None) -> str | None:
    """The template version a repo's answers record, or None if it is not from template-core."""
    if text is None:
        return None
    found = answers(text)
    source = found.get("_src_path", "").removesuffix("/").removesuffix(".git")
    if not source.lower().endswith(TEMPLATE.lower()) or not found.get("_commit"):
        return None
    return found["_commit"]


def template_state(commit: str | None, latest: str | None) -> str:
    if commit is None:
        return "not on the template"
    if latest is None or commit == latest:
        return "current"
    return f"behind: {commit} -> {latest}"


@dataclass
class Status:
    repo: Repo
    ci: str = ""
    renovate: int = 0
    template: str = ""
    error: str = ""

    @property
    def bad(self) -> bool:
        return bool(self.error) or self.ci == "red" or self.template.startswith("behind")

    def line(self, width: int) -> str:
        head = f"{self.repo.name:<{width}}  {self.repo.role:<9}"
        if self.error:
            return f"{head}  error: {self.error}"
        parts = [f"main {self.ci}", f"renovate {self.renovate}"]
        if self.template:
            parts.append(self.template)
        return f"{head}  " + "  ".join(parts)


def repo_status(repo: Repo, latest: str | None) -> Status:
    status = Status(repo)
    try:
        fields = "conclusion,status,workflowName"
        argv = ["gh", "run", "list", "-R", repo.slug, "--branch", "main", "--limit", "1"]
        runs = json.loads(out([*argv, "--json", fields]) or "[]")
        status.ci = ci_state(runs)
        argv = ["gh", "pr", "list", "-R", repo.slug, "--author", "app/renovate"]
        status.renovate = len(json.loads(out([*argv, "--json", "number,title"]) or "[]"))
        if repo.role == "generated":
            commit = on_template(contents(repo.slug, ".copier-answers.yml"))
            status.template = template_state(commit, latest)
    except CommandError as error:
        status.error = str(error)
    return status


def status(repos: list[Repo], *, strict: bool) -> int:
    argv = ["gh", "api", f"repos/{TEMPLATE}/tags", "--paginate", "--jq", ".[].name"]
    try:
        latest = newest(out(argv).split())
    except CommandError as error:
        print(f"fleet: template-core tags: {error}", file=sys.stderr)
        latest = None
    statuses = [repo_status(repo, latest) for repo in repos]
    width = max((len(r.name) for r in repos), default=0)
    print(f"newest template-core: {latest or 'unknown'}")
    for found in statuses:
        print(found.line(width))
    return 1 if strict and any(s.bad for s in statuses) else 0


# --- pins -----------------------------------------------------------------------------------


def floating(text: str) -> list[tuple[int, str]]:
    """(line number, `owner/repo[/path]@ref`) of each own-repo `uses:` not pinned exactly."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = USES.match(line)
        if match is None:
            continue
        ref = match["ref"]
        if VERSION.fullmatch(ref) is None and SHA.fullmatch(ref) is None:
            found.append((number, match["uses"]))
    return found


def workflows(repo: Repo) -> list[str]:
    result = run(["gh", "api", f"repos/{repo.slug}/contents/.github/workflows"])
    if result.returncode != 0:
        if "HTTP 404" in result.stderr:
            return []
        msg = f"gh api .github/workflows: {result.stderr.strip()}"
        raise CommandError(msg)
    entries = json.loads(result.stdout)
    assert isinstance(entries, list)
    return sorted(str(e["path"]) for e in entries if e.get("type") == "file")


def pins(repos: list[Repo]) -> int:
    flagged = errors = 0
    for repo in repos:
        try:
            for path in workflows(repo):
                for number, uses in floating(contents(repo.slug, path) or ""):
                    print(f"{repo.name}:{path}:{number}: uses {uses}")
                    flagged += 1
        except CommandError as error:
            print(f"{repo.name}: error: {error}", file=sys.stderr)
            errors += 1
    if flagged or errors:
        return 1
    print(f"✓ every {OWNER} workflow call in the fleet is pinned to a vX.Y.Z or a SHA")
    return 0


# --- clean ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Worktree:
    path: str
    branch: str | None  # None when detached


@dataclass(frozen=True)
class Branch:
    name: str
    merged: bool
    gone: bool

    @property
    def done(self) -> bool:
        return self.name not in PROTECTED and (self.merged or self.gone)

    @property
    def why(self) -> str:
        return "merged" if self.merged else "upstream gone"


@dataclass(frozen=True)
class Container:
    id: str
    name: str
    folder: str
    project: str


@dataclass
class Plan:
    """What clean removes, per checkout, and the orphaned devcontainers."""

    worktrees: dict[str, list[tuple[Worktree, Branch]]] = field(default_factory=dict)
    branches: dict[str, list[Branch]] = field(default_factory=dict)
    containers: list[Container] = field(default_factory=list)
    volumes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        lists = [*self.worktrees.values(), *self.branches.values(), self.containers, self.volumes]
        return not any(lists)


def parse_worktrees(porcelain: str) -> list[Worktree]:
    """`git worktree list --porcelain`, the main checkout first."""
    found = []
    for block in porcelain.strip().split("\n\n"):
        lines = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        if "worktree" in lines:
            branch = lines.get("branch")
            found.append(Worktree(lines["worktree"], branch and branch.removeprefix("refs/heads/")))
    return found


def plan_git(
    worktrees: list[Worktree], branches: list[Branch], dirty: Callable[[str], bool]
) -> tuple[list[tuple[Worktree, Branch]], list[Branch]]:
    """The worktrees (clean, on a done branch) and branches (done, not checked out) to remove.

    A removed worktree frees its branch, so that branch goes too.
    """
    done = {b.name: b for b in branches if b.done}
    linked = worktrees[1:]
    removed = [(wt, done[wt.branch]) for wt in linked if wt.branch in done and not dirty(wt.path)]
    freed = {wt.path for wt, _ in removed}
    kept = {wt.branch for wt in worktrees if wt.path not in freed}
    return removed, [b for b in done.values() if b.name not in kept]


def plan_docker(
    containers: list[Container], root: Path, exists: Callable[[Path], bool]
) -> list[Container]:
    """The devcontainers of folders under ``root`` that no longer exist."""
    return [
        c for c in containers if Path(c.folder).is_relative_to(root) and not exists(Path(c.folder))
    ]


def git(checkout: Path, *argv: str) -> str:
    return out(["git", "-C", str(checkout), *argv])


def branches_of(checkout: Path) -> list[Branch]:
    merged = set(
        git(checkout, "branch", "--merged", "origin/main", "--format=%(refname:short)").split()
    )
    refs = git(
        checkout, "for-each-ref", "refs/heads", "--format=%(refname:short) %(upstream:track)"
    )
    found = []
    for line in refs.splitlines():
        name, _, track = line.partition(" ")
        found.append(Branch(name, merged=name in merged, gone=track == "[gone]"))
    return found


def is_dirty(path: str) -> bool:
    result = run(["git", "-C", path, "status", "--porcelain"])
    return result.returncode != 0 or bool(result.stdout.strip())


def docker_containers() -> list[Container]:
    columns = ["{{.ID}}", "{{.Names}}", *(f'{{{{.Label "{label}"}}}}' for label in LABELS)]
    argv = ["docker", "ps", "--all", "--filter", f"label={FOLDER_LABEL}"]
    lines = out([*argv, "--format", "\t".join(columns)]).splitlines()
    rows = (line.split("\t") for line in lines if line.strip())
    return [Container(*row) for row in rows if len(row) == len(columns)]


def plan(repos: list[Repo], root: Path) -> Plan:
    found = Plan()
    for repo in repos:
        checkout = root / repo.name
        if not (checkout / ".git").exists():
            continue
        try:
            git(checkout, "fetch", "--prune", "--quiet")
            worktrees = parse_worktrees(git(checkout, "worktree", "list", "--porcelain"))
            removed, branches = plan_git(worktrees, branches_of(checkout), is_dirty)
        except CommandError as error:
            print(f"{repo.name}: error: {error}", file=sys.stderr)
            continue
        found.worktrees[repo.name] = removed
        found.branches[repo.name] = branches
    try:
        containers = docker_containers()
    except CommandError as error:
        print(f"docker: {error}: containers skipped", file=sys.stderr)
        return found
    found.containers = plan_docker(containers, root, Path.exists)
    orphaned = {c.id for c in found.containers}
    live = {c.project for c in containers if c.id not in orphaned}
    for project in sorted({c.project for c in found.containers if c.project} - live):
        argv = ["docker", "volume", "ls", "--quiet", "--filter", f"label={PROJECT_LABEL}={project}"]
        found.volumes += out(argv).split()
    return found


def report(found: Plan) -> list[str]:
    lines = []
    for name in sorted({*found.worktrees, *found.branches}):
        items = [f"  worktree {wt.path} ({wt.branch}, {b.why})" for wt, b in found.worktrees[name]]
        items += [f"  branch {b.name} ({b.why})" for b in found.branches[name]]
        if items:
            lines += [name, *items]
    if found.containers or found.volumes:
        lines.append("docker")
        lines += [f"  container {c.name} ({c.folder} is gone)" for c in found.containers]
        lines += [f"  volume {v}" for v in found.volumes]
    return lines


def apply(found: Plan, root: Path) -> int:
    failed = 0
    actions: list[list[str]] = []
    for name in sorted({*found.worktrees, *found.branches}):
        checkout = str(root / name)
        actions += [
            ["git", "-C", checkout, "worktree", "remove", wt.path]
            for wt, _ in found.worktrees[name]
        ]
        actions += [["git", "-C", checkout, "branch", "-d", b.name] for b in found.branches[name]]
    actions += [["docker", "rm", "--force", c.id] for c in found.containers]
    actions += [["docker", "volume", "rm", v] for v in found.volumes]
    for argv in actions:
        result = run(argv)
        if result.returncode == 0:
            print(f"✓ {' '.join(argv)}")
        else:
            print(f"✗ {' '.join(argv)}: {result.stderr.strip()}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


def clean(repos: list[Repo], root: Path, *, apply_it: bool) -> int:
    found = plan(repos, root.expanduser().resolve())
    if found.empty:
        print("nothing to clean")
        return 0
    if not apply_it:
        print("would remove (ARGS=--apply removes it):")
        print("\n".join(report(found)))
        return 0
    return apply(found, root.expanduser().resolve())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tools/fleet.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    status_cmd = commands.add_parser("status", help="CI, Renovate and template version per repo")
    status_cmd.add_argument("--strict", action="store_true", help="exit 1 if red or behind")
    commands.add_parser("pins", help="own-repo workflow calls not pinned exactly")
    clean_cmd = commands.add_parser("clean", help="merged branches, worktrees, orphaned containers")
    clean_cmd.add_argument("--apply", action="store_true", help="remove them (default: report)")
    clean_cmd.add_argument("--root", type=Path, default=Path("~/code"), help="where checkouts are")
    args = parser.parse_args(argv)
    repos = load(FLEET)
    if args.command == "status":
        return status(repos, strict=args.strict)
    if args.command == "pins":
        return pins(repos)
    return clean(repos, args.root, apply_it=args.apply)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
