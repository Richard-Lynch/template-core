"""Discover the fleet on GitHub for status, pins and cleanup.

Usage, on the host (`gh` as you, `git` and `docker` on this machine):

- `make fleet-status` or `make fleet-status-strict`: per repo, the default branch tip's CI runs,
  open Renovate PRs, and whether its `.copier-answers.yml` is on the newest template-core tag; for
  template-core, its latest nightly run (D156). `--strict` exits 1 if a default branch or the
  nightly run is not green, a repo is behind or unknown, or `gh` failed for one.
- `make fleet-pins`: every `uses: Richard-Lynch/<repo>@<ref>` in a fleet workflow whose ref is not
  an exact vX.Y.Z or a commit SHA; exits 1 if any.
- `make fleet-clean` or `make fleet-clean-apply`: in each fleet checkout under ~/code
  (`--root`), the branches whose work is provably in the default branch, their unused
  worktrees, and the stopped devcontainers (and their compose volumes) of folders under the root
  that no longer exist; what it leaves, and why. Without `--apply` it only reports; with it, it
  lists then removes exactly that (see the clean section for the rules).
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from tools import dev, fleet_discovery, nightly
from tools.fleet_discovery import CommandError
from tools.fleet_discovery import Repository as Repo

ROOT = Path(__file__).resolve().parents[1]
OWNER = "Richard-Lynch"
OWNERS = (OWNER, "code-is-magic")  # the accounts whose repos are the fleet's own (D193)
TEMPLATE = fleet_discovery.TEMPLATE
TEMPLATE_SOURCES = (TEMPLATE, f"{OWNER}/template-core")
ROLES = ("template", "tool", "generated")
VERSION = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
SHA = re.compile(r"[0-9a-f]{40}")
OWN = "|".join(map(re.escape, OWNERS))
USES = re.compile(
    rf"""^\s*(?:-\s*)?uses:\s*["']?(?P<uses>(?:{OWN})/[\w.-]+(?:/[^@\s"']*)?@(?P<ref>[^\s"'#]+))""",
    re.IGNORECASE,
)
FOLDER_LABEL = "devcontainer.local_folder"
PROJECT_LABEL = "com.docker.compose.project"
LABELS = (FOLDER_LABEL, PROJECT_LABEL)
PROTECTED = frozenset({"main", "master"})


def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Every command this tool runs goes through here (the tests replace it)."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def without_url_credentials(text: str) -> str:
    """Remove URL userinfo while keeping the rest of a diagnostic readable."""
    # Accepted origin URLs contain no whitespace, so \S*@ covers their userinfo.
    text = re.sub(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://)\S*@", r"\1", text)
    text = re.sub(r"(?<![\w/])[^\s/@:]+@([^\s/:]+:)", r"\1", text)
    return re.sub(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s?#]+)[?#][^\s]*", r"\1", text)


def out(argv: list[str]) -> str:
    """Return command output or raise a sanitized error."""
    result = run(argv)
    if result.returncode != 0:
        command = " ".join(a for a in argv[:5] if not a.startswith("/"))
        why = result.stderr.strip() or f"exit {result.returncode}"
        msg = without_url_credentials(f"{command}: {why}")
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
    """Parse an exact release tag for numeric comparison."""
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
    """Combine the workflow runs for the newest pushed commit."""
    if not runs:
        return "none"
    sha = runs[0].get("headSha")
    current = [run for run in runs if run.get("headSha") == sha]
    if any(
        r.get("status") == "completed"
        and r.get("conclusion") not in {"success", "skipped", "neutral"}
        for r in current
    ):
        return "red"
    return "running" if any(r.get("status") != "completed" for r in current) else "green"


def answers(text: str) -> dict[str, str]:
    """The simple top-level pairs of a .copier-answers.yml."""
    result = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([\w-]+):[ \t]*(.*)", line)
        if not match:
            continue
        key, value = match.groups()
        value = value.strip()
        if value.startswith(("'", '"')):
            quote = value[0]
            match = re.fullmatch(rf"{quote}([^\n{quote}]*){quote}(?:\s+#.*)?", value)
            if not match:
                continue
            value = match[1]
        elif value.startswith(("[", "{", "|", ">", "*", "&", "!")):
            continue
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        result[key] = value
    return result


def source_path(text: str) -> str | None:
    """Read the supported YAML scalar forms of _src_path."""
    lines = text.splitlines()
    source = None
    for index, line in enumerate(lines):
        if not re.match(r"(?:_src_path(?=[:\s]|$)|['\"]_src_path['\"])", line):
            continue
        scalar = line
        end = index + 1
        while end < len(lines) and lines[end].startswith((" ", "\t")) and lines[end].strip():
            scalar += " " + lines[end].strip()
            end += 1
        match = re.fullmatch(
            r"(?:_src_path|'_src_path'|\"_src_path\"):[ \t]*"
            r"(?:'((?:[^']|'')*)'|\"([^\"\\]*)\"|([^'\"\[\]{} \t|>*&!#](?:[^#]|(?<![ \t])#)*?))"
            r"[ \t]*(?:[ \t]+#.*)?",
            scalar,
        )
        following = next(
            (row for row in lines[end:] if row.strip() and not row.lstrip().startswith("#")),
            "",
        )
        if not match or following.startswith((" ", "\t")) or source is not None:
            msg = "cannot read _src_path in answers"
            raise ValueError(msg)
        source = (
            match[1].replace("''", "'")
            if match[1] is not None
            else match[2]
            if match[2] is not None
            else match[3].strip()
        )
        if not source:
            msg = "cannot read _src_path in answers"
            raise ValueError(msg)
    return source


def on_template(text: str | None) -> str | None:
    """The template version a repo's answers record, or None if it is not from template-core."""
    if text is None:
        return None
    found = answers(text)
    source = (source_path(text) or "").removesuffix("/").removesuffix(".git")
    if not any(
        source.lower() == slug.lower()
        or source.lower().endswith(("/" + slug.lower(), ":" + slug.lower()))
        for slug in TEMPLATE_SOURCES
    ):
        return None
    return found.get("_commit", "")


def template_state(commit: str | None, latest: str | None) -> str:
    """Describe the discovered template version against the latest release."""
    if not commit or latest is None:
        return "version unknown"
    if commit == latest:
        return "current"
    return f"behind: {commit} -> {latest}"


@dataclass
class Status:
    repo: Repo
    ci: str = ""
    renovate: int = 0
    template: str = ""
    nightly: str = ""
    error: str = ""

    @property
    def bad(self) -> bool:
        return (
            bool(self.error)
            or self.ci != "green"
            or (bool(self.nightly) and self.nightly != "green")
            or self.template.startswith(("behind", "version unknown"))
        )

    def line(self, width: int) -> str:
        head = f"{self.repo.slug:<{width}}  {self.repo.role:<9}"
        if self.error:
            return f"{head}  error: {self.error}"
        parts = [
            f"{self.repo.default_branch or 'no default branch'} {self.ci}",
            f"renovate {self.renovate}",
        ]
        if self.nightly:
            parts.append(f"nightly {self.nightly}")
        if self.template:
            parts.append(self.template)
        return f"{head}  " + "  ".join(parts)


def push_runs(repo: Repo) -> list[dict[str, object]]:
    """Read and validate every push run for the discovered branch tip."""
    branch = quote(repo.default_branch or "", safe="")
    path = (
        f"repos/{repo.slug}/actions/runs?branch={branch}&head_sha={repo.tip_oid}"
        "&event=push&per_page=100"
    )
    runs: list[dict[str, object]] = []
    total = None
    page = 1
    while True:
        data: dict[str, object] = fleet_discovery.typed(
            json.loads(out(["gh", "api", path if page == 1 else f"{path}&page={page}"])),
            dict,
            "runs response",
        )
        count = fleet_discovery.typed(data.get("total_count"), int, "runs total_count")
        rows: list[object] = fleet_discovery.typed(data.get("workflow_runs"), list, "workflow_runs")
        if count < 0 or (total is not None and total != count):
            msg = "inconsistent runs total_count"
            raise ValueError(msg)
        total = count
        for row in rows:
            run = fleet_discovery.typed(row, dict, "workflow run")
            if (
                run.get("head_sha") != repo.tip_oid
                or run.get("head_branch") != repo.default_branch
                or not isinstance(run.get("status"), str)
                or (run.get("status") == "completed" and not isinstance(run.get("conclusion"), str))
            ):
                msg = "invalid workflow run"
                raise ValueError(msg)
            runs.append(run)
        if len(runs) == total:
            return runs
        if not rows or len(runs) > total:
            msg = f"workflow run count mismatch: read {len(runs)}, expected {total}"
            raise ValueError(msg)
        page += 1


def nightly_state(branch: str) -> str:
    """Use the nightly reporter's queries and decision through fleet's command runner."""

    def read(path: str) -> str:
        data = out(["gh", "api", path])

        def invalid(key: str) -> None:
            msg = f"invalid nightly run {key}"
            raise ValueError(msg)

        for run in json.loads(data)["workflow_runs"]:
            if not isinstance(run.get("id"), int) or isinstance(run["id"], bool) or run["id"] < 1:
                invalid("id")
            for key in ("created_at", "status"):
                if not isinstance(run.get(key), str) or not run[key].strip():
                    invalid(key)
            try:
                created = datetime.fromisoformat(run["created_at"])
            except ValueError:
                msg = "invalid nightly run created_at"
                raise ValueError(msg) from None
            if created.utcoffset() is None:
                invalid("created_at")
            if run["status"] == "completed" and (
                not isinstance(run.get("conclusion"), str) or not run["conclusion"].strip()
            ):
                invalid("conclusion")
        return data

    branch = quote(branch, safe="")
    started = nightly.newest(read=read, branch=branch)
    ended = nightly.newest("&status=completed", read=read, branch=branch)
    decision = nightly.decision(started, ended, datetime.now(UTC))
    return {"open": "red", "closed": "green", "": "running"}[decision]


def repo_status(repo: Repo, latest: str | None) -> Status:
    """Collect a repository's push, nightly, Renovate and template status."""
    status = Status(repo)
    try:
        if repo.default_branch is not None and repo.tip_oid:
            status.ci = ci_state(push_runs(repo))
            if repo.role == "template":
                status.nightly = nightly_state(repo.default_branch)
        else:
            status.ci = "none"
        argv = ["gh", "pr", "list", "-R", repo.slug, "--author", "app/renovate"]
        status.renovate = len(json.loads(out([*argv, "--json", "number,title"]) or "[]"))
        if repo.template_version is not None:
            status.template = template_state(repo.template_version, latest)
    except (CommandError, ValueError) as error:
        status.error = str(error)
    return status


def status(repos: list[Repo], *, strict: bool) -> int:
    """Report fleet status in order after concurrent repository queries."""
    argv = ["gh", "api", f"repos/{TEMPLATE}/tags", "--paginate", "--jq", ".[].name"]
    try:
        latest = newest(out(argv).split())
    except CommandError as error:
        print(f"fleet: template-core tags: {error}", file=sys.stderr)
        latest = None
    with ThreadPoolExecutor(max_workers=8) as executor:
        statuses = list(executor.map(lambda repo: repo_status(repo, latest), repos))
    width = max((len(r.slug) for r in repos), default=0)
    print(f"newest template-core: {latest or 'unknown'}")
    for found in statuses:
        print(found.line(width))
    return 1 if strict and (latest is None or any(s.bad for s in statuses)) else 0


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
    """List workflow files on a repository's default branch."""
    result = run(["gh", "api", f"repos/{repo.slug}/contents/.github/workflows"])
    if result.returncode != 0:
        if "HTTP 404" in result.stderr:
            return []
        msg = f"gh api .github/workflows: {result.stderr.strip()}"
        raise CommandError(msg)
    entries = json.loads(result.stdout)
    assert isinstance(entries, list)
    return sorted(str(e["path"]) for e in entries if e.get("type") == "file")


def repo_pins(repo: Repo) -> tuple[list[str], str]:
    """Collect a repository's pin findings without printing from a worker."""
    lines = []
    try:
        for path in workflows(repo):
            for number, uses in floating(contents(repo.slug, path) or ""):
                lines.append(f"{repo.slug}:{path}:{number}: uses {uses}")
    except CommandError as error:
        return lines, f"{repo.slug}: error: {error}"
    return lines, ""


def pins(repos: list[Repo]) -> int:
    """Check repositories concurrently, reporting in fleet order."""
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(repo_pins, repos))
    flagged = errors = 0
    for lines, error in results:
        for line in lines:
            print(line)
        flagged += len(lines)
        if error:
            print(error, file=sys.stderr)
            errors += 1
    if flagged or errors:
        return 1
    print(
        f"✓ every {' and '.join(OWNERS)} workflow call in the fleet is pinned to a vX.Y.Z or a SHA"
    )
    return 0


# --- clean ----------------------------------------------------------------------------------
#
# Other sessions work across ~/code at the same time, so clean is conservative: a branch goes only
# when its work is provably in the default branch: a PR with that head whose merge is in it, a
# merge commit, or every commit patch-equivalent to one there, with no intervening merges.
# a fresh branch with no commits of its own is never "merged". A worktree goes only when it is on
# such a branch, has no changes (untracked files included), nobody touched it for `--hours`, no
# process has its cwd in it and no devcontainer of it runs. A devcontainer goes only when its folder
# is gone and it is not running.


@dataclass(frozen=True)
class Worktree:
    path: str
    branch: str | None  # None when detached


@dataclass(frozen=True)
class Branch:
    name: str
    merged_by: str | None  # how its work is known to be in the default branch, or None
    unproven: str | None = None
    tip: str = ""

    @property
    def done(self) -> bool:
        return self.name not in PROTECTED and self.merged_by is not None


@dataclass(frozen=True)
class Container:
    id: str
    name: str
    folder: str
    project: str
    state: str


@dataclass
class Plan:
    """What clean removes, per checkout, what it leaves and why, and the orphaned devcontainers."""

    worktrees: dict[str, list[tuple[Worktree, Branch]]] = field(default_factory=dict)
    branches: dict[str, list[Branch]] = field(default_factory=dict)
    kept: list[str] = field(default_factory=list)
    containers: list[Container] = field(default_factory=list)
    volumes: list[str] = field(default_factory=list)
    environments: list[tuple[str, str]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        lists = [
            *self.worktrees.values(),
            *self.branches.values(),
            self.containers,
            self.volumes,
            self.environments,
        ]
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


def merged_by(
    *, tip: str, pr: int | None, ancestor: bool, first_parent: bool, cherry: list[str]
) -> str | None:
    """Return merge evidence, never treating a commit-less branch as merged."""
    if pr is not None:
        return f"PR #{pr} merged at {tip[:7]}"
    if ancestor and not first_parent:
        return "merged"
    if cherry and all(line.startswith("-") for line in cherry):
        return "every commit is in the default branch (squash or rebase)"
    return None


def plan_git(
    worktrees: list[Worktree], branches: list[Branch], busy: Callable[[str], str | None]
) -> tuple[list[tuple[Worktree, Branch]], list[Branch], list[str]]:
    """The worktrees and branches to remove, and why each other done one stays.

    ``busy(path)`` says why a worktree must stay (changes, recent, in use), or None. A removed
    worktree frees its branch, so that branch goes too.
    """
    done = {b.name: b for b in branches if b.done}
    removed = []
    kept = [
        f"branch {b.name}: {b.unproven}"
        for b in branches
        if not b.done and b.name not in PROTECTED and b.unproven
    ]
    for wt in worktrees[1:]:
        if wt.branch not in done:
            continue
        if why := busy(wt.path):
            kept.append(f"worktree {wt.path} ({wt.branch}): {why}")
        else:
            removed.append((wt, done[wt.branch]))
    freed = {wt.path for wt, _ in removed}
    checked_out = {wt.branch for wt in worktrees if wt.path not in freed}
    return removed, [b for b in done.values() if b.name not in checked_out], kept


def plan_docker(
    containers: list[Container], root: Path, exists: Callable[[Path], bool]
) -> tuple[list[Container], list[str]]:
    """The stopped devcontainers of folders under ``root`` that are gone; the running ones stay."""
    orphaned = [
        c for c in containers if Path(c.folder).is_relative_to(root) and not exists(Path(c.folder))
    ]
    kept = [
        f"container {c.name} ({c.folder} is gone): {c.state}"
        for c in orphaned
        if c.state == "running"
    ]
    return [c for c in orphaned if c.state != "running"], kept


def git(checkout: Path, *argv: str) -> str:
    return out(["git", "-C", str(checkout), *argv])


def remote_url(url: str) -> tuple[str | None, str]:
    """Return a GitHub identity and a credential-free description of a remote."""
    url_match = re.fullmatch(
        r"(https|ssh)://(?:(?:[A-Za-z0-9._~:-]|%[0-9A-Fa-f]{2})+@)?"
        r"([A-Za-z0-9._~-]+)(?::([0-9]+))?/([A-Za-z0-9._~/-]+)",
        url,
        re.IGNORECASE,
    )
    scp_match = re.fullmatch(r"(?:[A-Za-z0-9._~-]+@)?([A-Za-z0-9._~-]+):([A-Za-z0-9._~/-]+)", url)
    if url_match:
        scheme, host, port, path = url_match.groups()
    elif scp_match and "://" not in url:
        host, path = scp_match.groups()
        scheme, port = "ssh", None
    else:
        return (
            None,
            "an origin that is not a plain GitHub-style URL (see: git remote get-url origin)",
        )
    path = path.removeprefix("/").removesuffix("/")
    description = f"{host}/{path}"
    repo = re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?", path)
    if (
        host.lower() == "github.com"
        and repo
        and (
            (scheme.lower() == "https" and port in (None, "443"))
            or (scheme.lower() == "ssh" and port in (None, "22"))
        )
    ):
        return f"{repo[1]}/{repo[2]}", description
    return None, description


def origin(checkout: Path) -> tuple[str | None, str]:
    """Identify Git's effective first fetch URL."""
    effective = run(["git", "-C", str(checkout), "remote", "get-url", "origin"])
    if effective.returncode:
        return (
            None,
            (
                f"git remote get-url origin failed (exit {effective.returncode}; "
                "see: git remote get-url origin)"
            ),
        )
    return remote_url(effective.stdout.removesuffix("\n"))


@dataclass(frozen=True)
class MergedPR:
    number: int
    base: str
    merge_oid: str | None


def merged_prs(repo: Repo, *, recheck: bool = False) -> dict[str, dict[str, list[MergedPR]]]:
    """Index merged PRs by branch and head without discarding multiple matches."""
    argv = ["gh", "pr", "list", "-R", repo.slug, "--state", "merged", "--limit", "500"]
    try:
        prs = json.loads(
            out([*argv, "--json", "number,headRefName,headRefOid,mergeCommit,baseRefName"]) or "[]"
        )
    except CommandError as error:
        if recheck:
            raise
        print(f"{repo.slug}: merged PRs unknown ({error}): git evidence only", file=sys.stderr)
        return {}
    found: dict[str, dict[str, list[MergedPR]]] = {}
    for pr in prs:
        merge = pr["mergeCommit"]
        item = MergedPR(
            int(pr["number"]), str(pr["baseRefName"]), str(merge["oid"]) if merge else None
        )
        found.setdefault(str(pr["headRefName"]), {}).setdefault(str(pr["headRefOid"]), []).append(
            item
        )
    return found


def pr_evidence(
    checkout: Path, prs: list[MergedPR], default_branch: str
) -> tuple[int | None, str | None]:
    reasons = []
    for pr in prs:
        if pr.merge_oid is None:
            reason = "merge commit is missing"
        else:
            result = run(
                [
                    "git",
                    "-C",
                    str(checkout),
                    "merge-base",
                    "--is-ancestor",
                    pr.merge_oid,
                    f"refs/remotes/origin/{default_branch}",
                ]
            )
            if result.returncode == 0:
                return pr.number, None
            reason = (
                f"merge commit is not reachable from origin/{default_branch}"
                if result.returncode == 1
                else "merge commit cannot be checked"
            )
        reasons.append(f"PR #{pr.number} merged into {pr.base}: {reason}")
    return None, "; ".join(reasons) or None


def branches_of(
    checkout: Path, prs: dict[str, dict[str, list[MergedPR]]], default_branch: str
) -> list[Branch]:
    remote = f"refs/remotes/origin/{default_branch}"
    main_line = set(git(checkout, "rev-list", "--first-parent", remote).split())
    refs = git(checkout, "for-each-ref", "refs/heads", "--format=%(refname:short) %(objectname)")
    found = []
    for line in refs.splitlines():
        name, _, tip = line.partition(" ")
        if name in PROTECTED or name == default_branch:
            continue
        pr, reason = pr_evidence(checkout, prs.get(name, {}).get(tip, []), default_branch)
        ancestor = run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", tip, remote])
        merges = run(
            ["git", "-C", str(checkout), "rev-list", "--count", "--merges", f"{remote}..{tip}"]
        )
        how = merged_by(
            tip=tip,
            pr=pr,
            ancestor=ancestor.returncode == 0,
            first_parent=tip in main_line,
            cherry=(
                git(checkout, "cherry", remote, f"refs/heads/{name}").splitlines()
                if merges.returncode == 0 and merges.stdout.strip() == "0"
                else []
            ),
        )
        found.append(Branch(name, how, reason if how is None else None, tip))
    return found


def last_touched(path: str) -> float:
    """The newest of the worktree's directory, its git dir's HEAD and index, and its last commit."""
    times = [Path(path).stat().st_mtime]
    gitdir = git(Path(path), "rev-parse", "--absolute-git-dir").strip()
    times += [
        p.stat().st_mtime for p in (Path(gitdir) / "HEAD", Path(gitdir) / "index") if p.exists()
    ]
    committed = git(Path(path), "log", "-1", "--format=%ct").strip()
    return max([*times, float(committed or 0)])


def process_cwds() -> set[str] | None:
    """Every process's working directory (lsof), or None if it can't be read."""
    result = run(["lsof", "-a", "-d", "cwd", "-F", "n"])
    if result.returncode not in {0, 1} or not result.stdout:
        return None
    return {line[1:] for line in result.stdout.splitlines() if line.startswith("n")}


def busy_check(
    hours: float, cwds: set[str] | None, running: set[str], now: float
) -> Callable[[str], str | None]:
    """``busy(path)``: why a worktree must stay, or None."""

    def busy(path: str) -> str | None:
        try:
            touched = last_touched(path)
        except CommandError, OSError, ValueError:
            return "cannot read worktree git metadata or last activity"
        if path in running:
            return "its devcontainer is running"
        if cwds is None:
            return "can't tell whether a process is in it (lsof failed)"
        if any(cwd == path or cwd.startswith(path + "/") for cwd in cwds):
            return "a process is working in it"
        if now - touched < hours * 3600:
            return f"touched in the last {hours:g}h"
        status = run(["git", "--no-optional-locks", "-C", path, "status", "--porcelain"])
        return (
            "cannot read worktree status"
            if status.returncode != 0
            else "it has changes (or untracked files)"
            if status.stdout.strip()
            else None
        )

    return busy


def docker_containers() -> list[Container]:
    columns = [
        "{{.ID}}",
        "{{.Names}}",
        *(f'{{{{.Label "{label}"}}}}' for label in LABELS),
        "{{.State}}",
    ]
    argv = ["docker", "ps", "--all", "--filter", f"label={FOLDER_LABEL}"]
    lines = out([*argv, "--format", "\t".join(columns)]).splitlines()
    rows = (line.split("\t") for line in lines if line.strip())
    return [Container(*row) for row in rows if len(row) == len(columns)]


def fail_recheck(message: str) -> None:
    raise CommandError(message)


def plan_repository(
    group: tuple[str, list[Repo]],
    root: Path,
    found: Plan,
    busy: Callable[[str], str | None],
    *,
    recheck: bool,
) -> None:
    name, candidates = group
    checkout = root / name
    if not (checkout / ".git").exists():
        if recheck:
            fail_recheck(f"{name}: checkout missing")
        return
    slug, description = origin(checkout)
    repo = next((r for r in candidates if slug and slug.lower() == r.slug.lower()), None)
    if repo is None:
        if recheck:
            fail_recheck(f"{name}: origin changed or unreadable")
        expected = ", ".join(f"github.com/{r.slug}" for r in candidates)
        found.kept.append(f"{name}: expected {expected}, found {description}")
        return
    if not repo.default_branch:
        if recheck:
            fail_recheck(f"{repo.slug}: no default branch")
        found.kept.append(f"{repo.slug}: no default branch")
        return
    try:
        git(
            checkout,
            "fetch",
            "--prune",
            "--quiet",
            "--",
            "origin",
            f"+refs/heads/{repo.default_branch}:refs/remotes/origin/{repo.default_branch}",
        )
        worktrees = parse_worktrees(git(checkout, "worktree", "list", "--porcelain"))
        branches = branches_of(checkout, merged_prs(repo, recheck=recheck), repo.default_branch)
        removed, done, kept = plan_git(worktrees, branches, busy)
    except CommandError as error:
        if recheck:
            raise
        print(f"{repo.slug}: error: {error}", file=sys.stderr)
        return
    found.worktrees[repo.slug] = removed
    found.branches[repo.slug] = done
    found.kept += [f"{repo.slug}: {why}" for why in kept]


def checkout_note(project: str, sep: str, encoded: str) -> tuple[str, Path] | None:
    try:
        note = base64.b64decode(encoded, validate=True).decode().removesuffix("\n")
        path = Path(note)
        if (
            sep
            and note
            and path.is_absolute()
            and dev.valid_checkout_id(project)
            and dev.project_name_for(path) == project
        ):
            return note, path
    except ValueError:
        return None
    return None


def shared_environments(root: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """List eligible environments, keeping unknown notes and every project with a container."""
    volumes = out(["docker", "volume", "ls", "--quiet", "--filter", "name=^uv-shared$"]).split()
    if "uv-shared" not in volumes:
        return [], []
    projects = set(
        out(
            ["docker", "ps", "--all", "--format", '{{.Label "com.docker.compose.project"}}']
        ).splitlines()
    )
    script = (
        'for d in /uv/envs/*; do [ -d "$d" ] || continue; '
        'printf "%s\\t" "${d##*/}"; '
        'if [ -r "$d/checkout" ]; then base64 -w0 "$d/checkout"; fi; printf "\\n"; done'
    )
    try:
        image = dev.helper_image()
    except dev.DevError as error:
        raise CommandError(str(error)) from error
    listing = out(
        [
            "docker",
            "run",
            "--rm",
            "--mount",
            "source=uv-shared,target=/uv,readonly",
            image,
            "sh",
            "-c",
            script,
        ]
    )
    eligible, kept = [], []
    for line in listing.splitlines():
        project, sep, encoded = line.partition("\t")
        decoded = checkout_note(project, sep, encoded)
        if decoded is None:
            kept.append(
                f"shared environment {project}: missing, unreadable or invalid checkout note"
            )
            continue
        note, path = decoded
        try:
            if path != path.resolve():
                kept.append(f"shared environment {project}: invalid checkout note")
                continue
            if not path.is_relative_to(root) or path == root:
                continue
            path.stat()
        except FileNotFoundError:
            if project in projects:
                kept.append(f"shared environment {project}: container exists for missing checkout")
            else:
                eligible.append((project, note))
        except (OSError, RuntimeError) as error:
            kept.append(f"shared environment {project}: cannot check checkout: {error}")
    return eligible, kept


def plan(repos: list[Repo], root: Path, hours: float, *, recheck: bool = False) -> Plan:
    found = Plan()
    try:
        containers = docker_containers()
    except CommandError as error:
        if recheck:
            raise
        print(f"docker: {error}: containers skipped", file=sys.stderr)
        containers = []
    running = {c.folder for c in containers if c.state == "running"}
    cwds = process_cwds()
    if recheck and cwds is None:
        fail_recheck("cannot read process working directories")
    busy = busy_check(hours, cwds, running, time.time())
    groups: dict[str, list[Repo]] = {}
    for repo in repos:
        groups.setdefault(repo.name, []).append(repo)
    for name, candidates in groups.items():
        plan_repository((name, candidates), root, found, busy, recheck=recheck)
    try:
        found.environments, env_kept = shared_environments(root)
        found.kept += [f"docker: {why}" for why in env_kept]
    except CommandError as error:
        if recheck:
            raise
        print(f"docker: {error}: shared environments skipped", file=sys.stderr)
    found.containers, kept = plan_docker(containers, root, Path.exists)
    found.kept += [f"docker: {why}" for why in kept]
    orphaned = {c.id for c in found.containers}
    live = {c.project for c in containers if c.id not in orphaned}
    for project in (
        sorted({c.project for c in found.containers if c.project} - live) if not recheck else []
    ):
        argv = ["docker", "volume", "ls", "--quiet", "--filter", f"label={PROJECT_LABEL}={project}"]
        found.volumes += out(argv).split()
    return found


def report(found: Plan) -> list[str]:
    lines = []
    for name in sorted({*found.worktrees, *found.branches}):
        items = [
            f"  {name}: worktree {wt.path} ({wt.branch}: {b.merged_by})"
            for wt, b in found.worktrees[name]
        ]
        items += [f"  {name}: branch {b.name} ({b.merged_by})" for b in found.branches[name]]
        if items:
            lines += items
    if found.containers or found.volumes or found.environments:
        lines.append("docker")
        lines += [f"  container {c.name} ({c.folder} is gone)" for c in found.containers]
        lines += [f"  volume {v}" for v in found.volumes]
        lines += [
            f"  shared environment {project} ({path} is gone)"
            for project, path in found.environments
        ]
    return lines


def action(name: str, argv: list[str]) -> bool:
    result = run(argv)
    if result.returncode == 0:
        print(f"✓ {name}: {' '.join(argv)}")
        return True
    why = result.stderr.strip() or f"exit {result.returncode}"
    print(without_url_credentials(f"✗ {name}: {' '.join(argv)}: {why}"), file=sys.stderr)
    return False


def apply_branch(name: str, branch: Branch, branches: set[tuple[str, str]], checkout: Path) -> int:
    if (branch.name, branch.tip) not in branches:
        print(f"{name}: branch {branch.name} changed since it was listed")
        return 0
    try:
        tip = git(checkout, "rev-parse", "--verify", f"refs/heads/{branch.name}").strip()
        if tip != branch.tip:
            print(f"{name}: branch {branch.name} changed since it was listed")
            return 0
    except CommandError as error:
        print(f"{name}: branch {branch.name}: {error}", file=sys.stderr)
        return 1
    return int(not action(name, ["git", "-C", str(checkout), "branch", "-D", "--", branch.name]))


def apply_repository(name: str, found: Plan, root: Path, repos: list[Repo], hours: float) -> int:
    failed = 0
    if not found.worktrees[name] and not found.branches[name]:
        return 0
    checkout = root / name.split("/", 1)[1]
    try:
        current = plan([r for r in repos if r.slug == name], root, hours, recheck=True)
    except (CommandError, OSError, ValueError) as error:
        print(f"{name}: recheck failed: {error}", file=sys.stderr)
        return 1
    worktrees = {(wt.path, wt.branch, b.tip) for wt, b in current.worktrees.get(name, [])}
    branches = {(b.name, b.tip) for b in current.branches.get(name, [])}
    for wt, branch in found.worktrees[name]:
        if (wt.path, wt.branch, branch.tip) not in worktrees:
            print(f"{name}: worktree {wt.path} changed since it was listed")
        elif not action(name, ["git", "-C", str(checkout), "worktree", "remove", wt.path]):
            failed += 1
    for branch in found.branches[name]:
        failed += apply_branch(name, branch, branches, checkout)

    return failed


def apply_environments(environments: list[tuple[str, str]], root: Path) -> int:
    failed = 0
    for environment in environments:
        try:
            current, _ = shared_environments(root)
            if environment not in current:
                print(f"docker: shared environment {environment[0]} changed since it was listed")
                continue
            dev.remove_shared_environment(environment[0])
            print(f"✓ docker: shared environment {environment[0]} removed")
        except (CommandError, dev.DevError, OSError) as error:
            print(f"docker: shared environment recheck or removal failed: {error}", file=sys.stderr)
            failed += 1
    return failed


def apply(found: Plan, root: Path, repos: list[Repo], hours: float) -> int:
    failed = 0

    for name in sorted({*found.worktrees, *found.branches}):
        failed += apply_repository(name, found, root, repos, hours)
    containers_ok = True
    for container in found.containers:
        try:
            current, _ = plan_docker(docker_containers(), root, Path.exists)
        except CommandError as error:
            print(f"docker: recheck failed: {error}", file=sys.stderr)
            failed += 1
            containers_ok = False
            continue
        if container not in current:
            print(f"docker: container {container.name} changed since it was listed")
            containers_ok = False
        elif not action("docker", ["docker", "rm", container.id]):
            failed += 1
            containers_ok = False
    if containers_ok:
        for volume in found.volumes:
            if not action("docker", ["docker", "volume", "rm", volume]):
                failed += 1
    failed += apply_environments(found.environments, root)
    return 1 if failed else 0


def clean(repos: list[Repo], root: Path, *, apply_it: bool, hours: float) -> int:
    root = root.expanduser().resolve()
    found = plan(repos, root, hours)
    if found.kept:
        print("left alone:")
        print("\n".join(f"  {why}" for why in found.kept))
    if found.empty:
        print("nothing to clean")
        return 0
    print("removing:" if apply_it else "would remove (make fleet-clean-apply removes it):")
    print("\n".join(report(found)))
    return apply(found, root, repos, hours) if apply_it else 0


def main(argv: list[str]) -> int:
    """Dispatch the requested command, refusing private fleet output in CI."""
    parser = argparse.ArgumentParser(prog="tools/fleet.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    status_cmd = commands.add_parser("status", help="CI, Renovate and template version per repo")
    status_cmd.add_argument("--strict", action="store_true", help="exit 1 unless status is healthy")
    commands.add_parser("pins", help="own-repo workflow calls not pinned exactly")
    clean_cmd = commands.add_parser("clean", help="merged branches, worktrees, orphaned containers")
    clean_cmd.add_argument("--apply", action="store_true", help="remove them (default: report)")
    clean_cmd.add_argument("--root", type=Path, default=Path("~/code"), help="where checkouts are")
    clean_cmd.add_argument(
        "--hours", type=float, default=24, help="leave worktrees touched in the last HOURS"
    )
    args = parser.parse_args(argv)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(
            "fleet: status, pins and clean cannot run in GitHub Actions: "
            "public CI logs could expose private repository names",
            file=sys.stderr,
        )
        return 1
    try:
        accounts = fleet_discovery.discover(ROOT, OWNERS, TEMPLATE, on_template, out)
    except (CommandError, ValueError, OSError) as error:
        print(without_url_credentials(f"fleet: discovery failed: {error}"), file=sys.stderr)
        return 1
    for account in accounts:
        print(
            f"{account.owner}: read {account.read} repositories, "
            f"{len(account.repositories)} in fleet"
        )
    repos = sorted(
        (repo for account in accounts for repo in account.repositories),
        key=lambda r: (ROLES.index(r.role), r.owner.lower(), r.name.lower()),
    )
    if args.command == "clean":
        return clean(repos, args.root, apply_it=args.apply, hours=args.hours)
    if args.command == "status":
        return status(repos, strict=args.strict)
    return pins(repos)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
