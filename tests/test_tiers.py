"""The tiers (tests/kit/tiers.py): generated from layer.toml and the copier questions (S8)."""

import pytest

from tests.kit.tiers import generate, pairs, reachable


def test_every_tier_is_generated_once_per_combination() -> None:
    combos = generate()
    assert len({c.id for c in combos}) == len(combos), "each combination is rendered once"
    tiers = set().union(*(c.tiers for c in combos))
    assert tiers == {"default", "single", "all-but-one", "pairwise", "all"}
    assert sum(1 for c in combos if "all" in c.tiers) == 1
    assert len(combos) <= 40, "the fast suite renders every combination"


def test_single_changes_one_axis_from_the_defaults() -> None:
    singles = [c for c in generate() if "single" in c.tiers]
    assert any(c.answers.get("kind") == "library" for c in singles)
    assert any(c.answers.get("stacks") == [] for c in singles)
    assert any(c.answers.get("python_example") is False for c in singles)


@pytest.mark.parametrize("stack", ["ansible", "db", "deploy", "web"])
def test_a_stack_without_python_is_rendered_and_fully_linted(stack: str) -> None:
    """A stack without python (Postgres or a web app for a repo of another stack) is rendered and
    gets the full lint."""
    without = []
    for combo in generate():
        stacks = combo.answers.get("stacks")
        if isinstance(stacks, list) and stack in stacks and "python" not in stacks:
            without.append(combo)
    assert any(c.full_lint for c in without)


def test_answers_a_validator_refuses_are_never_generated() -> None:
    for combo in generate():
        interfaces = combo.answers.get("interfaces")
        assert interfaces is None or (
            isinstance(interfaces, list) and {"rest", "mcp"} & set(interfaces)
        )


def test_pairwise_covers_every_reachable_pair() -> None:
    model, candidates = reachable()
    wanted = set().union(*(pairs(e, model.factors) for _, e in candidates))
    covered: set[tuple[str, str]] = set()
    for combo in generate():
        answers = model.effective_of(combo.answers)
        covered |= pairs(answers, model.factors)
    assert wanted <= covered
