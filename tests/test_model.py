"""The entity model (tools/model): whole, exhaustive, resolvable, and its export current."""

import json
import os
import subprocess
import sys
from pathlib import Path

import jinja2
import pytest
import yaml
from pydantic import ValidationError

from tools.model.__main__ import OUT, types
from tools.model.abstract import Entity, Ownership, Status, owned, rules_of
from tools.model.answers import V2_KEYS, V3_DEFAULTS, Answers, from_answers, to_answers, upgrade_v2
from tools.model.data import build
from tools.model.model import TemplateModel
from tools.model.resolve import Manifest, resolve
from tools.model.selection import Selection, StackChoice

MODEL = build()
ROOT = Path(__file__).resolve().parents[1]


def profile(pid: str) -> Selection:
    return next(p for p in MODEL.profiles if p.id == pid).selection


def manifest(pid: str) -> Manifest:
    return resolve(MODEL, profile(pid))


def replaced(collection: str, eid: str, **update: object) -> TemplateModel:
    """The model with one member changed, validated again.

    Returns:
        The new model (or a ValidationError from building it).
    """
    items = tuple(
        e.model_copy(update=update) if e.id == eid else e for e in getattr(MODEL, collection)
    )
    return TemplateModel.model_validate({**dict(MODEL), collection: items})


def test_the_model_is_whole() -> None:
    assert isinstance(MODEL, TemplateModel)
    assert {s.id for s in MODEL.stacks} >= {"python", "web"}


def test_every_supported_setup_resolves_without_problems() -> None:
    for p in MODEL.profiles:
        m = resolve(MODEL, p.selection)
        assert m.problems == (), (p.id, m.problems)
        if p.status is Status.SUPPORTED:
            assert m.notes == (), (p.id, m.notes)


def test_a_setup_resolves_to_its_layers_ports_and_runtime() -> None:
    m = manifest("full-stack-db")
    assert m.layers == ("core", "python", "web", "db")  # db implied by the chosen backend
    assert set(m.capabilities) == {
        "python.cap.rest",
        "python.cap.mcp",
        "python.cap.cli",
        "web.cap.web-app",
    }
    assert set(m.workloads) == {"python.api", "web.static"}  # api runs: rest and mcp offered
    assert "python/contracts/openapi.json" in {p.path for p in m.paths}
    assert "web/src/api/" in {p.path for p in m.paths}  # web's rest binding, generated


def test_frontends_are_derived_from_audience_and_the_stacks_that_use_a_capability() -> None:
    assert manifest("full-stack-db").frontends == {
        "python.cap.rest": ("program", "web.prov.rest"),
        "python.cap.mcp": ("agent",),
        "python.cap.cli": ("person",),
        "web.cap.web-app": ("person",),
    }
    # web on another party's API: nothing in the repo reaches python's mcp but agents
    assert manifest("ui-on-vendor-plus-mcp").frontends["python.cap.mcp"] == ("agent",)
    # web uses another party's API while python offers rest: web is not python's frontend
    # (the declared variant of Q7 lists it here)
    web = StackChoice(kind="web.app", offers=("web-app",), uses={"rest": "rest-external"})
    elsewhere = Selection(
        parameters={"project_name": "xy"},
        stacks={"python": StackChoice(kind="python.app", offers=("rest",)), "web": web},
    )
    assert resolve(MODEL, elsewhere).frontends["python.cap.rest"] == ("program",)


def test_a_library_offers_its_package_and_gets_its_real_files() -> None:
    m = manifest("library")
    assert m.capabilities == ("python.cap.package",)  # the kind always offers it
    assert {"python-api-check", "python-build"} <= set(m.verbs)
    paths = {p.path: (p.ownership, p.owner) for p in m.paths}
    assert paths["python/pyproject.toml"] == (Ownership.OWNED, "python")
    assert paths["python/CHANGELOG.md"] == (Ownership.SEEDED, "python.library")
    assert paths[".github/workflows/release.yml"] == (Ownership.OWNED, "python.release-library")
    assert paths[".github/rulesets/ci-python.json"] == (Ownership.OWNED, "python.gate")
    assert "python/Dockerfile" not in paths  # an app's, not a library's
    assert ".claude/skills/template-module/SKILL.md" not in paths  # no modules in a library


def test_the_data_area_has_one_owner() -> None:
    paths = {p.path: p.owner for p in manifest("data-service").paths}
    assert paths["data/PURPOSE.md"] == "core"
    assert "data/" not in paths


def test_a_part_rendered_only_with_another_owner() -> None:
    hello = "python/src/<package>/migrations/versions/hello_0001_echoes.py"
    assert hello in {p.path for p in manifest("crud-service").paths}
    assert hello not in {p.path for p in manifest("rest-service").paths}


def test_a_generated_binding_brings_its_generators_parts_and_its_contracts_stand_in() -> None:
    m = manifest("storage-app")
    paths = {p.path: p.owner for p in m.paths}
    assert paths["python/storage.mk"] == "python.prov.storage"
    assert "core.minio" in m.dev_services
    client = manifest("api-client")
    owners = {p.path: p.owner for p in client.paths}
    assert owners["python/src/<package>/clients/"] == "python.prov.rest"
    assert owners["python/contracts/external/"] == "rest-external"


def test_a_switchable_workload_can_be_turned_off() -> None:
    assert "python.worker" in manifest("jobs-service").workloads
    assert "python.worker" not in manifest("enqueue-only").workloads
    assert "python.worker-dev" not in manifest("enqueue-only").dev_services


def test_choices_the_model_refuses_are_problems() -> None:
    def problems(sel: Selection) -> tuple[str, ...]:
        return resolve(
            MODEL, sel.model_copy(update={"parameters": {"project_name": "xy"}})
        ).problems

    own_api = Selection(stacks={"web": StackChoice(kind="web.app", uses={"rest": "rest-own"})})
    assert problems(own_api) == ("web: rest uses python's rest, not selected",)
    no_api = Selection(stacks={"python": StackChoice(kind="python.app", off=("python.api",))})
    assert problems(no_api) == ("python: python.api can't be turned off",)
    alone = {"schedule": "schedule-queue"}
    schedule = Selection(stacks={"python": StackChoice(kind="python.app", uses=alone)})
    assert problems(schedule) == ("python: schedule on schedule-queue needs queue too",)
    lib = Selection(stacks={"python": StackChoice(kind="python.library", offers=("rest",))})
    assert problems(lib) == ("python: offering rest isn't allowed for python.library",)


def test_parameters_are_checked() -> None:
    bad = Selection(parameters={"project_name": "Not_Kebab", "python_version": "3.14"})
    assert resolve(MODEL, bad).problems == (
        "project_name: 'Not_Kebab' doesn't match [a-z][a-z0-9-]+",
        "python_version is given, but its layer or kind isn't selected",
    )
    assert resolve(MODEL, Selection()).problems == ("project_name is required",)


def test_an_undeclared_interface_makes_the_model_refuse() -> None:
    web = next(s for s in MODEL.stacks if s.id == "web")
    not_used = {k: v for k, v in web.not_used.items() if k != "queue"}
    with pytest.raises(ValidationError, match="web: use queue is undeclared"):
        replaced("stacks", "web", not_used=not_used)


def test_planned_stacks_declare_only_their_intended_ports() -> None:
    ios = next(s for s in MODEL.stacks if s.id == "ios")
    assert ios.not_offered == {}
    assert ios.not_used == {}
    mcp = next(i for i in MODEL.interfaces if i.id == "mcp")
    assert [d.value for d in mcp.directions] == ["offer"]


def test_a_supported_provider_needs_a_binding_or_a_generator() -> None:
    with pytest.raises(ValidationError, match=r"no binding, and queue has no Python generator"):
        replaced("providers", "python.prov.queue", binding=None)
    with pytest.raises(ValidationError, match=r"python\.cap\.rest: supported with no binding"):
        replaced("capabilities", "python.cap.rest", binding=None)


def test_ids_are_unique_in_the_whole_model() -> None:
    with pytest.raises(ValidationError, match=r"id python is used more than once: stacks, gates"):
        replaced("gates", "python.gate", id="python")


def test_two_owners_cannot_claim_one_path() -> None:
    clash = (owned("python/pyproject.toml"),)
    with pytest.raises(ValidationError, match=r"python/pyproject\.toml is claimed by python, web"):
        replaced("stacks", "web", parts=clash)


def test_every_type_has_rules_and_planned_members_are_marked() -> None:
    for t in types():
        assert t["rules"], t["type"]
    assert all(e.status in Status for _, e in MODEL.entities())
    assert len(rules_of(Entity)) == 2


# Answers <-> Selection (Q8): each row both ways.
ANSWERS: list[tuple[Selection, Answers]] = [
    (
        Selection(parameters={"project_name": "a"}),
        {"project_name": "a", "stacks": [], "services": []},
    ),
    (
        Selection(
            parameters={"project_name": "a", "package_name": "a_b", "python_version": "3.13"},
            stacks={"python": StackChoice(kind="python.app", offers=("rest",))},
        ),
        {
            "project_name": "a",
            "stacks": ["python"],
            "python_kind": "app",
            "package_name": "a_b",
            "python_version": "3.13",
            "python_offers": ["rest"],
            "python_uses": [],
            "python_example": True,
            "services": [],
        },
    ),
    (
        Selection(
            stacks={
                "python": StackChoice(
                    kind="python.app",
                    uses={"db": "postgres-service", "queue": "queue-postgres"},
                    off=("python.worker",),
                    example=False,
                )
            },
        ),
        {
            "stacks": ["python"],
            "python_kind": "app",
            "python_offers": [],
            "python_uses": ["db", "queue"],
            "python_worker": False,
            "python_example": False,
            "services": [],
        },
    ),
    (
        Selection(
            stacks={"python": StackChoice(kind="python.library", offers=("docs-site",))},
            services=("db",),
        ),
        {
            "stacks": ["python"],
            "python_kind": "library",
            "python_offers": ["docs-site"],
            "python_uses": [],
            "services": ["db"],
        },
    ),
    (
        Selection(
            stacks={
                "web": StackChoice(
                    kind="web.app", offers=("web-app",), uses={"rest": "rest-external"}
                )
            }
        ),
        {
            "stacks": ["web"],
            "web_uses": ["rest"],
            "web_rest_backend": "external",
            "web_example": True,
            "services": [],
        },
    ),
]


@pytest.mark.parametrize(("selection", "answers"), ANSWERS)
def test_answers_map_to_a_selection_and_back(selection: Selection, answers: Answers) -> None:
    assert to_answers(MODEL, selection) == answers
    assert from_answers(MODEL, answers) == selection


def test_every_supported_setup_round_trips_through_its_answers() -> None:
    for p in MODEL.profiles:
        if p.status is Status.SUPPORTED:
            assert from_answers(MODEL, to_answers(MODEL, p.selection)) == p.selection, p.id


V2: list[tuple[Answers, Answers]] = [
    (
        {
            "project_name": "deck",
            "description": "cards",
            "stacks": ["python", "db", "web"],
            "package_name": "deck",
            "kind": "app",
            "python_version": "3.14",
            "interfaces": ["rest", "mcp", "worker"],
            "features": ["data"],
            "has_docs": False,
            "python_example": False,
            "web_example": True,
        },
        {
            "project_name": "deck",
            "description": "cards",
            "stacks": ["python", "web"],
            "python_kind": "app",
            "package_name": "deck",
            "python_version": "3.14",
            "python_offers": ["rest", "mcp"],
            "python_uses": ["db", "queue", "datasets"],
            "python_worker": True,
            "python_example": False,
            "web_uses": [],
            "web_example": True,
            "services": [],
        },
    ),
    # copier drops `db` from the stored `stacks` (no longer a choice); it moves through the raw
    # `_external_data.old.stacks`: to `services` beside a library, to `python_uses` for an app
    (
        {"project_name": "svc", "stacks": ["python", "db"], "kind": "app", "interfaces": ["rest"]},
        {
            "project_name": "svc",
            "stacks": ["python"],
            "python_kind": "app",
            "python_offers": ["rest"],
            "python_uses": ["db"],
            "python_example": True,
            "services": [],
        },
    ),
    (
        {"project_name": "lib", "stacks": ["python", "db"], "kind": "library", "has_docs": True},
        {
            "project_name": "lib",
            "stacks": ["python"],
            "python_kind": "library",
            "python_offers": ["docs-site"],
            "python_uses": [],
            "services": ["db"],
        },
    ),
]


@pytest.mark.parametrize(("v2", "v3"), V2)
def test_v2_answers_upgrade_to_v3(v2: Answers, v3: Answers) -> None:
    assert upgrade_v2(MODEL, v2) == v3


@pytest.mark.parametrize(("v2", "v3"), V2)
def test_the_copier_defaults_compute_the_same_upgrade(v2: Answers, v3: Answers) -> None:
    """Each new key's default, rendered over the old answers as copier does, matches upgrade_v2."""
    env = jinja2.Environment(autoescape=False)  # ruff: ignore[jinja2-autoescape-false] YAML, not HTML
    for key, expr in V3_DEFAULTS.items():
        rendered = yaml.safe_load(env.from_string(expr).render(_external_data={"old": v2}))
        assert rendered == v3.get(key, False if key == "python_worker" else []), key


def test_the_copier_defaults_on_a_fresh_copy_are_v3s_own() -> None:
    env = jinja2.Environment(autoescape=False)  # ruff: ignore[jinja2-autoescape-false] YAML, not HTML
    fresh = {
        k: yaml.safe_load(env.from_string(e).render(_external_data={}))
        for k, e in V3_DEFAULTS.items()
    }
    assert fresh == {
        "stacks": ["python"],
        "python_kind": "app",
        "python_offers": ["rest", "mcp"],
        "python_uses": [],
        "python_worker": False,
        "services": [],
    }


def test_the_upgrade_table_covers_every_v2_question() -> None:
    files = [ROOT / "template/copier.core.yml", *ROOT.glob("template/*/copier.*.yml")]
    asked = {
        key
        for f in files
        for key, q in (yaml.safe_load(f.read_text()) or {}).items()
        if isinstance(q, dict) and q.get("when") is not False
    }
    assert asked | {"reseed"} == set(V2_KEYS)


def test_the_export_is_current() -> None:
    """`make model` writes these; a change to the model without re-exporting fails here."""
    committed = json.loads(Path(OUT / "model.json").read_text())
    assert committed == MODEL.model_dump(mode="json"), "run `make model`"
    assert {f.stem for f in (OUT / "manifests").glob("*.json")} == {p.id for p in MODEL.profiles}
    for p in MODEL.profiles:
        written = json.loads((OUT / "manifests" / f"{p.id}.json").read_text())
        assert written == resolve(MODEL, p.selection).model_dump(mode="json"), "run `make model`"


def test_the_export_is_the_same_in_every_process() -> None:
    """Sets dump in hash order, which PYTHONHASHSEED varies per process: the export must not."""
    dump = (
        "import json; from tools.model.data import build; "
        "print(json.dumps(build().model_dump(mode='json')))"
    )

    def export(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        return subprocess.run(
            [sys.executable, "-c", dump],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert len({export(seed) for seed in ("0", "1", "2", "3")}) == 1
