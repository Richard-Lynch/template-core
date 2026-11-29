"""Classify the diff since the last tag for the release job (stdlib only).

Prints one of: none | template-update-only | pin-bump-only | shipped-surface
and exits 0 when the class may be auto-tagged (pin-bump-only), 1 for shipped-surface
(needs a manual/explicit release), 2 for template-update-only / none (refuse to tag).

Rules (JSON, --rules): {
  "template_owned": [globs]  # files the template writes into this repo (+ .copier-answers.yml)
  "shipped":        [globs]  # what consumers receive
  "pin_files":      [globs]  # homes of pins
  "pin_line":       regex    # every +/- line in a pin file must match this (or be a renovate comment)
}
Order: template-owned paths are claimed first (a tool repo's own ci.yml is template-owned even when
.github/workflows/** is shipped), then pin-only hunks, then shipped globs.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import PurePosixPath


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout


def matches(path: str, globs: list[str]) -> bool:
    return any(PurePosixPath(path).full_match(g) for g in globs)


def changed_lines(base: str) -> dict[str, list[str]]:
    """path -> added/removed lines (rename = both paths)."""
    out: dict[str, list[str]] = {}
    path = None
    for line in git(
        "diff", "--unified=0", "--no-color", "--no-renames", f"{base}..HEAD"
    ).splitlines():
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[1]
            out.setdefault(path, [])
        elif line.startswith(("+++", "---")):
            continue
        elif path and line[:1] in "+-":
            out[path].append(line[1:])
    return out


def classify(diff: dict[str, list[str]], rules: dict) -> str:
    pin_line = re.compile(rules["pin_line"])
    kinds = set()
    for path, lines in diff.items():
        if matches(path, rules["template_owned"]):
            kinds.add("template")
        elif (
            matches(path, rules["pin_files"])
            and lines
            and all(pin_line.search(x) for x in lines)
        ):
            kinds.add("pin")
        elif matches(path, rules["shipped"]):
            kinds.add("shipped")
        else:
            kinds.add(
                "other"
            )  # docs, tests, repo-only files: never release on their own
    if "shipped" in kinds:
        return "shipped-surface"
    if "pin" in kinds:
        return "pin-bump-only"
    if "template" in kinds:
        return "template-update-only"
    return "none"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules", required=True)
    ap.add_argument("--base", help="defaults to the last v* tag")
    a = ap.parse_args()
    rules = json.loads(open(a.rules).read())
    base = a.base or git("describe", "--tags", "--abbrev=0", "--match", "v*").strip()
    verdict = classify(changed_lines(base), rules)
    print(verdict)
    return {"pin-bump-only": 0, "shipped-surface": 1}.get(verdict, 2)


if __name__ == "__main__":
    sys.exit(main())
