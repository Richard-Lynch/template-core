"""Fixtures shared by the template tests: every tier combination, rendered once per session."""

from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.kit.render import TEMPLATE, TemplateRepo, git, render
from tests.kit.tiers import Combo, generate, questions

# The long name checks that the template's code stays formatted for any package name.
LONG = Combo("long-package-name", {"package_name": "a_quite_long_package_name_for_wrapping"})
LONG.tiers.add("single")
COMBOS = [*generate(), LONG]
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
    def package(self) -> str:
        return str(self.combo.answers.get("package_name", "demo_proj"))


def params(*, full_lint: bool = False) -> list[object]:
    """One pytest param per combination, grouped so one xdist worker renders each."""
    return [
        pytest.param(combo, id=combo.id, marks=pytest.mark.xdist_group(combo.id))
        for combo in COMBOS
        if combo.full_lint or not full_lint
    ]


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
