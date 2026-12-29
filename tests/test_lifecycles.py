"""Lifecycles (spec R10, AC7; plan §9): each row of lifecycles.toml (and each layer's) is real.

Both ways: every row has its make targets, its skill (which drives exactly those targets through
make) and its tests, and the docs generated from the rows are fresh; every template skill belongs
to a row, and a generated repo has exactly the skills and doc rows of the lifecycles it has.
"""

import ast
import re
from pathlib import Path

import pytest
import yaml

from tests.conftest import Project, params
from tests.kit.gate import targets
from tests.kit.render import TEMPLATE
from tools import lifecycles
from tools.lifecycles import Lifecycle

ROWS = lifecycles.load()
ALL = params()
# Skills that live outside template-core, by home: L1 runs before a repo exists (OD-8).
EXTERNAL_SKILLS = {"cc-marketplace"}
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
ROW_IDS = [row.id for row in ROWS]
# What a skill may run: make targets, and git only to look.
LOOK_OR_MAKE = re.compile(r"Bash\((make [\w-]+(?::\*)?|git (?:status|diff):\*)\)")


def skill_dir(row: Lifecycle) -> Path:
    base = TEMPLATE / "template" if row.runs == "generated" else TEMPLATE
    return base / ".claude" / "skills" / row.skill


def frontmatter(path: Path) -> dict[str, object]:
    found = FRONTMATTER.match(path.read_text())
    assert found, f"{path}: no frontmatter"
    loaded = yaml.safe_load(found.group(1))
    assert isinstance(loaded, dict)
    return loaded


def template_targets() -> set[str]:
    """template-core's own documented targets (its Makefile and the shared bridge)."""
    text = (TEMPLATE / "Makefile").read_text() + (TEMPLATE / "make" / "bridge.mk").read_text()
    return set(re.findall(r"^([\w-]+):.*##", text, re.MULTILINE))


def test_the_lifecycles_include_l1_to_l12_and_ids_are_unique() -> None:
    assert len(set(ROW_IDS)) == len(ROW_IDS), ROW_IDS
    # L1-L12 are the spec's (R10); later numbers are reserved one at a time (L13 is the db layer's).
    assert set(range(1, 13)) <= {row.number for row in ROWS if row.kind == "L"}
    assert {row.number for row in ROWS if row.kind == "F"} == set(range(1, 10))  # #41's F1-F9


@pytest.mark.parametrize("row", ROWS, ids=ROW_IDS)
def test_a_row_is_complete(row: Lifecycle) -> None:
    """A target, a skill and a test each, unless it is a one-off checklist (L10)."""
    assert row.runs in lifecycles.RUNS, row.runs
    assert row.name, row.how
    assert row.verifies
    if row.one_off:
        assert not row.targets, "a one-off has a checklist only"
        assert not row.skill
        assert not row.tests
        return
    assert row.targets
    assert row.skill
    assert row.tests
    assert bool(row.repos) == (row.runs == "tools")
    assert not row.when or row.runs == "generated"
    assert set(row.ask) <= set(row.targets)


@pytest.mark.parametrize("row", [r for r in ROWS if r.runs == "template"], ids=str)
def test_a_template_row_names_template_cores_targets(row: Lifecycle) -> None:
    missing = set(row.targets) - template_targets()
    assert not missing, f"{row.id}: no `make {sorted(missing)}` in template-core"


@pytest.mark.parametrize("row", ROWS, ids=ROW_IDS)
def test_each_test_exists(row: Lifecycle) -> None:
    for node in row.tests:
        path, _, name = node.partition("::")
        tree = ast.parse((TEMPLATE / path).read_text())
        defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        assert name in defined, f"{row.id}: {node} does not exist"


@pytest.mark.parametrize("row", [r for r in ROWS if r.skill and r.runs != "tools"], ids=str)
def test_the_skill_drives_the_rows_targets_through_make(row: Lifecycle) -> None:
    """Skills wrap targets and never re-implement them: each target is allowed and named."""
    home, _, name = row.skill.rpartition(":")
    if home:
        assert home in EXTERNAL_SKILLS, row.skill
        return
    path = skill_dir(row) / "SKILL.md"
    assert path.is_file(), f"{row.id}: no {path.relative_to(TEMPLATE)}"
    meta = frontmatter(path)
    assert meta["name"] == name
    assert meta.get("description")
    assert isinstance(meta.get("user-invocable"), bool)
    assert isinstance(meta.get("disable-model-invocation"), bool)
    allowed = meta.get("allowed-tools") or []
    assert isinstance(allowed, list)
    body = path.read_text()
    for target in row.targets:
        approved = f"Bash(make {target}:*)" in allowed or f"Bash(make {target})" in allowed
        if target in row.ask:  # acts on GitHub as the user: they approve each run
            assert not approved, f"{name}: pre-approves `make {target}`, which must ask"
        else:
            assert approved, f"{name}: may not run `make {target}`"
        assert f"make {target}" in body, f"{name}: never says `make {target}`"
    assert row.id in body, f"{name}: never names {row.id}"
    # Besides make, a skill may only look: git status and git diff.
    other = [tool for tool in allowed if not LOOK_OR_MAKE.fullmatch(tool)]
    assert not other, f"{name}: runs tools other than make: {other}"


@pytest.mark.parametrize("runs", ["template", "generated"])
def test_every_template_skill_belongs_to_a_lifecycle(runs: str) -> None:
    base = TEMPLATE / "template" if runs == "generated" else TEMPLATE
    named = {r.skill for r in ROWS if r.runs == runs and r.skill and ":" not in r.skill}
    found = {
        p.name
        for pattern in ("template-*", "fleet-*")
        for p in (base / ".claude" / "skills").glob(pattern)
    }
    assert found == named


def test_the_lifecycle_docs_are_fresh() -> None:
    """README.md's table and the generated repos' doc are `make dogfood`'s output."""
    rows = lifecycles.load()
    readme = lifecycles.README.read_text()
    assert readme == lifecycles.readme_with_table(readme, rows), "run `make dogfood`"
    doc = lifecycles.GENERATED_DOC.read_text()
    assert doc == lifecycles.generated_doc(rows), "run `make dogfood`"


def rendered_rows(project: Project) -> set[str]:
    doc = (project.path / "docs" / "template" / "lifecycles.md").read_text()
    return set(re.findall(r"^\| ([LF]\d+[a-z]?) \|", doc, re.MULTILINE))


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_a_generated_repo_has_its_lifecycles_targets_and_skills(project: Project) -> None:
    """Each lifecycle in the repo's doc has its targets and skill; no other template skill ships."""
    listed = rendered_rows(project)
    rows = [row for row in ROWS if row.id in listed]
    assert all(row.runs == "generated" for row in rows)
    assert {"L1", "L3", "L4", "L9b", "L9d", "L12"} <= listed  # the core's, in every repo
    assert ("L2" in listed) == project.app
    have = targets(project.path)
    for row in rows:
        missing = set(row.targets) - have
        assert not missing, f"{row.id}: no `make {sorted(missing)}`"
    skills = {p.name for p in (project.path / ".claude" / "skills").glob("template-*")}
    assert skills == {row.skill for row in rows if ":" not in row.skill}
