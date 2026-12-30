"""The tiers (tests/kit/tiers.py): generated from layer.toml and the copier questions (S8)."""

import re
import subprocess
import sys

import pytest

from tests.kit.render import TEMPLATE
from tests.kit.tiers import COMBOS_FILE, combos, dumps, pairs, reachable

# Collects the whole suite as a test process does, then prints how often it searched.
COLLECT = """
import pytest
from tests.kit import tiers
code = pytest.main(["--collect-only", "-q", "-n", "0", "--not-the-gate=nested"])
print(f"exit={int(code)} searches={tiers.reachable.cache_info().misses}")
"""


def test_the_combinations_are_what_the_search_chooses() -> None:
    """combos.json is up to date, and its pairwise tier covers every reachable pair.

    One test, because it is the only one that searches: split in two, two xdist workers would.
    """
    assert COMBOS_FILE.read_text() == dumps(), "run `make dogfood`"
    model, candidates = reachable()
    wanted = set().union(*(pairs(e, model.factors) for _, e in candidates))
    covered: set[tuple[str, str]] = set()
    for combo in combos():
        answers = model.effective_of(combo.answers)
        covered |= pairs(answers, model.factors)
    assert wanted <= covered


def test_collecting_the_suite_does_not_search() -> None:
    """A run that doesn't select the test above never pays for the search."""
    done = subprocess.run(
        [sys.executable, "-c", COLLECT], cwd=TEMPLATE, capture_output=True, text=True, check=False
    )
    assert done.stdout.splitlines()[-1:] == ["exit=0 searches=0"], done.stdout + done.stderr


def test_no_other_module_searches() -> None:
    """The rest of the suite reads `combos()`: a second caller could search again in its worker."""
    callers = [
        path.name
        for path in (TEMPLATE / "tests").glob("*.py")
        if path.name != "test_tiers.py"
        and re.search(r"\b(generate|reachable|dumps)\(\)", path.read_text())
    ]
    assert not callers, "read tests.kit.tiers.combos() instead"


def test_every_tier_is_generated_once_per_combination() -> None:
    chosen = combos()
    assert len({c.id for c in chosen}) == len(chosen), "each combination is rendered once"
    tiers = set().union(*(c.tiers for c in chosen))
    assert tiers == {"default", "single", "all-but-one", "pairwise", "all", "pr"}
    assert sum(1 for c in chosen if "all" in c.tiers) == 1
    # 46 since an app's two image answers (D206): each axis is a row or two of every tier but `pr`.
    # 51 since the ansible-project stack (D221), which is such an axis.
    assert len(chosen) <= 51, "the fast suite renders every combination"


def test_single_changes_one_axis_from_the_defaults() -> None:
    singles = [c for c in combos() if "single" in c.tiers]
    assert any(c.answers.get("kind") == "library" for c in singles)
    assert any(c.answers.get("stacks") == [] for c in singles)
    assert any(c.answers.get("python_example") is False for c in singles)


@pytest.mark.parametrize("stack", ["db", "deploy", "web"])
def test_a_stack_without_python_is_rendered_and_fully_linted(stack: str) -> None:
    """A stack without python (Postgres or a web app for a repo of another stack) is rendered and
    gets the full lint."""
    without = []
    for combo in combos():
        stacks = combo.answers.get("stacks")
        if isinstance(stacks, list) and stack in stacks and "python" not in stacks:
            without.append(combo)
    assert any(c.full_lint for c in without)


def test_answers_a_validator_refuses_are_never_generated() -> None:
    for combo in combos():
        interfaces = combo.answers.get("interfaces")
        assert interfaces is None or (
            isinstance(interfaces, list) and {"rest", "mcp"} & set(interfaces)
        )
