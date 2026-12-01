"""Release template-core (lifecycle L8): tag a green main as vX.Y.Z and push the tag.

Usage: `make release VERSION=vX.Y.Z [ARGS=--dry-run]`, on the host (it pushes as you and asks
`gh` about CI). It refuses unless:

- the checkout is on `main`, clean, and at `origin/main`;
- the last CI run on that commit passed;
- VERSION is a plain `vX.Y.Z` newer than the last tag;
- the bump is big enough: a file removed from `template/` since the last tag (copier deletes it in
  every repo) needs a major;
- something a generated repo receives changed (`template/` or `copier.yml`).

Renovate then opens a copier PR in every generated repo, and each repo's CI decides. Every
`friction` issue closed since the last tag is commented with the version, so the repos that
reported it know to update (L15).
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
# What generated repos receive: a release with none of it changed has nothing to deliver.
SHIPPED = ("template/", "copier.yml")
REPO = "Richard-Lynch/template-core"
SHOWN = 3  # removed files named in a refusal


class ReleaseError(Exception):
    """A precondition failed: nothing was tagged."""


def git(*argv: str) -> str:
    result = subprocess.run(["git", *argv], cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        msg = f"git {' '.join(argv)}: {result.stderr.strip()}"
        raise ReleaseError(msg)
    return result.stdout.strip()


def parse(tag: str) -> tuple[int, int, int]:
    found = VERSION.fullmatch(tag)
    if found is None:
        msg = f"{tag!r} is not vX.Y.Z"
        raise ReleaseError(msg)
    major, minor, patch = (int(part) for part in found.groups())
    return major, minor, patch


def last_tag() -> str | None:
    tags = [t for t in git("tag", "--list", "v*").split() if VERSION.fullmatch(t)]
    return max(tags, key=parse) if tags else None


def changes(since: str | None) -> list[tuple[str, str]]:
    """(status, path) for each shipped path changed since ``since`` (everything if no tag)."""
    if since is None:
        return [("A", path) for path in git("ls-files", *SHIPPED).splitlines()]
    diff = git("diff", "--name-status", "--no-renames", f"{since}..HEAD", "--", *SHIPPED)
    return [(line[0], line.split("\t", 1)[1]) for line in diff.splitlines()]


def check_bump(version: str, previous: str | None, changed: list[tuple[str, str]]) -> None:
    """``version`` is newer than ``previous`` and big enough for ``changed``."""
    if not changed:
        msg = f"nothing a generated repo receives changed since {previous}: no release"
        raise ReleaseError(msg)
    if previous is None:
        return
    new, old = parse(version), parse(previous)
    if new <= old:
        msg = f"{version} is not newer than {previous}"
        raise ReleaseError(msg)
    removed = [path for status, path in changed if status == "D" and path.startswith("template/")]
    if removed and new[0] == old[0]:
        more = removed[SHOWN:]
        shown = ", ".join(removed[:SHOWN]) + (f" and {len(more)} more" if more else "")
        msg = f"a removed template file needs a major (copier deletes it everywhere): {shown}"
        raise ReleaseError(msg)


def check_main() -> str:
    """On a clean main at origin/main; the commit."""
    if (branch := git("branch", "--show-current")) != "main":
        msg = f"on {branch or 'a detached HEAD'}, not main"
        raise ReleaseError(msg)
    if git("status", "--porcelain"):
        msg = "the tree is not clean"
        raise ReleaseError(msg)
    git("fetch", "--quiet", "--tags", "origin", "main")
    head = git("rev-parse", "HEAD")
    if head != git("rev-parse", "origin/main"):
        msg = "main is not at origin/main: pull or push first"
        raise ReleaseError(msg)
    return head


def check_ci(commit: str) -> None:
    """The last CI run on ``commit`` passed."""
    argv = ["gh", "run", "list", "--commit", commit, "--json", "conclusion,name,status"]
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        msg = f"gh run list: {result.stderr.strip()}"
        raise ReleaseError(msg)
    runs = json.loads(result.stdout or "[]")
    if not runs:
        msg = f"no CI run on {commit[:12]} yet"
        raise ReleaseError(msg)
    failed = [r["name"] for r in runs if r["status"] != "completed" or r["conclusion"] != "success"]
    if failed:
        msg = f"CI on {commit[:12]} is not green: {failed}"
        raise ReleaseError(msg)


def gh(*argv: str) -> str:
    result = subprocess.run(["gh", *argv], cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        msg = f"gh {' '.join(argv[:2])}: {result.stderr.strip()}"
        raise ReleaseError(msg)
    return result.stdout


def fixed_friction(previous: str | None) -> list[str]:
    """The `friction` issues closed since ``previous`` was tagged (L15): this release fixes them."""
    if previous is None:
        return []
    since = datetime.fromisoformat(git("log", "-1", "--format=%cI", previous))
    fields = ["--label", "friction", "--state", "closed", "--json", "number,closedAt"]
    closed = json.loads(gh("issue", "list", "--repo", REPO, *fields, "--limit", "200") or "[]")
    return [str(i["number"]) for i in closed if datetime.fromisoformat(i["closedAt"]) > since]


def release(version: str, *, dry_run: bool) -> None:
    parse(version)
    commit = check_main()
    check_ci(commit)
    previous = last_tag()
    changed = changes(previous)
    check_bump(version, previous, changed)
    print(f"release {version} at {commit[:12]} (since {previous}: {len(changed)} shipped changes)")
    for status, path in changed:
        print(f"  {status} {path}")
    if dry_run:
        print("dry run: nothing tagged")
        return
    git("tag", "--annotate", version, "--message", f"template-core {version}")
    git("push", "--quiet", "origin", f"refs/tags/{version}")
    print(f"pushed {version}: Renovate opens a copier PR in every generated repo")
    for number in fixed_friction(previous):
        body = f"Fixed in template-core {version}: take it with `make update` (or its Renovate PR)."
        gh("issue", "comment", number, "--repo", REPO, "--body", body)
        print(f"commented on friction #{number}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="make release", description=__doc__.splitlines()[0])
    parser.add_argument("version", help="vX.Y.Z")
    parser.add_argument("--dry-run", action="store_true", help="check and list; tag nothing")
    args = parser.parse_args(argv)
    try:
        release(args.version, dry_run=args.dry_run)
    except ReleaseError as error:
        print(f"release: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
