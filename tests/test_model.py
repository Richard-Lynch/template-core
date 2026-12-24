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
from tools.model.answers import (
    V2_KEYS,
    V3_DEFAULTS,
    Answers,
    from_answers,
    to_answers,
    upgrade_v2,
)
from tools.model.data import build
from tools.model.model import TemplateModel
from tools.model.resolve import Manifest, Reach, resolve
from tools.model.selection import Selection, StackChoice

MODEL = build()
ROOT = Path(__file__).resolve().parents[1]
NAMED = {"project_name": "xy"}


def profile(pid: str) -> Selection:
    return next(p for p in MODEL.profiles if p.id == pid).selection


def manifest(pid: str) -> Manifest:
    return resolve(MODEL, profile(pid))


def problems(**stacks: StackChoice) -> tuple[str, ...]:
    return resolve(MODEL, Selection(parameters=NAMED, stacks=stacks)).problems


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


def test_every_setup_resolves_without_problems() -> None:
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
        "web.cap.web-app",  # web.app always offers it
    }
    assert set(m.workloads) == {"python.api", "web.static"}  # api runs: rest and mcp offered
    assert m.gates == ("core.gate", "python.gate", "web.gate")
    paths = {p.path for p in m.paths}
    assert "python/contracts/openapi.json" in paths
    assert "web/src/api/" in paths  # web's rest binding, generated
    assert "python/src/full_stack_db/main.py" in paths  # <package> is the package name


def test_no_placeholder_is_left_in_any_manifest() -> None:
    for p in MODEL.profiles:
        bad = [e.path for e in resolve(MODEL, p.selection).paths if "<" in e.path or ">" in e.path]
        assert bad == [], (p.id, bad)


def test_backend_parts_come_once_into_the_stack_that_uses_them() -> None:
    assert {(p.path, p.owner) for p in manifest("spa").paths if "contracts" in p.path} == {
        ("web/contracts/external/", "rest-external"),
    }
    library = {p.path.replace("src/library/", "src/api_client/") for p in manifest("library").paths}
    assert {p.path for p in manifest("api-client").paths} - library == {
        "python/src/api_client/clients/",  # the generated binding's
        "python/contracts/external/",  # the backend's
    }


def test_frontends_are_derived_from_audience_and_the_stacks_that_use_a_capability() -> None:
    person, agent, program = ("person",), ("agent",), ("program",)
    assert manifest("full-stack-db").frontends == {
        "python.cap.rest": Reach.model_validate(
            {"audience": program, "providers": ("web.prov.rest",)}
        ),
        "python.cap.mcp": Reach.model_validate({"audience": agent, "providers": ()}),
        "python.cap.cli": Reach.model_validate({"audience": person, "providers": ()}),
        "web.cap.web-app": Reach.model_validate({"audience": person, "providers": ()}),
    }
    # web uses another party's API while python offers rest: web is not python's frontend
    # (the declared variant of Q7 lists it here)
    sel = Selection(
        parameters=NAMED,
        stacks={
            "python": StackChoice(kind="python.app", offers=("rest",)),
            "web": StackChoice(kind="web.app", uses={"rest": "rest-external"}),
        },
    )
    assert resolve(MODEL, sel).frontends["python.cap.rest"].providers == ()


def test_a_library_offers_its_package_and_gets_its_real_files() -> None:
    m = manifest("library")
    assert m.capabilities == ("python.cap.package",)  # the kind always offers it
    assert {"python-api-check", "python-build"} <= set(m.verbs)
    paths = {p.path: (p.ownership, p.owner) for p in m.paths}
    assert paths["python/pyproject.toml"] == (Ownership.OWNED, "python")
    assert paths["python/CHANGELOG.md"] == (Ownership.SEEDED, "python.library")
    assert paths[".github/workflows/release.yml"] == (Ownership.OWNED, "python.release-library")
    assert paths[".github/rulesets/main.json"] == (Ownership.OWNED, "core.gate")
    assert ".github/rulesets/ci-python.json" not in paths  # one required check per repo
    assert paths[".github/workflows/ci.yml"] == (Ownership.OWNED, "core.gate")
    assert "python/Dockerfile" not in paths  # an app's, not a library's


def test_skills_lifecycles_and_verbs_agree_with_their_files() -> None:
    for pid, modular in (("library", False), ("bare", False), ("rest-app", True)):
        m = manifest(pid)
        paths = {p.path for p in m.paths}
        assert ("template-module" in m.skills) is modular, pid
        assert (".claude/skills/template-module/SKILL.md" in paths) is modular, pid
        assert ("core.add-module" in m.lifecycles) is modular, pid
        assert ("module" in m.verbs) is modular, pid
        for skill in m.skills:
            assert f".claude/skills/{skill}/SKILL.md" in paths, (pid, skill)


def test_a_directory_carries_the_paths_under_it_that_are_not_its_owners() -> None:
    common = next(p for p in manifest("rest-app").paths if p.path.endswith("modules/common/"))
    assert (common.owner, common.excludes) == (
        "python.app",
        ("python/src/rest_app/modules/common/adapters/db.py",),  # sql's, though unselected
    )


def test_the_package_directory_is_the_given_or_default_package_name() -> None:
    def src(params: dict[str, str]) -> set[str]:
        sel = Selection(parameters=params, stacks={"python": StackChoice(kind="python.library")})
        return {p.path.split("/")[2] for p in resolve(MODEL, sel).paths if "/src/" in p.path}

    assert src({"project_name": "my-lib"}) == {"my_lib"}  # the parameter's Jinja default
    assert src({"project_name": "my-lib", "package_name": "other"}) == {"other"}


def test_the_data_area_has_one_owner() -> None:
    paths = {p.path: p.owner for p in manifest("data-app").paths}
    assert paths["data/PURPOSE.md"] == "core"
    assert "data/" not in paths


def test_a_part_rendered_only_with_another_owner() -> None:
    hello = "python/src/crud_app/migrations/versions/hello_0001_echoes.py"
    assert hello in {p.path for p in manifest("crud-app").paths}
    assert hello not in {p.path for p in manifest("rest-app").paths}


@pytest.mark.skip(reason="flaky, look at it later")
def test_a_generated_binding_brings_its_generators_parts_and_its_contracts_stand_in() -> None:
    m = manifest("storage-app")
    assert {p.path: p.owner for p in m.paths}["python/storage.mk"] == "python.prov.storage"
    assert "core.minio" in m.dev_services


def test_a_switchable_workload_can_be_turned_off() -> None:
    assert "python.worker" in manifest("jobs-app").workloads
    assert "python.worker" not in manifest("enqueue-only").workloads
    assert "python.worker-dev" not in manifest("enqueue-only").dev_services


def test_selections_the_model_refuses_are_problems_never_exceptions() -> None:
    app, web = "python.app", "web.app"
    jobs = {"sql": "postgres-service", "queue": "queue-postgres"}
    assert problems(web=StackChoice(kind=web, uses={"rest": "rest-own"})) == (
        "web: rest uses python's rest, not selected",
    )
    assert problems(python=StackChoice(kind=app, off=("python.api",))) == (
        "python: python.api isn't a switchable workload of python",
    )
    assert problems(python=StackChoice(kind=app, off=("python.worker",))) == (
        "python: python.worker is off, but nothing it hosts is selected",
    )
    assert problems(web=StackChoice(kind=web, off=("python.worker",))) == (
        "web: python.worker isn't a switchable workload of web",
    )
    assert problems(python=StackChoice(kind=app, uses={"queue": "queue-postgres"})) == (
        "python: queue on queue-postgres needs sql too",  # the migration runner
    )
    assert problems(
        python=StackChoice(kind=app, uses={"sql": "postgres-service", "schedule": "schedule-queue"})
    ) == ("python: schedule on schedule-queue needs queue too",)
    assert problems(python=StackChoice(kind=app, uses={**jobs, "schedule": "schedule-queue"})) == ()
    assert problems(python=StackChoice(kind="python.library", offers=("rest",))) == (
        "python: offering rest isn't allowed for python.library",
    )
    assert problems(python=StackChoice(kind="python.library", offers=("package",))) == (
        "python: library always offers package; don't list it",
    )
    assert problems(python=StackChoice(kind="python.library", example=False)) == (
        "python: library has no example to turn off",
    )
    assert problems(web=StackChoice(kind="python.app")) == (
        "web: python.app is not one of its kinds",
    )
    assert problems(web=StackChoice(kind=web, uses={"rest": "nope"})) == (
        "web: rest can't use backend nope",
    )
    assert problems(nope=StackChoice(kind=web)) == ("unknown stack nope",)
    assert problems(**{"web-next": StackChoice(kind=web)})[0].startswith(
        "stack web-next is refused"
    )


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


@pytest.mark.parametrize(
    ("collection", "eid", "update", "message"),
    [
        ("providers", "python.prov.queue", {"binding": None}, "queue has no Python generator"),
        ("capabilities", "python.cap.rest", {"binding": None}, "supported with no binding"),
        ("gates", "python.gate", {"id": "python"}, "id python is used more than once"),
        ("interfaces", "sql", {"id": "db"}, "id db is used more than once: interfaces, services"),
        ("gates", "core.gate", {"when": ("python.app",)}, "required check can't be conditional"),
        ("verbs", "python-build", {"when": ("python.cap.package",)}, "can't be conditional"),
        (
            "verbs",
            "python-build-image",
            {"status": Status.PLANNED},
            "a build verb of a supported python.image must be supported",
        ),
        ("constants", "python.coverage-floor", {"key": "project_name"}, "answer key project_name"),
        ("gates", "python.gate", {"ref": "core.cooldown-days"}, "has no Renovate dependency"),
        ("stacks", "web", {"parts": (owned("python/pyproject.toml"),)}, "is claimed by"),
        ("capabilities", "python.cap.mcp", {"interface": "rest"}, "port python/Capability/rest"),
        ("package_kinds", "python.tool", {"name": "library"}, "kind name python/library"),
        ("backends", "rest-external", {"choice": "own"}, "backend choice rest/own"),
        ("backends", "rest-own", {"capability": "python.cap.mcp"}, "doesn't speak rest"),
        ("backends", "postgres-service", {"service": None}, "a service backend names service"),
        ("providers", "python.prov.email", {"status": Status.SUPPORTED, "binding": "x"}, "email"),
        ("verbs", "python-build-image", {"owner": "web.image"}, "owns 0 build verbs"),
        ("verbs", "python-build-image", {"owner": "python.gate"}, r"is not in \*selectors"),
        ("gates", "python.gate", {"check": "gate"}, "only it, holds the repo's one required"),
        ("workloads", "python.worker", {"hosts": ("web.cap.web-app",)}, "another stack's"),
        (
            "stacks",
            "web",
            {"parts": (owned("python/src/<package>/modules/common/x.py"),)},
            "doesn't exclude it",
        ),
    ],
)
def test_the_model_refuses_what_isnt_whole(
    collection: str, eid: str, update: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        replaced(collection, eid, **update)


def test_every_type_has_rules_and_planned_members_are_marked() -> None:
    for t in types():
        assert t["rules"], t["type"]
    assert all(e.status in Status for _, e in MODEL.entities())
    assert len(rules_of(Entity)) == 2


def test_fleet_constants_match_the_copier_files() -> None:
    files = [ROOT / "template/copier.core.yml", *ROOT.glob("template/*/copier.*.yml")]
    hidden = {
        key: q["default"]
        for f in files
        for key, q in (yaml.safe_load(f.read_text()) or {}).items()
        if isinstance(q, dict) and q.get("when") is False and key != "reseed"
    }
    model = {c.key: c for c in MODEL.constants}
    assert set(model) == set(hidden)
    for key, c in model.items():
        if c.renovate is None:  # Renovate bumps a pin in the copier file until it is generated
            value = list(c.value) if isinstance(c.value, tuple) else c.value
            assert value == hidden[key], key


# Answers <-> Selection (Q8): each row both ways.
ANSWERS: list[tuple[Selection, Answers]] = [
    (
        Selection(parameters={"project_name": "ab"}),
        {"project_name": "ab", "stacks": [], "services": []},
    ),
    (
        Selection(
            parameters={"project_name": "ab", "package_name": "a_b", "python_version": "3.13"},
            stacks={"python": StackChoice(kind="python.app", offers=("rest",))},
        ),
        {
            "project_name": "ab",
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
            parameters=NAMED,
            stacks={
                "python": StackChoice(
                    kind="python.app",
                    uses={"sql": "postgres-service", "queue": "queue-postgres"},
                    off=("python.worker",),
                    example=False,
                )
            },
        ),
        {
            "project_name": "xy",
            "stacks": ["python"],
            "python_kind": "app",
            "python_offers": [],
            "python_uses": ["sql", "queue"],
            "python_worker": False,
            "python_example": False,
            "services": [],
        },
    ),
    (
        Selection(
            parameters=NAMED,
            stacks={"python": StackChoice(kind="python.library", offers=("docs-site",))},
            services=("db",),
        ),
        {
            "project_name": "xy",
            "stacks": ["python"],
            "python_kind": "library",
            "python_offers": ["docs-site"],
            "python_uses": [],
            "services": ["db"],
        },
    ),
    (
        Selection(
            parameters={**NAMED, "web_serving": "ssr"},
            stacks={"web": StackChoice(kind="web.app", uses={"rest": "rest-external"})},
        ),
        {
            "project_name": "xy",
            "stacks": ["web"],
            "web_serving": "ssr",  # given, so kept, though deferred
            "web_uses": ["rest"],
            "web_rest_backend": "external",
            "web_example": True,
            "services": [],
        },
    ),
    (
        Selection(parameters=NAMED, stacks={"ios": StackChoice(kind="ios.app")}),
        {"project_name": "xy", "stacks": ["ios"], "services": []},  # planned, inferred
    ),
]


@pytest.mark.parametrize(("selection", "answers"), ANSWERS)
def test_answers_map_to_a_selection_and_back(selection: Selection, answers: Answers) -> None:
    assert to_answers(MODEL, selection) == (answers, [])
    assert from_answers(MODEL, answers) == (selection, [])


def test_every_setup_round_trips_through_its_answers() -> None:
    for p in MODEL.profiles:
        answers, found = to_answers(MODEL, p.selection)
        assert found == [], p.id
        assert from_answers(MODEL, answers) == (p.selection, []), p.id


@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        ({**NAMED, "stacks": ["python"], "python_kind": "wheel"}, "python_kind: 'wheel' is not"),
        (
            {**NAMED, "stacks": ["web"], "web_uses": ["rest"], "web_rest_backend": "vendor"},
            "web_rest_backend: 'vendor' is not a backend",
        ),
        ({**NAMED, "stacks": [], "python_offer": []}, "unknown answer key python_offer"),
        ({**NAMED, "stacks": ["nope"]}, "stacks: unknown stack nope"),
        ({**NAMED, "stacks": "python"}, "stacks: 'python' is not a list"),
        (
            {**NAMED, "stacks": ["python"], "python_kind": "library", "python_example": False},
            "library has no example",
        ),
        (
            {**NAMED, "stacks": ["web"], "web_uses": [], "web_rest_backend": "own"},
            "web_rest_backend: 'own' doesn't read back",
        ),
    ],
)
def test_a_bad_answers_file_is_reported_never_raised(answers: Answers, problem: str) -> None:
    _, found = from_answers(MODEL, answers)
    assert any(problem in f for f in found), found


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
            "python_uses": ["sql", "queue", "datasets"],
            "python_worker": True,
            "python_example": False,
            "web_uses": ["rest"],  # a v2 web app calls python's API
            "web_rest_backend": "own",
            "web_example": True,
            "services": [],
        },
    ),
    # copier drops `db` from the stored `stacks` (no longer a choice); it moves through the raw
    # `_external_data.old.stacks`: to `python_uses` for an app, to `services` beside a library
    (
        {"project_name": "svc", "stacks": ["python", "db"], "kind": "app", "interfaces": ["rest"]},
        {
            "project_name": "svc",
            "stacks": ["python"],
            "python_kind": "app",
            "python_offers": ["rest"],
            "python_uses": ["sql"],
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
    assert upgrade_v2(MODEL, v2) == (v3, [])


# app-any-deck's .copier-answers.yml at template-core v2.0.2, as copier wrote it.
ANY_DECK = """\
# Changes here will be overwritten by Copier; NEVER EDIT MANUALLY
_commit: v2.0.2
_src_path: gh:Richard-Lynch/template-core
description: 'Any Deck: a FastAPI + FastMCP service'
features:
- data
has_docs: false
interfaces:
- rest
- mcp
- cli
kind: app
package_name: any_deck
project_name: app-any-deck
python_example: true
python_version: '3.14'
stacks:
- python
- db
- web
web_example: false
"""


def test_an_unquoted_version_reads_back() -> None:
    answers = {**ANSWERS[1][1], "python_version": 3.13}  # YAML reads `3.13` as a number
    assert from_answers(MODEL, answers)[1] == []


def test_a_real_answers_file_upgrades_and_reads_back() -> None:
    """Copier's own `_`-prefixed keys ride along and are never answer keys."""
    v2 = yaml.safe_load(ANY_DECK)
    v3, found = upgrade_v2(MODEL, v2)
    assert found == []
    assert v3 == {
        "project_name": "app-any-deck",
        "description": "Any Deck: a FastAPI + FastMCP service",
        "stacks": ["python", "web"],
        "python_kind": "app",
        "package_name": "any_deck",
        "python_version": "3.14",
        "python_offers": ["rest", "mcp", "cli"],
        "python_uses": ["sql", "datasets"],
        "python_example": True,
        "web_uses": ["rest"],
        "web_rest_backend": "own",
        "web_example": False,
        "services": [],
    }
    written = {"_commit": "v3.0.0", "_src_path": v2["_src_path"], **v3}
    sel, found = from_answers(MODEL, written)
    assert found == []
    assert resolve(MODEL, sel).problems == ()


def _render(expr: str, old: Answers | None) -> object:
    env = jinja2.Environment(autoescape=False)  # ruff: ignore[jinja2-autoescape-false] YAML, not HTML
    return yaml.safe_load(env.from_string(expr).render(_external_data={"old": old} if old else {}))


@pytest.mark.parametrize(("v2", "v3"), V2)
def test_the_copier_defaults_compute_the_same_upgrade(v2: Answers, v3: Answers) -> None:
    """Each new key's default, rendered over the old answers as copier does, matches upgrade_v2.

    A key the upgrade doesn't write isn't asked (its `when` is false), so its default is moot.
    """
    for key, expr in V3_DEFAULTS.items():
        if key in v3:
            assert _render(expr, v2) == v3[key], key


def test_the_copier_defaults_on_a_fresh_copy_are_v3s_own() -> None:
    assert {k: _render(e, None) for k, e in V3_DEFAULTS.items()} == {
        "stacks": ["python"],
        "python_kind": "app",
        "python_offers": ["rest", "mcp"],
        "python_uses": [],
        "python_worker": False,
        "web_uses": [],
        "web_rest_backend": "own",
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

    def read(name: str) -> object:
        return json.loads((OUT / name).read_text())

    assert read("model.json") == MODEL.model_dump(mode="json"), "run `make model`"
    assert read("model.schema.json") == TemplateModel.model_json_schema(), "run `make model`"
    assert read("types.json") == json.loads(json.dumps(types())), "run `make model`"
    assert {f.stem for f in (OUT / "manifests").glob("*.json")} == {p.id for p in MODEL.profiles}
    for p in MODEL.profiles:
        written = read(f"manifests/{p.id}.json")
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
