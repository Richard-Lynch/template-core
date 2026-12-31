"""Triage template friction (lifecycle L15): open `friction` issues on template-core, grouped.

Usage: `make friction-triage` or `make friction-triage-json`, on the host (through `gh`).
Each issue comes from `make friction` in a generated repo (devkit-core's `dk friction`):
its `## Paths` section
names the owned or seeded paths involved. Issues are grouped by layer (a path's top directory if it
is a stack, else core), then by path, with how many reports (the issue plus its comments, one per
repo that hit it) and its age, so one fix can close every report of the same cause.
"""

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from tools.fleet_discovery import TEMPLATE

STACKS = ("python", "db", "web", "infra", "ansible", "ansible-project", "deploy")
SECTION = re.compile(r"^## Paths\s*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
FIELDS = "number,title,body,comments,createdAt,url"


@dataclass(frozen=True)
class Report:
    """One open friction issue."""

    number: int
    title: str
    url: str
    paths: tuple[str, ...]
    reports: int
    age_days: int

    @property
    def layer(self) -> str:
        top = self.paths[0].split("/", 1)[0] if self.paths else ""
        return top if top in STACKS else "core"


def paths(body: str) -> tuple[str, ...]:
    """The paths in an issue body's `## Paths` section (bullets and backticks stripped)."""
    found = SECTION.search(body or "")
    if found is None:
        return ()
    lines = (line.strip().lstrip("-* ").strip("`").strip() for line in found.group(1).splitlines())
    return tuple(line for line in lines if line and not line.startswith("<"))


def parse(issue: dict[str, object], now: datetime) -> Report:
    created = datetime.fromisoformat(str(issue["createdAt"]))
    comments = issue.get("comments") or []
    assert isinstance(comments, list)
    return Report(
        number=int(str(issue["number"])),
        title=str(issue["title"]),
        url=str(issue["url"]),
        paths=paths(str(issue.get("body") or "")),
        reports=1 + len(comments),
        age_days=(now - created).days,
    )


def fetch() -> list[dict[str, object]]:
    argv = ["gh", "issue", "list", "-R", TEMPLATE, "--label", "friction", "--state", "open"]
    argv += ["--limit", "200", "--json", FIELDS]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        sys.exit(f"triage: gh issue list: {result.stderr.strip()}")
    return json.loads(result.stdout or "[]")


def grouped(reports: list[Report]) -> dict[str, dict[str, list[Report]]]:
    """Layer -> path -> reports (an issue without paths goes under "(no path)")."""
    groups: dict[str, dict[str, list[Report]]] = defaultdict(lambda: defaultdict(list))
    for report in reports:
        for path in report.paths or ("(no path)",):
            groups[report.layer][path].append(report)
    return groups


def render(reports: list[Report]) -> str:
    if not reports:
        return "no open friction issues"
    lines = [f"{len(reports)} open friction issues, by layer and path:"]
    for layer, by_path in sorted(grouped(reports).items()):
        lines.append(f"\n{layer}")
        for path, found in sorted(by_path.items(), key=lambda kv: -sum(r.reports for r in kv[1])):
            lines.append(f"  {path}")
            lines += [
                f"    #{r.number} ({r.reports} reports, {r.age_days}d) {r.title}"
                for r in sorted(found, key=lambda r: -r.reports)
            ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="make friction-triage", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--json", action="store_true", help="the grouped reports as JSON")
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    reports = [parse(issue, now) for issue in fetch()]
    if args.json:
        data = {
            layer: {path: [r.number for r in found] for path, found in by_path.items()}
            for layer, by_path in grouped(reports).items()
        }
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(render(reports))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
