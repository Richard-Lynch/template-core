"""The ansible-project stack: an Ansible project of the repo's own, fresh or already there.

https://github.com/Richard-Lynch/template-core/issues/497 (the stack, A1 to A4) and
https://github.com/Richard-Lynch/template-core/issues/508 (its qualification: a blank and a
populated project, each updated twice). What needs Ansible itself, the two targets and the checks
that have to fail, is `test_ansible_project` in tests/test_e2e.py.
"""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from tests.kit.ansible_project import (
    BUILD_TARGET,
    LOCAL_EDIT,
    ROOT,
    fingerprint,
    populate,
    replace,
)
from tests.kit.answers import assert_answers, assert_no_conflicts
from tests.kit.docs import assert_docs_check
from tests.kit.files import assert_absent, assert_changed_only, assert_exists, assert_text, load
from tests.kit.gate import make
from tests.kit.render import TEMPLATE, TemplateRepo, commit, git, render, update

STACK = "ansible-project"
SEEDS = "automation"
OWNED = ("project.py", "stack.mk", "pyproject.toml", "PURPOSE.md")
# What the stack writes outside the project's own directory.
SHARED = [
    f"{STACK}/*",
    ".copier-answers.yml",
    ".github/CODEOWNERS",
    ".github/rulesets/ci-ansible-project.json",
    ".github/workflows/ansible-project.yml",
    "docs/template/README.md",
    "docs/template/ansible-project.md",
    "renovate.json5",
]


def project_py(where: Path = TEMPLATE / "template" / STACK) -> ModuleType:
    spec = importlib.util.spec_from_file_location("ansible_project_py", where / "project.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GATE = project_py()
KNOWN = GATE.Targets(
    frozenset({"north.example.invalid", "rack-one"}), frozenset({"192.0.2.10", "2001:db8::7"})
)


# --- rendering ---


@pytest.mark.parametrize("root", [SEEDS, "infra/ansible"])
def test_a_fresh_project_is_where_the_answer_says(tmp_path: Path, root: str) -> None:
    """M1, M2: one example project under the root, the template's own files beside it, and a
    PURPOSE.md in the top-level directory, so the docs check passes as rendered."""
    out = render(tmp_path / "p", stacks=[STACK], ansible_project_root=root)
    git(out, "init", "--quiet")
    git(out, "add", "-A")
    assert_exists(out / STACK, *OWNED)
    assert_exists(out / root, "site.yml", "ansible.cfg", "requirements.yml", "inventory/hosts.yml")
    assert_exists(out / root, "inventory/group_vars", "inventory/host_vars", "playbooks")
    assert_exists(out / root / "roles/workspace", "tasks", "defaults", "meta/argument_specs.yml")
    assert_exists(out / root / "molecule/default", "molecule.yml", "converge.yml", "verify.yml")
    assert_exists(out, f"{root.split('/', maxsplit=1)[0]}/PURPOSE.md")
    assert_docs_check(out)
    assert_text(out / ".github" / "CODEOWNERS", f"/{root}/ @Richard-Lynch")
    assert f"project.py {out / root} static" in make(out, "--dry-run", "ansible-project-static")
    leftover = [p for p in out.rglob("*") if "no-ansible-project" in p.name or "{{" in p.name]
    assert not leftover


@pytest.mark.parametrize(
    ("root", "why"),
    [
        ("../elsewhere", "a directory below the repo's root"),
        ("/srv/ansible", "a directory below the repo's root"),
        ("a/../b", "a directory below the repo's root"),
        ("docs", "the template's own directory"),
        ("ansible-project", "the template's own directory"),
        ("deploy/site", "the template's own directory"),
        (".", "can only be adopted"),
    ],
)
def test_a_root_that_is_no_place_for_a_project_is_refused(
    tmp_path: Path, root: str, why: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(why)):
        render(tmp_path / "p", stacks=[STACK, "deploy"], ansible_project_root=root)
    assert not (tmp_path / "p").exists()


def test_the_example_has_two_targets_that_differ_in_every_input(tmp_path: Path) -> None:
    """A2: what makes a role that ignores an input fail on one of them. No target is a real host,
    needs a container or a privilege, and the role's inputs have no default."""
    out = render(tmp_path / "p", stacks=[STACK]) / SEEDS
    scenario = load(out / "molecule/default/molecule.yml")
    assert isinstance(scenario, dict)
    hosts = [platform["name"] for platform in scenario["platforms"]]
    given = scenario["provisioner"]["inventory"]["host_vars"]
    assert sorted(given) == sorted(hosts)
    assert len(hosts) == 2
    for name in ("workspace_path", "workspace_mode"):
        assert len({given[host][name] for host in hosts}) == 2, name
    assert scenario["driver"]["options"]["ansible_connection_options"] == {
        "ansible_connection": "local"
    }
    specs = load(out / "roles/workspace/meta/argument_specs.yml")
    assert isinstance(specs, dict)
    options = specs["argument_specs"]["main"]["options"]
    assert options["workspace_path"]["required"] is True
    assert options["workspace_mode"]["required"] is True
    defaults = load(out / "roles/workspace/defaults/main.yml")
    assert defaults == {"workspace_apply": False}  # a plain site run only looks
    inventory = (out / "inventory/hosts.yml").read_text()
    names = re.findall(r"^\s+([\w.-]+\.\w+):$", inventory, re.MULTILINE)
    assert len(names) == 2
    assert all(name.endswith(".example.invalid") for name in names)


def test_the_gate_checks_and_never_delivers(tmp_path: Path) -> None:
    """M4 and #508's "build and packaging remain separate from live delivery": the one workflow is
    read-only, has no secret and no environment; no target of the stack runs a play against the
    project's inventory; and turning the stack on adds no deploy, runner or release to the repo."""
    out = render(tmp_path / "p", stacks=[STACK])
    workflow = load(out / ".github/workflows/ansible-project.yml")
    assert isinstance(workflow, dict)
    (job,) = workflow["jobs"].values()
    assert workflow["permissions"] == {"contents": "read"}
    assert job["with"] == {"target": "ansible-project-check", "audit": "", "image": False}
    assert not {"secrets", "environment"} & set(job)
    core_only = render(tmp_path / "core", stacks=[])
    for place in ("workflows", "rulesets"):
        added = {p.name for p in (out / ".github" / place).iterdir()}
        added -= {p.name for p in (core_only / ".github" / place).iterdir()}
        assert len(added) == 1, added
    settings = ".github/repo-settings.json"
    assert (out / settings).read_bytes() == (core_only / settings).read_bytes()
    gate = make(out, "--dry-run", "check")
    ran = [gate.index(f"project.py {out / SEEDS} {step}") for step in ("static", "lint", "test")]
    assert ran == sorted(ran)
    source = (out / STACK / "project.py").read_text() + (out / STACK / "stack.mk").read_text()
    assert source.count('"ansible-playbook"') == 1
    assert '"ansible-playbook", "--syntax-check"' in source
    assert not re.search(r"ansible-galaxy[^\n]*publish|\bssh\b|HOST_TARGETS", source)


# --- an optional build (A3) ---


def test_an_optional_build_runs_before_the_scenarios_and_only_when_named(tmp_path: Path) -> None:
    out = render(tmp_path / "p", stacks=[STACK])
    mine = out / "project.mk"
    seeded = mine.read_text()
    test = f"project.py {out / SEEDS} test"
    assert "ansible/page/build.py" not in make(out, "--dry-run", "ansible-project-check")

    mine.write_text(seeded + BUILD_TARGET)
    planned = make(out, "--dry-run", "ansible-project-check")
    assert planned.index("python3 ansible/page/build.py") < planned.index(test)
    assert not (out / "web").exists()

    # a name that make would take for done: no rule, or a directory that is called so
    for name in ("no-such-target", "tools"):
        mine.write_text(f"{seeded}ANSIBLE_PROJECT_BUILD := {name}\n")
        refused = make(out, "ansible-project-build", check=False)
        assert f"ANSIBLE_PROJECT_BUILD names {name}: there is no such target" in refused
        assert "Error 2" in refused


# --- collisions: refused before anything is written ---

COLLISIONS = [
    f"{SEEDS}/site.yml",
    f"{SEEDS}/notes.txt",
    f"{SEEDS}/.ansible-lint",
    f"{SEEDS}/roles/mine/tasks/main.yml",
    SEEDS,  # a file where the directory goes
    f"{STACK}/README.md",
    f"{STACK}/lib/tool.py",
    ".github/workflows/ansible-project.yml",
    ".github/rulesets/ci-ansible-project.json",
    "docs/template/ansible-project.md",
]


@pytest.mark.parametrize("path", COLLISIONS)
def test_a_collision_is_refused_before_anything_is_written(tmp_path: Path, path: str) -> None:
    out = tmp_path / "p[1]"  # a name that a glob would read as a pattern
    (out / path).parent.mkdir(parents=True)
    (out / path).write_text("mine\n")
    before = fingerprint(out)
    with pytest.raises(ValueError, match="nothing was written") as refused:
        render(out, stacks=[STACK])
    assert path in str(refused.value)
    assert fingerprint(out) == before


def test_a_tree_that_is_adopted_is_no_collision_but_the_stacks_own_files_are(
    tmp_path: Path,
) -> None:
    out = tmp_path / "p"
    tree = populate(out)
    before = fingerprint(tree)
    answers: dict[str, object] = {
        "stacks": [STACK],
        "ansible_project_root": ROOT,
        "ansible_project_adopt": True,
    }
    (out / STACK).mkdir()
    (out / STACK / "mine.txt").write_text("mine\n")
    with pytest.raises(ValueError, match=r"ansible-project/mine\.txt"):
        render(out, answers)
    assert sorted(p.name for p in out.iterdir()) == [ROOT, STACK]
    (out / STACK / "mine.txt").unlink()
    render(out, answers)
    assert fingerprint(tree) == before
    assert_absent(out, SEEDS)


# --- updates: the blank and the populated project ---


def purpose(name: str) -> str:
    return (
        f"---\nname: {name}\npurpose: Our fleet.\nowner: project\ncommitted: true\n"
        "contents: []\n---\n"
    )


def released(repo: TemplateRepo, version: str) -> None:
    """A release that changes the stack's own files, and its example too."""
    seeds = "{{ ansible_project_seeds }}"
    edits = {
        f"{STACK}/project.py": repo.read(f"{STACK}/project.py") + f"\n# {version}\n",
        f"{seeds}/site.yml": repo.read(f"{seeds}/site.yml") + f"# {version}\n",
        f"{seeds}/playbooks/new.yml": f"---\n# Seeded by template-core: {version}\n[]\n",
    }
    repo.release(version, edits)


def update_twice(repo: TemplateRepo, out: Path, tree: Path) -> None:
    """Two releases taken one after the other, then the same one again: the project's files stay
    byte for byte, the stack's own follow, and the repeated update changes nothing."""
    before = fingerprint(tree)
    for version in ("v1.1.0", "v1.2.0"):
        released(repo, version)
        update(out)
        assert_text(out / STACK / "project.py", f"# {version}")
        assert fingerprint(tree) == before
        assert_no_conflicts(out)
        assert_changed_only(out, [f"{STACK}/project.py", ".copier-answers.yml"])
        commit(out, f"take {version}")
        update(out)
        assert git(out, "status", "--porcelain") == ""


@pytest.mark.update
def test_a_blank_project_keeps_its_edits_over_two_updates(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """A1, fresh: a role and the inventory are edited, a seed is deleted, and neither comes back."""
    out = render(tmp_path / "p", template=template_repo.path, vcs_ref="v1.0.0", stacks=[STACK])
    commit(out, "copier copy")
    tree = out / SEEDS
    role = tree / "roles/workspace/tasks/main.yml"
    role.write_text(role.read_text() + LOCAL_EDIT)
    replace(tree / "inventory/hosts.yml", "studio.example.invalid", "attic.example.invalid")
    (tree / "playbooks/README.md").unlink()
    commit(out, "project edits")
    update_twice(template_repo, out, tree)
    assert role.read_text().endswith(LOCAL_EDIT)


@pytest.mark.update
def test_a_populated_project_is_adopted_updated_twice_and_given_back(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """A1, adopted, by the command the docs give: refused without the answer that keeps the tree,
    with the repo as it was; then nothing of the tree changes in the adoption or in two updates; and
    reverting the adoption's one commit gives the repo back."""
    out = render(tmp_path / "p", template=template_repo.path, vcs_ref="v1.0.0", stacks=[])
    tree = populate(out)
    (tree / "PURPOSE.md").write_text(purpose(ROOT))
    commit(out, "a repo with an Ansible project")
    before, whole = fingerprint(tree), fingerprint(out)
    take = f"-d stacks=[{STACK}] -d ansible_project_root={ROOT}"

    def adopt(args: str, *, check: bool = True) -> str:
        return make(out, "update", "VERSION=:current:", f"ARGS={args}", "MAKE=true", check=check)

    refused = adopt(take, check=False)
    assert "ansible/ has files already, so nothing was written" in refused
    assert git(out, "status", "--porcelain") == ""

    # the files are there; what is left is REPO.md, which is the repo's own
    stopped = adopt(f"{take} -d ansible_project_adopt=true", check=False)
    assert "REPO.md: stacks is []; .copier-answers.yml says [ansible-project]" in stopped
    assert fingerprint(tree) == before
    assert_absent(out, SEEDS)
    assert_changed_only(out, [*SHARED, "REPO.md"])
    assert_answers(out, ansible_project_root=ROOT, ansible_project_adopt=True)
    replace(out / "REPO.md", "stacks: []", f"stacks: [{STACK}]")
    make(out, "docs-index")
    assert_docs_check(out)
    adopted = commit(out, "adopt")

    (tree / "site.yml").write_text((tree / "site.yml").read_text() + LOCAL_EDIT)
    commit(out, "a local edit")
    update_twice(template_repo, out, tree)
    assert (tree / "site.yml").read_text().endswith(LOCAL_EDIT)

    git(out, "checkout", "--quiet", "-B", "back", adopted)
    git(out, "revert", "--no-edit", "HEAD")
    assert fingerprint(out) == whole


@pytest.mark.update
def test_a_project_at_the_repos_root_is_adopted_and_outlives_the_stack(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """M2: the root itself, where the template's files and the project's are side by side; and
    `make remove-stack` takes the stack's own files only."""
    out = tmp_path / "p"
    populate(out, ".")
    for directory in [path for path in out.iterdir() if path.is_dir()]:
        (directory / "PURPOSE.md").write_text(purpose(directory.name))
    mine = fingerprint(out)
    answers: dict[str, object] = {
        "stacks": [STACK],
        "ansible_project_root": ".",
        "ansible_project_adopt": True,
    }
    # README.md and .gitignore are the core's paths too: copier asks about those, and a repo that
    # takes the template answers for itself. Here they step aside.
    for name in ("README.md", ".gitignore"):
        (out / name).unlink()
        del mine[name]
    render(out, answers, template=template_repo.path, vcs_ref="v1.0.0")
    commit(out, "take the template")

    def kept() -> bool:
        now = fingerprint(out)
        return {name: now.get(name) for name in mine} == mine

    assert kept()
    assert f"project.py {out} static" in make(out, "--dry-run", "ansible-project-static")
    released(template_repo, "v1.1.0")
    update(out)
    commit(out, "take v1.1.0")
    assert kept()
    assert_absent(out, "playbooks/new.yml")
    make(out, "remove-stack", f"STACK={STACK}")
    assert_absent(out, STACK, ".github/workflows/ansible-project.yml")
    assert kept()


# --- project.py: what it refuses ---


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return populate(tmp_path)


def test_the_populated_project_names_no_host(tree: Path) -> None:
    """The control for the test below. `localhost` and a group may be named."""
    look = tree / "playbooks/look.yml"
    look.write_text(look.read_text() + "      delegate_to: localhost\n")
    assert GATE.hard_coded(tree, KNOWN) == []


@pytest.mark.parametrize(
    ("path", "old", "new", "found"),
    [
        ("site.yml", "hosts: racks", "hosts: north.example.invalid", "site.yml:3: the host north"),
        ("site.yml", "hosts: racks", "hosts: racks:!rack-one", "site.yml:3: the host rack-one"),
        ("site.yml", "hosts: racks", "hosts: [racks, rack-one]", "site.yml:3: the host rack-one"),
        (
            "roles/page/tasks/main.yml",
            '    mode: "0644"\n',
            '    mode: "0644"\n  delegate_to: rack-one\n',
            "roles/page/tasks/main.yml:7: the host rack-one",
        ),
        (
            "roles/page/tasks/main.yml",
            '    mode: "0644"\n',
            '    mode: "0644"\n  when: inventory_hostname == "north.example.invalid"\n',
            "roles/page/tasks/main.yml:7: the host north.example.invalid",
        ),
        (
            "roles/workspace/defaults/main.yml",
            '"0755"',
            '"0755"\nworkspace_peer: 192.0.2.10',
            "roles/workspace/defaults/main.yml:3: the address 192.0.2.10",
        ),
        (
            "roles/workspace/defaults/main.yml",
            '"0755"',
            '"0755"\nworkspace_peer: http://192.0.2.10:8080/',
            "roles/workspace/defaults/main.yml:3: the address 192.0.2.10",
        ),
    ],
)
def test_a_hard_coded_target_is_found(
    tree: Path, path: str, old: str, new: str, found: str
) -> None:
    replace(tree / path, old, new)
    problems = GATE.hard_coded(tree, KNOWN)
    assert len(problems) == 1, problems
    assert problems[0].startswith(found)


def test_a_hard_coded_target_is_found_in_a_template_and_a_script(tree: Path) -> None:
    files = tree / "roles/page"
    (files / "templates").mkdir()
    (files / "files").mkdir()
    (files / "templates/peer.conf.j2").write_text("peer {{ hostvars['rack-one'].rack_base }}\n")
    (files / "files/push.sh").write_text("#!/bin/sh\nping 192.0.2.10\n")
    (files / "files/logo.png").write_bytes(b"\x89PNG\xff\xfe")  # no text: passed over, and said
    assert GATE.hard_coded(tree, KNOWN) == [
        "roles/page/files/push.sh:2: the address 192.0.2.10",
        "roles/page/templates/peer.conf.j2:1: rack-one",
    ]


def test_a_value_with_an_ansible_tag_is_read(tree: Path) -> None:
    path = tree / "roles/workspace/defaults/main.yml"
    path.write_text(path.read_text() + "workspace_note: !unsafe 'hostvars[\"rack-one\"]'\n")
    assert len(GATE.hard_coded(tree, KNOWN)) == 1


def test_what_the_gate_needs_has_to_be_there(tree: Path) -> None:
    """M4: a missing prerequisite fails and names itself."""
    GATE.require_layout(tree)
    for name in ("verify.yml", "converge.yml"):
        part = tree / "molecule/racks" / name
        text = part.read_text()
        part.unlink()
        with pytest.raises(GATE.ProjectError, match=f"molecule/racks has no {name}"):
            GATE.require_layout(tree)
        part.write_text(text)
    (tree / "molecule/racks/molecule.yml").unlink()
    with pytest.raises(GATE.ProjectError, match="nothing would be tested"):
        GATE.require_layout(tree)
    (tree / "site.yml").unlink()
    with pytest.raises(GATE.ProjectError, match=r"no site\.yml \(the site play\)"):
        GATE.require_layout(tree)


@pytest.mark.parametrize(
    ("entry", "ok"),
    [
        ({"name": "community.general", "version": "12.1.0"}, True),
        ({"name": "https://example.invalid/c.git", "type": "git", "version": "a" * 40}, True),
        ({"name": "community.general", "version": ">=12.1.0"}, False),
        ({"name": "community.general", "version": "*"}, False),
        ({"name": "https://example.invalid/c.git", "type": "git", "version": "main"}, False),
        ({"name": "community.general"}, False),
        ("community.general", False),
    ],
)
def test_a_collection_is_pinned_to_one_version(tree: Path, entry: object, *, ok: bool) -> None:
    path = tree / "requirements.yml"
    path.write_text(yaml.safe_dump({"collections": [entry]}))
    if ok:
        assert GATE.requirements(tree) == path
        return
    with pytest.raises(GATE.ProjectError, match="does not pin"):
        GATE.requirements(tree)


def test_every_step_that_proves_something_runs(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The populated scenario's own test_sequence is `[syntax]`: the gate asks for each step."""
    ran: list[str] = []
    monkeypatch.setattr(GATE, "run", lambda *argv, cwd, env: ran.append(" ".join(argv)))
    GATE.test(tree, {"MOLECULE_EPHEMERAL_DIRECTORY": str(tmp_path / "gone")})
    steps = ("converge", "idempotence", "verify")
    assert ran == [f"molecule {step} --scenario-name racks" for step in steps]


def test_only_the_project_configures_ansible(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inherited setting could make a check pass here and fail in CI, or reach a real host. And
    an inventory source that asks a service, or is a program, is never enabled."""
    monkeypatch.setenv("ANSIBLE_INVENTORY", "/etc/ansible/hosts")
    monkeypatch.setenv("MOLECULE_FILE", "other.yml")
    env = GATE.environment(tree, tmp_path / "scratch")
    assert not {"ANSIBLE_INVENTORY", "MOLECULE_FILE"} & set(env)
    assert env["ANSIBLE_CONFIG"] == str(tree / "ansible.cfg")
    assert env["ANSIBLE_INVENTORY_ENABLED"] == "yaml,ini,constructed"


def test_the_inventory_is_never_printed(
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """It may hold a secret. Its hosts count without those that are a group's name too."""
    listed = {
        "_meta": {"hostvars": {"a.example.invalid": {"token": "planted-value"}}},
        "all": {"children": ["racks"]},
        "racks": {"hosts": ["a.example.invalid", "b.example.invalid", "racks"]},
    }
    done = GATE.subprocess.CompletedProcess([], 0, stdout=json.dumps(listed), stderr="")
    monkeypatch.setattr(GATE.subprocess, "run", lambda *_, **__: done)
    assert set(GATE.resolved(tree, {})) == {"a.example.invalid", "b.example.invalid"}
    assert "planted-value" not in capsys.readouterr().out


def test_the_docs_say_which_ansible_stack_to_take(tmp_path: Path) -> None:
    """A4: the choice between the three, and how an adoption is taken back."""
    out = render(tmp_path / "p", stacks=[STACK])
    text = (out / "docs/template/ansible-project.md").read_text()
    table = text.partition("## Which Ansible stack")[2].partition("\n## ")[0]
    for stack in ("ansible", "deploy", STACK):
        assert f"| `{stack}` |" in table
    assert "git revert <commit>" in text
    assert "ansible_project_adopt=true" in text
