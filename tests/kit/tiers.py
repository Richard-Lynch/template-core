"""The test tiers, generated from each layer's `layer.toml` axes and its copier questions (S8).

- **single:** one axis at a time away from the defaults;
- **all-but-one:** everything on, then one flag or choice turned off at a time;
- **pairwise:** a greedy covering array: every pair of axis values two questions can take together;
- **all:** everything on;
- **pr:** the fixed set every PR runs (`PR_SET` in tools/select_tests.py, D152).

A combination is the answers a render gets. Questions a combination doesn't ask (copier's `when`)
are dropped and combinations that come out equal are merged, so each is rendered once. Answers a
question's validator refuses are never generated. A new layer joins by declaring its axes.

Choosing them means checking every valid combination, so the result is kept in `combos.json`, which
`make dogfood` writes: test processes read it (`combos()`), and only tests/test_tiers.py searches
again (`generate()`), to fail when the file is out of date.
"""

import functools
import itertools
import json
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

from tests.kit.render import DEFAULTS, TEMPLATE
from tools.select_tests import ALL_ON, PR_SET

COMBOS_FILE = Path(__file__).with_name("combos.json")
TIERS = ("default", "single", "all-but-one", "pairwise", "all", "pr")
# copier renders with these filters (regex_search among them); they ship with copier, a dev
# dependency, and are copier's own set, not a `_jinja_extensions` (D23).
COPIER_FILTERS = "jinja2_ansible_filters.AnsibleCoreFiltersExtension"

type Value = str | bool | tuple[str, ...]
# One value per factor: a flag's on/off, or a question's value.
type Assignment = dict["Factor", str | bool]


@dataclass(frozen=True)
class Factor:
    """One thing the tiers vary: a choice/bool question, or one flag of a multiselect."""

    question: str
    flag: str | None = None
    values: tuple[str | bool, ...] = (True, False)

    @property
    def name(self) -> str:
        return f"{self.question}.{self.flag}" if self.flag else self.question


@dataclass
class Combo:
    """One combination of answers and the tiers that use it."""

    id: str
    answers: dict[str, object]
    tiers: set[str] = field(default_factory=set)

    @property
    def full_lint(self) -> bool:
        """Pairwise rows get the fast checks only (S8)."""
        return bool(self.tiers - {"pairwise"})


# The long name checks that the template's code stays formatted for any package name.
LONG = Combo(
    "long-package-name", {"package_name": "a_quite_long_package_name_for_wrapping"}, {"single"}
)


def layers() -> dict[str, dict[str, object]]:
    found = {}
    for path in sorted((TEMPLATE / "template").glob("*/layer.toml")):
        declared = tomllib.loads(path.read_text())
        found[str(declared["name"])] = declared
    return found


def questions() -> dict[str, dict[str, object]]:
    """Every copier question in render order (core, then each layer), constants included."""
    files = [TEMPLATE / "template" / "copier.core.yml"]
    files += sorted((TEMPLATE / "template").glob("*/copier.*.yml"))
    merged: dict[str, dict[str, object]] = {}
    for path in files:
        merged |= {k: v for k, v in yaml.safe_load(path.read_text()).items() if isinstance(v, dict)}
    return merged


def as_value(value: object) -> Value:
    assert isinstance(value, (str, bool)), value
    return value


class Model:
    """The questions as the tiers see them: which are asked, their defaults, their validators."""

    def __init__(self) -> None:
        self.questions = questions()
        self.layers = layers()
        self.env = Environment(undefined=StrictUndefined, autoescape=False)  # ruff: ignore[jinja2-autoescape-false] renders answers, not HTML
        self.env.add_extension(COPIER_FILTERS)
        # The search renders the same few expressions thousands of times: compile each once.
        self.template = functools.cache(self.env.from_string)
        stack_flags = tuple(self.layers)
        self.factors = [Factor("stacks", name) for name in stack_flags]
        for layer in self.layers.values():
            axes = layer.get("axes", {})
            assert isinstance(axes, dict)
            for question, values in axes.items():
                assert isinstance(values, list)
                if self.questions[question].get("multiselect"):
                    self.factors += [Factor(question, str(flag)) for flag in values]
                else:
                    self.factors.append(Factor(question, None, tuple(values)))
        self.axis_questions = list(dict.fromkeys(f.question for f in self.factors))

    def render(self, text: object, context: dict[str, object]) -> object:
        if not isinstance(text, str) or "{" not in text:
            return text
        return self.template(text).render(**context)

    def cast(self, spec: dict[str, object], value: object) -> object:
        if spec.get("type") == "bool" and isinstance(value, str):
            return value.strip() == "True"
        return value

    def effective(self, assignment: Assignment) -> dict[str, Value | None] | None:
        """Each axis question's answer (None: not asked); None if a validator refuses."""
        context: dict[str, object] = dict(DEFAULTS)
        result: dict[str, Value | None] = {}
        for name, spec in self.questions.items():
            if name in context:
                continue
            asked = self.cast({"type": "bool"}, self.render(spec.get("when", True), context))
            value = self.cast(spec, self.render(spec.get("default"), context))
            if asked and name in self.axis_questions:
                value = self.assign(name, spec, value, assignment)
            context[name] = value
            if not asked or name not in self.axis_questions:
                if name in self.axis_questions:
                    result[name] = None
                continue
            if spec.get("validator") and str(self.render(spec["validator"], context)).strip():
                return None
            result[name] = tuple(map(str, value)) if isinstance(value, list) else as_value(value)
        return result

    def assign(
        self, name: str, spec: dict[str, object], default: object, assignment: Assignment
    ) -> object:
        if spec.get("multiselect"):
            chosen = set(default) if isinstance(default, list) else set()
            for factor, on in assignment.items():
                if factor.question == name and factor.flag:
                    (chosen.add if on else chosen.discard)(factor.flag)
            choices = spec.get("choices")
            listed = choices.values() if isinstance(choices, dict) else choices
            order = (
                [str(c) for c in listed] if isinstance(listed, (list, type({}.values()))) else []
            )
            order += sorted(chosen - set(order))
            return [choice for choice in order if choice in chosen]
        for factor, value in assignment.items():
            if factor.question == name:
                return value
        return default

    def effective_of(self, answers: dict[str, object]) -> dict[str, Value | None]:
        """A combination's answers in effective form again (unasked questions are None)."""
        return {
            q: (tuple(map(str, v)) if isinstance(v, list) else as_value(v))
            if (v := answers.get(q)) is not None
            else None
            for q in self.axis_questions
        }

    def default_of(self, factor: Factor, base: dict[str, Value | None]) -> object:
        value = base.get(factor.question)
        if factor.flag is not None:
            return isinstance(value, tuple) and factor.flag in value
        return value

    def fullest(self) -> Assignment:
        return {
            f: (True if f.flag or f.values == (True, False) else f.values[0]) for f in self.factors
        }

    def assignment(self, answers: Mapping[str, object]) -> Assignment:
        """``answers`` (a PR_SET entry) as what each factor of their questions is set to."""
        found: Assignment = {}
        for question, value in answers.items():
            factors = [f for f in self.factors if f.question == question]
            assert factors, f"no layer.toml has the axis {question}"
            for factor in factors:
                if factor.flag is None:
                    assert isinstance(value, (str, bool)), value
                    found[factor] = value
                else:
                    assert isinstance(value, list), value
                    found[factor] = factor.flag in value
        return found

    def pr_set(self) -> list[Assignment]:
        return [
            self.fullest() if name == ALL_ON else self.assignment(answers)
            for name, answers in PR_SET.items()
        ]

    def offs(self, factor: Factor) -> list[str | bool]:
        return [False] if factor.flag or factor.values == (True, False) else list(factor.values[1:])


def label(answers: dict[str, Value | None], base: dict[str, Value | None]) -> str:
    def show(value: Value | None) -> str:
        if isinstance(value, tuple):
            return "[" + ",".join(value) + "]"
        return str(value).lower()

    diff = [f"{k}={show(v)}" for k, v in answers.items() if v is not None and v != base.get(k)]
    return " ".join(diff) or "default"


def pairs(answers: dict[str, Value | None], factors: list[Factor]) -> set[tuple[str, str]]:
    """Every pair of (factor = value) this combination exercises (asked questions only)."""
    held = []
    for factor in factors:
        value = answers.get(factor.question)
        if value is None or len(factor.values) == 1:  # an axis of one value makes no choice
            continue
        on = factor.flag in value if isinstance(value, tuple) else value
        held.append(f"{factor.name}={on if factor.flag else value}")
    return set(itertools.combinations(sorted(held), 2))


@functools.cache
def reachable() -> tuple[Model, list[tuple[Assignment, dict[str, Value | None]]]]:
    """The model and every valid combination of axis values (the pairwise search space)."""
    model = Model()
    space = [
        dict(zip(model.factors, values, strict=True))
        for values in itertools.product(*[f.values for f in model.factors])
    ]
    return model, [(a, e) for a in space if (e := model.effective(a)) is not None]


def covering(
    model: Model, candidates: list[tuple[Assignment, dict[str, Value | None]]]
) -> Iterator[Assignment]:
    """Pairwise: greedily pick from every valid combination until each reachable pair is covered."""
    uncovered = set().union(*(pairs(e, model.factors) for _, e in candidates))
    while uncovered:
        assignment, best = max(
            candidates, key=lambda c: len(pairs(c[1], model.factors) & uncovered)
        )
        uncovered -= pairs(best, model.factors)
        yield assignment


@functools.cache
def generate() -> list[Combo]:
    """Choose the combinations: the whole search. Tests that render them read `combos()`."""
    model, candidates = reachable()
    combos: dict[tuple[tuple[str, object], ...], Combo] = {}
    base = model.effective({})
    assert base is not None, "the defaults must be valid"

    def add(assignment: Assignment, tier: str) -> None:
        answers = model.effective(assignment)
        if answers is None:
            return
        key = tuple(sorted(answers.items(), key=lambda kv: kv[0]))
        if key not in combos:
            data: dict[str, object] = {
                k: list(v) if isinstance(v, tuple) else v
                for k, v in answers.items()
                if v is not None
            }
            combos[key] = Combo(label(answers, base), data)
        combos[key].tiers.add(tier)

    add({}, "default")
    for factor in model.factors:
        for value in factor.values if factor.flag is None else (True, False):
            if value != model.default_of(factor, base):
                add({factor: value}, "single")
    fullest = model.fullest()
    add(fullest, "all")
    for factor in model.factors:
        for off in model.offs(factor):
            add({**fullest, factor: off}, "all-but-one")
    covers = [(assignment, "pairwise") for assignment in covering(model, candidates)]
    for assignment, tier in [*covers, *((wanted, "pr") for wanted in model.pr_set())]:
        add(assignment, tier)
    return [*combos.values(), LONG]


def dumps() -> str:
    """What `combos.json` should hold: the generated combinations, in order."""
    rows = [{"id": c.id, "answers": c.answers, "tiers": sorted(c.tiers)} for c in generate()]
    return json.dumps(rows, indent=2) + "\n"


def combos() -> list[Combo]:
    """The chosen combinations, read from `combos.json` without searching for them again."""
    rows = json.loads(COMBOS_FILE.read_text())
    return [Combo(row["id"], row["answers"], set(row["tiers"])) for row in rows]
