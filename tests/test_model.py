"""The entity model (tools/model): whole, exhaustive, resolvable, and its export current."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from tools.model.__main__ import OUT, types
from tools.model.abstract import Entity, Status, rules_of
from tools.model.catalog import Profile, Selection, StackChoice
from tools.model.data import build
from tools.model.layers import Stack
from tools.model.model import TemplateModel
from tools.model.resolve import resolve

MODEL = build()


def test_the_model_is_whole() -> None:
    assert isinstance(MODEL, TemplateModel)
    assert {s.id for s in MODEL.stacks} >= {"python", "web"}


def test_every_supported_or_new_setup_resolves_without_problems() -> None:
    for profile in MODEL.profiles:
        manifest = resolve(MODEL, profile)
        assert manifest.problems == (), (profile.id, manifest.problems)


def test_a_setup_resolves_to_its_layers_bindings_and_runtime() -> None:
    full = next(p for p in MODEL.profiles if p.id == "full-stack-db")
    m = resolve(MODEL, full)
    assert m.layers == ("core", "python", "web", "db")  # db implied by the chosen backend
    assert set(m.capability_bindings) == {"python.rest", "python.mcp", "python.cli", "web.web-app"}
    assert set(m.workloads) == {"python.api", "web.static"}  # api derived from rest and mcp
    assert "python/contracts/openapi.json" in {p.path for p in m.paths}


def test_a_library_gets_its_real_files_with_their_ownership() -> None:
    library = next(p for p in MODEL.profiles if p.id == "library")
    paths = {p.path: (p.ownership, p.owner) for p in resolve(MODEL, library).paths}
    assert paths["python/pyproject.toml"] == ("owned", "python")
    assert paths["python/CHANGELOG.md"] == ("seeded", "python.library")
    assert paths[".github/workflows/release.yml"] == ("owned", "python.wheel")
    assert "python/Dockerfile" not in paths  # an app's, not a library's


def test_a_choice_the_stack_cannot_make_is_a_problem() -> None:
    bad = Profile(
        id="bad",
        title="bad",
        summary="x",
        purpose="x",
        differs="x",
        selection=Selection(
            stacks={
                "web": StackChoice(kind="web.app", providers={"rest": "python-rest"}),
            },
        ),
    )
    assert resolve(MODEL, bad).problems == ("web: rest uses python's rest, not selected",)


def test_a_worker_without_a_queue_is_a_problem() -> None:
    bad = Profile(
        id="bad",
        title="bad",
        summary="x",
        purpose="x",
        differs="x",
        selection=Selection(
            stacks={"python": StackChoice(kind="python.app", workloads=("worker",))}
        ),
    )
    assert resolve(MODEL, bad).problems == (
        "workload python.worker chosen but none of ['python.queue', 'python.schedule'] selected",
    )


def test_an_undeclared_interface_makes_the_model_refuse() -> None:
    web = next(s for s in MODEL.stacks if s.id == "web")
    not_consumed = {k: v for k, v in web.not_consumed.items() if k != "queue"}
    stacks = tuple(
        Stack.model_validate({**s.model_dump(), "not_consumed": not_consumed})
        if s.id == "web"
        else s
        for s in MODEL.stacks
    )
    with pytest.raises(ValidationError, match="web: consume queue is undeclared"):
        TemplateModel.model_validate({**dict(MODEL), "stacks": stacks})


def test_every_type_has_rules_and_planned_members_are_marked() -> None:
    for t in types():
        assert t["rules"], t["type"]
    assert all(e.status in Status for _, e in MODEL.entities())
    assert len(rules_of(Entity)) == 2


def test_the_export_is_current() -> None:
    """`make model` writes these; a change to the model without re-exporting fails here."""
    committed = json.loads(Path(OUT / "model.json").read_text())
    assert committed == MODEL.model_dump(mode="json"), "run `make model`"


def test_the_export_is_the_same_in_every_process() -> None:
    """Sets dump in hash order, which PYTHONHASHSEED varies per process: the export must not."""
    dump = (
        "import json; from tools.model.data import build; "
        "print(json.dumps(build().model_dump(mode='json')))"
    )

    def export(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        root = Path(__file__).resolve().parents[1]
        return subprocess.run(
            [sys.executable, "-c", dump],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert len({export(seed) for seed in ("0", "1", "2", "3")}) == 1
