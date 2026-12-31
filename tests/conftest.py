"""Fixtures shared by the template tests: every tier combination, rendered once per run.

`make test` (the local gate) runs only the `all` combination: `params()` marks every other one
`matrix`, which it deselects (D153). `make test-full` takes them all. CI's gate runs those
tools/select_tests.py chooses for the commit, the six of the PR set or all of them (D156).
"""

import hashlib
import os
import shutil
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest
from _pytest.mark import ParameterSet

from tests.kit.combinations import COLLECTED, COMBINATION, DESELECTED, RENDERED, Combinations
from tests.kit.gate import SHARED_DIR
from tests.kit.github_job import in_github_job
from tests.kit.render import TEMPLATE, TemplateRepo, git, render
from tests.kit.tiers import Combo, combos, questions
from tools import select_tests

COMBOS = combos()
CHOSEN = "TEMPLATE_TESTS_COMBINATIONS"  # `pr` or `all`: the controller's choice, for its workers
OTHER_PART = pytest.StashKey[bool]()  # a test that another of CI's jobs runs
DEFAULT_ANSWERS = {
    name: spec.get("default")
    for name, spec in questions().items()
    if "{{" not in str(spec.get("default", ""))  # a Jinja default depends on other answers
}


@dataclass(frozen=True)
class Project:
    """A rendered combination: where it is and what it was asked."""

    path: Path
    combo: Combo

    def answer(self, name: str) -> object:
        return self.combo.answers.get(name, DEFAULT_ANSWERS.get(name))

    @property
    def python(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "python" in stacks

    @property
    def db(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "db" in stacks

    @property
    def app_db(self) -> bool:
        """A python app on the db stack: SQLAlchemy, Alembic and hello's repository."""
        return self.app and self.db

    @property
    def ansible(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "ansible" in stacks

    @property
    def ansible_project(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "ansible-project" in stacks

    @property
    def publishes(self) -> list[str]:
        """Where a collection's releases go: a job each in `ansible-publish.yml`."""
        places = ("github", "galaxy", "openartifact")
        return [to for to in places if self.ansible and self.answer(f"publish_{to}_ansible")]

    @property
    def deploy(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "deploy" in stacks

    @property
    def web(self) -> bool:
        stacks = self.answer("stacks")
        return isinstance(stacks, list) and "web" in stacks

    @property
    def app(self) -> bool:
        return self.python and self.answer("kind") == "app"

    @property
    def library(self) -> bool:
        return self.python and self.answer("kind") == "library"

    @property
    def interfaces(self) -> set[str]:
        value = self.answer("interfaces")
        return set(value) if self.app and isinstance(value, list) else set()

    @property
    def features(self) -> set[str]:
        value = self.answer("features")
        return set(value) if self.python and isinstance(value, list) else set()

    @property
    def docs(self) -> bool:
        has_docs = self.combo.answers.get("has_docs")
        return self.python and (self.library if has_docs is None else bool(has_docs))

    @property
    def example(self) -> bool:
        return self.app and self.answer("python_example") is not False

    @property
    def platforms(self) -> list[str]:
        """What `.github/workflows/image.yml` builds: empty unless an app publishes its image."""
        value = self.answer("image_platforms")
        publishes = self.app and self.answer("publish_image") is not False
        return [str(p) for p in value] if publishes and isinstance(value, list) else []

    @property
    def package(self) -> str:
        return str(self.combo.answers.get("package_name", "demo_proj"))


def group_name(combo: Combo) -> str:
    """The combination's xdist group: its id with `(python,web)` for `[python,web]`.

    xdist 3.9.0 ignores a group whose name holds a `]`, without a word
    (https://github.com/pytest-dev/pytest-xdist/issues/1463). When a release fixes that,
    tests/test_gate.py's test of it fails and says to use the id itself.
    """
    return combo.id.replace("[", "(").replace("]", ")")


# What the shared action sets in every job. Tools act on CI; without UV_LOCKED `uv sync` would
# update a stale lock, unseen.
JOB = {"CI": "true", "UV_LOCKED": "1"}


def marks(combo: Combo) -> list[pytest.MarkDecorator]:
    """Grouped so one xdist worker renders each; `matrix` on all but the one `make test` runs."""
    group = pytest.mark.xdist_group(group_name(combo))
    return [group] if "all" in combo.tiers else [group, pytest.mark.matrix]


def params(*, full_lint: bool = False) -> list[ParameterSet]:
    """One pytest param per combination."""
    return [
        pytest.param(combo, id=combo.id, marks=marks(combo))
        for combo in COMBOS
        if combo.full_lint or not full_lint
    ]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--not-the-gate", metavar="WHAT", help="what this run is, if not CI's gate")
    parser.addoption(
        "--combinations",
        choices=["selected", "all"],
        help="run every combination, or those tools/select_tests.py chooses for this commit",
    )
    parser.addoption(
        "--part",
        type=int,
        choices=range(1, select_tests.PARTS + 1),
        help=f"run one of {select_tests.PARTS} equal shares of the tests, as each CI job does",
    )


def share[T](part: int | None, everything: Sequence[T]) -> Sequence[T]:
    """Every PARTS-th, from this part's first: together the parts have each exactly once."""
    return everything if part is None else everything[part - 1 :: select_tests.PARTS]


def pytest_itemcollected(item: pytest.Item) -> None:
    """Before anything can skip the test."""
    combo = getattr(item, "callspec", None) and item.callspec.params.get("project")
    if isinstance(combo, Combo):
        item.user_properties.append((COMBINATION, combo.id))


def shared_or_unusable_names(files: set[PurePosixPath]) -> list[str]:
    """The files pytest can't give a module name of their own: part of the path is no identifier, a
    directory is no package, or a package has the module's name (`a.py`, `a/__init__.py`)."""
    names = Counter(f.parent if f.name == "__init__.py" else f.with_suffix("") for f in files)
    return sorted(
        str(f)
        for f in files
        if not all(part.isidentifier() for part in f.with_suffix("").parts)
        or any(folder / "__init__.py" not in files for folder in f.parents if folder.name)
        or names[f.with_suffix("")] > 1
    )


def pytest_configure(config: pytest.Config) -> None:
    """A directory every worker of this run shares (their environment is the controller's), and the
    record of the combinations it runs, which fails CI's gate if any is left out."""
    if hasattr(config, "workerinput"):
        return
    # D161: with `--import-mode=importlib`, of two test files with one module name the second's
    # tests are lost without a word. Here, not in a test, which such a pair could hide.
    found = [p for root in config.getini("testpaths") for p in (TEMPLATE / root).rglob("*.py")]
    if bad := shared_or_unusable_names({PurePosixPath(p.relative_to(TEMPLATE)) for p in found}):
        msg = f"no module name of their own, so tests could be lost (D161): {', '.join(bad)}"
        raise pytest.UsageError(msg)
    os.environ[SHARED_DIR] = tempfile.mkdtemp(prefix="template-core-run-")
    config.add_cleanup(lambda: shutil.rmtree(os.environ.pop(SHARED_DIR), ignore_errors=True))
    choice, in_job = config.getoption("--combinations"), in_github_job()
    if in_job and any(os.environ.get(name) != value for name, value in JOB.items()):
        msg = f"a GitHub job must set {JOB}: did the action that starts the container change?"
        raise pytest.UsageError(msg)
    gate = in_job and not config.getoption("--not-the-gate")
    # CI's gate must run what was chosen for the commit, whatever its command line says.
    wanted = "all"
    if choice != "all" and (choice or gate) and not select_tests.ci_plan().everything:
        wanted = "pr"
    os.environ[CHOSEN] = wanted if choice else "all"  # without a choice, nothing is left out here
    part = config.getoption("--part")
    plugin = Combinations(
        COMBOS,
        share(part, chosen_combos()),
        gate=gate,
        record=in_job,
        part=f"{part} of {select_tests.PARTS}" if part else "",
    )
    config.pluginmanager.register(plugin, DESELECTED)


def chosen_combos() -> list[Combo]:
    """Those of this run's choice, in the order the parts share them out."""
    return [combo for combo in COMBOS if os.environ[CHOSEN] == "all" or "pr" in combo.tiers]


def outside_the_choice(item: pytest.Item) -> bool:
    if item.stash.get(OTHER_PART, False):
        return True
    left_out = {combo.id for combo in COMBOS if "pr" not in combo.tiers}
    combination = dict(item.user_properties).get(COMBINATION)
    return os.environ[CHOSEN] != "all" and combination in left_out


def leave_to_the_other_parts(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark what isn't in this run's `--part`. A combination's tests stay together: one worker
    renders it for all of them. The parts agree without a word, because each sorts the same tests;
    the digest of those, in the record, is how CI's last job knows that they were (tools/ci_ran.py).
    """
    part = config.getoption("--part")
    if part is None:
        return
    single = sorted(i.nodeid for i in items if COMBINATION not in dict(i.user_properties))
    combinations = [combo.id for combo in chosen_combos()]
    mine = {*share(part, single), *share(part, combinations)}
    for item in items:
        unit = dict(item.user_properties).get(COMBINATION, item.nodeid)
        item.stash[OTHER_PART] = unit not in mine
    digest = hashlib.sha256("\n".join([*single, *combinations]).encode()).hexdigest()[:16]
    plugin = config.pluginmanager.get_plugin(DESELECTED)
    if isinstance(plugin, Combinations):
        plugin.collected.add(digest)
    else:  # an xdist worker
        getattr(config, "workeroutput", {})[COLLECTED] = [digest]


@pytest.hookimpl(tryfirst=True)  # before `-k` or `-m` leaves any out, and xdist adds to the ids
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    leave_to_the_other_parts(config, items)
    dropped = [item for item in items if outside_the_choice(item)]
    config.hook.pytest_deselected(items=dropped)
    items[:] = [item for item in items if item not in dropped]


def pytest_deselected(items: Sequence[pytest.Item]) -> None:
    """Name the tests of this run that something but the policy left out, which fails a run in CI.
    Not of this run: an end-to-end test in the gate, or any other test in `make e2e`."""
    for item in items:
        config = item.config
        gate = not config.getoption("--not-the-gate")
        if (item.get_closest_marker("e2e") is None) is not gate or outside_the_choice(item):
            continue
        plugin = config.pluginmanager.get_plugin(DESELECTED)
        if isinstance(plugin, Combinations):
            plugin.deselected.add(item.nodeid)
        else:  # an xdist worker: sent to the controller when it ends
            getattr(config, "workeroutput", {}).setdefault(DESELECTED, []).append(item.nodeid)


@pytest.fixture(scope="session")
def renders(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return {}


@pytest.fixture
def project(
    request: pytest.FixtureRequest,
    renders: dict[str, Path],
    tmp_path_factory: pytest.TempPathFactory,
) -> Project:
    """The combination ``request.param``, rendered on first use and shared after: read-only."""
    combo: Combo = request.param
    if combo.id not in renders:
        out = render(tmp_path_factory.mktemp("combo") / "demo-proj", combo.answers)
        git(out, "init", "--quiet")
        git(out, "add", "-A")
        renders[combo.id] = out
        request.node.user_properties.append((RENDERED, True))
    return Project(renders[combo.id], combo)


@pytest.fixture(scope="session")
def released(tmp_path_factory: pytest.TempPathFactory) -> TemplateRepo:
    """This template's working tree as a git repo, tagged v1.0.0: where update tests start."""
    return TemplateRepo.snapshot(tmp_path_factory.mktemp("template") / "template-core")


@pytest.fixture
def template_repo(released: TemplateRepo, tmp_path: Path) -> TemplateRepo:
    """A copy of ``released`` this test may release new versions of."""
    return released.clone(tmp_path / "template-core")


__all__ = ["TEMPLATE", "Project"]
