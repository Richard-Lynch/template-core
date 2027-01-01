"""What a PR has to run, worked out from the files it changes (D152).

Usage: `make test-plan` or `make test-plan-json`, on the host or in the devcontainer. The
script itself also takes the changed paths instead of a base (both names of a renamed file).

CI uses the same answer (D156), worked out from the commit it tests: `--ci`, where a run started by
the nightly schedule or by hand is a full one. Each end-to-end job asks which of its own tests to
run (`--ci --among "<tests>"`), `make check` which combinations (tests/conftest.py), and the last
job checks that they ran (tools/ci_ran.py).

Lint, types, the fast tests and every combination of the fixed PR set run on every PR. This selects
the end-to-end tests by what the change can affect. When that is unclear, or the changed file is
rendered in every repo, the answer is everything: all the combinations of tests/kit/tiers.py and all
the end-to-end tests.

What a file under template/ affects is derived, not listed: copier.yml's `_exclude` says which
stacks a path needs, and tests/test_e2e.py says which stacks each end-to-end test renders. RULES
covers the rest of the repo; tests/test_select_tests.py fails on a path, layer or end-to-end test
that nothing here classifies.

Standard library only, so a CI job can run it before any devcontainer exists.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
E2E = "tests/test_e2e.py"
FULL_RUNS = ("schedule", "workflow_dispatch")  # the GitHub events that run everything
# The jobs that share the fast tests in CI: the gate has part 1, ci.yml's `tests-<n>` the others.
PARTS = 4

# The fixed PR set (D152), the same on every PR: each combination's answers on top of the defaults.
# `make dogfood` puts them in tests/kit/combos.json as the `pr` tier.
# A combination joins it with a reason, such as a bug only the full run found. ALL_ON is the `all`
# tier of tests/kit/tiers.py, which works out its answers: every layer, every option on.
ALL_ON = "all"
OUTSIDE = "every one outside the PR set"
PR_SET: dict[str, dict[str, object]] = {
    "default": {},
    ALL_ON: {},
    "library": {"kind": "library"},
    "db": {"stacks": ["db"]},
    "web": {"stacks": ["web"]},
    "core": {"stacks": []},
}

type Runs = Literal["everything", "template", "no e2e"]


@dataclass(frozen=True)
class Rule:
    """What a change to paths matching ``pattern`` (a glob, or a directory ending in /) adds."""

    pattern: str
    runs: Runs
    why: str

    def matches(self, path: str) -> bool:
        if self.pattern.endswith("/"):
            return path.startswith(self.pattern)
        return fnmatchcase(path, self.pattern)


SELECTION = "decides which tests run"
ENVIRONMENT = "the environment or entrypoint every test runs in"
CODE = "this repo's own code and tests: end-to-end tests never use it"
CONFIG = "this repo's own config: lint and the fast tests cover it"
DOCS = "this repo's docs: end-to-end tests never read them"

# The first match wins; a path nothing matches runs everything.
RULES = (
    Rule("copier.yml", "everything", SELECTION),
    Rule("template/*copier.yml", "everything", SELECTION),
    Rule("template/*copier.*.yml", "everything", SELECTION),
    Rule("template/*layer.toml", "everything", SELECTION),
    Rule("tools/select_tests.py", "everything", SELECTION),
    Rule("tools/ci_ran.py", "everything", SELECTION),
    Rule("tools/full_run.py", "everything", SELECTION),
    Rule("tests/test_select_tests.py", "everything", SELECTION),
    Rule("tests/test_e2e*", "everything", SELECTION),
    Rule("tests/kit/", "everything", SELECTION),
    Rule("tests/conftest.py", "everything", SELECTION),
    Rule("tests/__init__.py", "everything", SELECTION),
    Rule("template/", "template", ""),
    Rule(".devcontainer/", "everything", ENVIRONMENT),
    Rule(".gitattributes", "everything", ENVIRONMENT),
    Rule(".github/workflows/", "everything", ENVIRONMENT),
    Rule(".python-version", "everything", ENVIRONMENT),
    Rule("Makefile", "everything", ENVIRONMENT),
    Rule("compose.yaml", "everything", ENVIRONMENT),
    Rule("make/", "everything", ENVIRONMENT),
    Rule("pyproject.toml", "everything", ENVIRONMENT),
    Rule("tools/dev.py", "everything", ENVIRONMENT),
    Rule("uv.lock", "everything", ENVIRONMENT),
    Rule("tests/test_*.py", "no e2e", CODE),
    Rule("tools/", "no e2e", CODE),
    Rule("lifecycles.toml", "no e2e", CODE),
    Rule(".editorconfig", "no e2e", CONFIG),
    Rule(".githooks/", "no e2e", CONFIG),
    Rule(".github/", "no e2e", CONFIG),
    Rule(".gitignore", "no e2e", CONFIG),
    Rule(".hadolint.yaml", "no e2e", CONFIG),
    Rule(".pre-commit-config.yaml", "no e2e", CONFIG),
    Rule(".prekignore", "no e2e", CONFIG),
    Rule("_typos.toml", "no e2e", CONFIG),
    Rule("renovate.json5", "no e2e", CONFIG),
    Rule("sgconfig.yml", "no e2e", CONFIG),
    Rule("typos.base.toml", "no e2e", CONFIG),
    Rule("zizmor.yml", "no e2e", CONFIG),
    Rule(".claude/", "no e2e", DOCS),
    Rule("AGENTS.md", "no e2e", DOCS),
    Rule("CHANGELOG.md", "no e2e", DOCS),
    Rule("CLAUDE.md", "no e2e", DOCS),
    Rule("DECISIONS.md", "no e2e", DOCS),
    Rule("README.md", "no e2e", DOCS),
    Rule("changelog.d/", "no e2e", DOCS),
    Rule("docs/", "no e2e", DOCS),
)

# copier.yml's `_exclude` lines, such as "{% if 'web' not in stacks %}/web{% endif %}". Each stack
# named so drops the path when it is off, whatever other `or` conditions there are. A line with an
# `and` may keep the path, so gates() leaves it out.
GATE = re.compile(
    r"""^\s*- "\{% if (?P<when>[^%]*) %\}/(?P<path>.+)\{% endif %\}"$""", re.MULTILINE
)
STACK_OFF = re.compile(r"'([\w-]+)' not in stacks")


@dataclass
class Plan:
    """What to run, what that leaves out, and why."""

    everything: bool = False
    e2e: list[str] = field(default_factory=list)
    skipped_e2e: list[str] = field(default_factory=list)
    reasons: list[tuple[str, str]] = field(default_factory=list)  # (changed path or "", why)

    def json(self) -> str:
        """One line, so it fits a GitHub Actions output."""
        outside = "none" if self.everything else OUTSIDE
        return json.dumps(
            {
                "everything": self.everything,
                "combinations": list(PR_SET),
                "e2e": self.e2e,
                "skipped": {"combinations": outside, "e2e": self.skipped_e2e},
                "reasons": [{"path": path, "why": why} for path, why in self.reasons],
            }
        )

    def text(self) -> str:
        def names(items: list[str]) -> str:
            return ", ".join(items) or "none"

        if self.everything:
            lines = [
                "Run everything: every combination and every end-to-end test. Skipped: nothing."
            ]
        else:
            lines = [
                f"Run combinations: {names(list(PR_SET))} (the PR set, on every PR)",
                f"Run end-to-end tests: {names(self.e2e)}",
                f"Skipped combinations: {OUTSIDE}",
                f"Skipped end-to-end tests: {names(self.skipped_e2e)}",
            ]
        lines += ["Lint, types and the other fast tests always run.", "Why:"]
        grouped: defaultdict[str, list[str]] = defaultdict(list)
        for path, why in self.reasons:
            grouped[why].append(path)
        for why, paths in grouped.items():
            lines += [f"- {why}", *(f"    {path}" for path in paths if path)]
        return "\n".join(lines)


def default_stacks() -> set[str]:
    """The `stacks` question's default (template/copier.core.yml)."""
    text = (ROOT / "template" / "copier.core.yml").read_text()
    found = re.search(r"^stacks:\n(?:[ ].*\n)*?  default: \[([\w, ]*)\]", text, re.MULTILINE)
    if found is None:
        msg = "template/copier.core.yml: no default for `stacks`"
        raise ValueError(msg)
    return set(re.findall(r"\w+", found.group(1)))


def e2e_stacks() -> dict[str, list[set[str]]]:
    """The stacks of each project an end-to-end test renders, by the test's pytest node id.

    Read from the file's syntax tree: its ANSWERS, and each test's `workspace` parameters.
    """
    tree = ast.parse((ROOT / E2E).read_text())
    answers: dict[str, dict[str, list[str]]] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and ast.unparse(node.target) == "ANSWERS" and node.value:
            answers = ast.literal_eval(node.value)
    default = default_stacks()
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
            continue
        kinds = [
            kind
            for call in node.decorator_list
            if isinstance(call, ast.Call)
            and ast.unparse(call.func) == "pytest.mark.parametrize"
            and ast.literal_eval(call.args[0]) == "workspace"
            for kind in ast.literal_eval(call.args[1])
        ]
        if not kinds:
            msg = f"{E2E}::{node.name} names no `workspace`, so what it covers is unknown"
            raise ValueError(msg)
        found[f"{E2E}::{node.name}"] = [set(answers[k].get("stacks", default)) for k in kinds]
    if not found:
        msg = f"{E2E}: no tests found"
        raise ValueError(msg)
    return found


def gates() -> list[tuple[str, set[str]]]:
    """Each rendered path copier.yml drops when a stack is off, with the stacks it needs."""
    return [
        (gate["path"], set(STACK_OFF.findall(gate["when"])))
        for gate in GATE.finditer((ROOT / "copier.yml").read_text())
        if " and " not in gate["when"]
    ]


def needs(path: str, gated: list[tuple[str, set[str]]]) -> set[str]:
    """The stacks a repo must have for ``path`` (under template/) to be rendered, if any."""
    rendered = path.removeprefix("template/").removesuffix(".jinja")
    found: set[str] = set()
    for prefix, stacks in gated:
        if rendered == prefix or rendered.startswith(f"{prefix}/"):
            found |= stacks
    return found


def classify(path: str) -> Rule | None:
    """The rule for ``path``; None if nothing knows it, or it isn't a plain path from the root."""
    if ".." in PurePosixPath(path).parts:
        return None
    return next((rule for rule in RULES if rule.matches(path)), None)


def everything(reasons: list[tuple[str, str]]) -> Plan:
    try:
        tests = list(e2e_stacks())
    except Exception:  # ruff: ignore[blind-except] this Python can't read it, say: its tests by name
        text = (ROOT / E2E).read_text() if (ROOT / E2E).is_file() else ""
        found = re.findall(r"^def (test_\w+)", text, re.MULTILINE)
        tests = [f"{E2E}::{name}" for name in found] or [E2E]  # none at all: CI's last job fails
    return Plan(everything=True, e2e=tests, reasons=reasons)


def select(paths: Iterable[str]) -> Plan:
    """What a change to ``paths`` has to run."""
    changed = sorted(set(paths))
    if not changed:
        return everything([("", "no changed files found, so what changed is unknown")])
    tests, gated = e2e_stacks(), gates()
    chosen: set[str] = set()
    reasons: list[tuple[str, str]] = []
    wide: list[tuple[str, str]] = []  # the reasons to run everything
    for path in changed:
        rule = classify(path)
        if rule is None:
            wide.append((path, "no rule knows this path"))
        elif rule.runs == "everything":
            wide.append((path, rule.why))
        elif rule.runs == "template":
            needed = needs(path, gated)
            hit = {name for name, made in tests.items() if any(needed <= s for s in made)}
            label = " + ".join(sorted(needed))
            if not needed:
                wide.append((path, "rendered in every repo, so in every combination"))
            elif hit:
                chosen |= hit
                reasons.append((path, f"rendered only in repos with {label}"))
            else:
                wide.append((path, f"no end-to-end test covers {label}"))
        else:
            reasons.append((path, rule.why))
    if wide:
        return everything(wide)
    return Plan(
        e2e=[name for name in tests if name in chosen],
        skipped_e2e=[name for name in tests if name not in chosen],
        reasons=reasons,
    )


def git(*args: str) -> str:
    argv = ["git", *args]
    return subprocess.run(argv, cwd=ROOT, check=True, capture_output=True, text=True).stdout


def changed_since(base: str) -> list[str]:
    """Every path that differs between the working tree and where it left ``base``.

    Uncommitted and untracked files count; a renamed file counts under both its names.
    """
    commit = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    fork = git("merge-base", commit, "HEAD").strip()
    listed = git("diff", "--name-only", "--no-renames", "-z", fork)
    listed += git("ls-files", "--others", "--exclude-standard", "-z")
    return [path for path in listed.split("\0") if path]


def worked_out(changed: Callable[[], Iterable[str]]) -> Plan:
    """The plan for the paths ``changed`` finds; everything if it, or the selection, fails."""
    try:
        return select(changed())
    except Exception as exc:  # ruff: ignore[blind-except] any failure means the answer is unknown: run everything
        detail = str(getattr(exc, "stderr", None) or exc).strip()
        return everything([("", f"the changes could not be worked out: {detail}")])


def changed_by_head() -> list[str]:
    """Every path the commit under test changes, compared with its first parent.

    In CI that is all of a PR (GitHub's merge commit, whose first parent is the branch it merges
    into) and all of a merge to main: that is one squashed commit, the only kind main's ruleset lets
    in (.github/rulesets/main.json), so a push never holds an earlier commit this would miss. Files
    not committed don't count, so every job gets the same answer.
    """
    listed = git("diff", "--name-only", "--no-renames", "-z", "HEAD^", "HEAD")
    return [path for path in listed.split("\0") if path]


def ci_plan() -> Plan:
    """What CI has to run on the commit it tests."""
    event = os.environ.get("GITHUB_EVENT_NAME")
    if event in FULL_RUNS:
        return everything([("", f"a full run ({event})")])
    return worked_out(changed_by_head)


def among(plan: Plan, tests: list[str]) -> list[str]:
    """Those of ``tests`` to run: all but the ones the plan names as skipped."""
    return [test for test in tests if test not in plan.skipped_e2e]


def main(argv: list[str] | None = None) -> None:
    """Print the plan: for a person, or with --json for CI (then the explanation is on stderr)."""
    parser = argparse.ArgumentParser(description="What a PR has to run, from the files it changes.")
    parser.add_argument("paths", nargs="*", help="the changed paths, from the repo's root")
    parser.add_argument("--base", help="compare the working tree with where it left this ref")
    parser.add_argument("--ci", action="store_true", help="the commit CI tests (D156)")
    parser.add_argument("--json", action="store_true", help="one line of JSON on stdout")
    parser.add_argument(
        "--among", metavar="TESTS", help="only which of these to run, on one line; `none` for none"
    )
    args = parser.parse_args(argv)
    if (args.base is not None) + bool(args.paths) + args.ci > 1:
        parser.error("give the changed paths, --base or --ci, not two of them")
    if args.ci:
        plan = ci_plan()
    else:
        plan = worked_out(lambda: args.paths if args.base is None else changed_since(args.base))
    if args.among is not None:
        tests = args.among.split()
        chosen = " ".join(among(plan, tests)) or "none"
        print(plan.text(), file=sys.stderr)
        print(f"Of this job's tests ({', '.join(tests)}), run: {chosen}", file=sys.stderr)
        print(chosen)
    elif args.json:
        print(plan.text(), file=sys.stderr)
        print(plan.json())
    else:
        print(plan.text())


if __name__ == "__main__":
    main()
