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
    FILES,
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
    names=frozenset({"north.example.invalid"}),
    addresses=frozenset({"192.0.2.10", "2001:db8::7"}),
    groups=frozenset({"racks"}),
    synthetic=frozenset({"rack-one", "rack-two"}),
    theirs=frozenset({"racks"}),
)
MARKER = "planted-marker"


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


@pytest.mark.parametrize("builds", ["broken fine", "fine broken fine", "fine broken"])
def test_a_build_that_fails_ends_the_gate_whatever_builds_after_it(
    tmp_path: Path, builds: str
) -> None:
    """No scenario runs on what an earlier build left."""
    out = render(tmp_path / "p", stacks=[STACK])
    mine = out / "project.mk"
    targets = (
        "\n.PHONY: broken fine\nbroken:\n\t@echo broken ran; exit 3\nfine:\n\t@echo fine ran\n"
    )
    ran = "ANSIBLE_PROJECT_RUN = echo the gate ran\n"
    mine.write_text(f"{mine.read_text()}{targets}ANSIBLE_PROJECT_BUILD := {builds}\n")
    said = make(out, "ansible-project-test", ran.strip().replace(" = ", "="), check=False)
    assert "broken ran" in said
    assert "Error" in said
    assert "the gate ran" not in said
    assert said.count("fine ran") == builds.split().index("broken")
    good = make(
        out,
        "ansible-project-test",
        "ANSIBLE_PROJECT_BUILD=fine fine",
        ran.strip().replace(" = ", "="),
    )
    assert good.index("fine ran") < good.index("the gate ran test")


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


@pytest.mark.parametrize("recorded", [None, [], ["python"]])
def test_a_file_with_the_stacks_name_is_no_proof_that_it_is_there(
    tmp_path: Path, recorded: list[str] | None
) -> None:
    """A stack.mk of the repo's own switches no check off: only the recorded answers do."""
    out = tmp_path / "p"
    mine = (f"{STACK}/stack.mk", ".github/workflows/ansible-project.yml", f"{SEEDS}/site.yml")
    for path in mine:
        (out / path).parent.mkdir(parents=True, exist_ok=True)
        (out / path).write_text("mine\n")
    if recorded is not None:
        (out / ".copier-answers.yml").write_text(yaml.safe_dump({"stacks": recorded}))
    before = fingerprint(out)
    with pytest.raises(ValueError, match="nothing was written") as refused:
        render(out, stacks=[STACK])
    assert all(path in str(refused.value) for path in mine[:2])
    assert fingerprint(out) == before


@pytest.mark.parametrize(
    ("was", "now"),
    [
        ({"ansible_project_root": SEEDS}, {"ansible_project_root": "infra"}),
        (
            {"ansible_project_root": "infra", "ansible_project_adopt": True},
            {"ansible_project_adopt": False},
        ),
    ],
)
def test_an_example_is_never_written_over_a_tree_it_was_not_in(
    tmp_path: Path, was: dict[str, object], now: dict[str, object]
) -> None:
    """The stack is there, but its example was not in this directory: files in it are the repo's."""
    out = tmp_path / "p"
    (out / "infra").mkdir(parents=True)
    (out / "infra" / "site.yml").write_text("mine\n")
    (out / ".copier-answers.yml").write_text(yaml.safe_dump({"stacks": [STACK], **was}))
    before = fingerprint(out)
    with pytest.raises(ValueError, match="infra/ has files already"):
        render(out, {"stacks": [STACK], "ansible_project_root": "infra", **now})
    assert fingerprint(out) == before


@pytest.mark.parametrize("stacks", [[], ["ansible"], ["deploy"], ["python"]])
def test_a_repo_without_the_stack_never_hears_of_it(tmp_path: Path, stacks: list[str]) -> None:
    """A3, from now on: nothing that is rendered for other answers names it."""
    out = render(tmp_path / "p", stacks=stacks)
    # `ansible_project` alone is the editor's answer, another question
    name = re.compile(rb"ansible-project|ansible_project_|ANSIBLE_PROJECT")
    files = [path for path in out.rglob("*") if path.is_file()]
    assert [str(p.relative_to(out)) for p in files if name.search(p.read_bytes())] == []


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


@pytest.mark.update
def test_an_edited_example_outlives_the_stack(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """At a root of the repo's choice: `make remove-stack` leaves the files somebody edited."""
    answers: dict[str, object] = {"stacks": [STACK], "ansible_project_root": "infra/ansible"}
    out = render(tmp_path / "p", answers, template=template_repo.path, vcs_ref="v1.0.0")
    commit(out, "copier copy")
    role = out / "infra/ansible/roles/workspace/tasks/main.yml"
    role.write_text(role.read_text() + LOCAL_EDIT)
    commit(out, "project edits")
    make(out, "remove-stack", f"STACK={STACK}", check=False)
    assert role.read_text().endswith(LOCAL_EDIT)
    assert_absent(out, STACK, ".github/workflows/ansible-project.yml")


# --- project.py: what it refuses ---


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return populate(tmp_path)


def test_the_populated_project_names_no_host(tree: Path) -> None:
    """The control for the test below: what may be named is."""
    look = tree / "playbooks/look.yml"
    plain = look.read_text()
    for delegate in (
        "localhost",
        '"{{ rack_controller }}"',
        "\"{{ groups['racks'][0] }}\"",
        "\"{{ hostvars[inventory_hostname]['ansible_host'] }}\"",
        "\"{{ peer | default('localhost') }}\"",
    ):
        look.write_text(f"{plain}      delegate_to: {delegate}\n")
        assert GATE.hard_coded(tree, KNOWN) == [], delegate
    look.write_text(plain)
    site = tree / "site.yml"
    for hosts in (
        "all",
        "localhost",
        "racks[0]",
        "racks:!racks",
        "[racks, localhost]",
        '"{{ on }}"',
    ):
        text = FILES["site.yml"].replace("hosts: racks", f"hosts: {hosts}")
        site.write_text(text)
        assert GATE.hard_coded(tree, KNOWN) == [], hosts
    site.write_text(FILES["site.yml"])
    verify = tree / "molecule/racks/verify.yml"
    replace(verify, "hosts: racks", "hosts: rack-one")  # a scenario may name its own targets
    assert GATE.hard_coded(tree, KNOWN) == []


@pytest.mark.parametrize(
    ("path", "old", "new", "found"),
    [
        ("site.yml", "hosts: racks", "hosts: north.example.invalid", "site.yml:3: the host north"),
        ("site.yml", "hosts: racks", "hosts: racks:!rack-one", "site.yml:3: the host rack-one"),
        ("site.yml", "hosts: racks", "hosts: [racks, rack-one]", "site.yml:3: the host rack-one"),
        # a host that nobody has heard of: what is not permitted is refused, not what is known
        ("site.yml", "hosts: racks", "hosts: another.example.invalid", "site.yml:3: `hosts` is no"),
        ("site.yml", "hosts: racks", "hosts: 198.51.100.7", "site.yml:3: `hosts` is no"),
        ("site.yml", "hosts: racks", "hosts: rack*", "site.yml:3: `hosts` is no"),
        ("site.yml", "hosts: racks", "hosts: racks,typo", "site.yml:3: `hosts` is no"),
        (
            "site.yml",
            "hosts: racks",
            "hosts: \"{{ on | default('another') }}\"",
            "site.yml:3: `hosts` is no",
        ),
        *(
            (
                "roles/page/tasks/main.yml",
                '    mode: "0644"\n',
                f'    mode: "0644"\n  {line}\n',
                f"roles/page/tasks/main.yml:7: `{line.split(':')[0]}` is no variable",
            )
            for line in (
                "delegate_to: another.example.invalid",
                "delegate_to: 198.51.100.7",
                "delegate_to: racks",
                "delegate_to: \"{{ 'another' }}\"",
                'delegate_to: "{{ peer }}.example.invalid"',
                "delegate_to: \"{{ hostvars['another'].inventory_hostname }}\"",
            )
        ),
        (
            "roles/page/tasks/main.yml",
            '    mode: "0644"\n',
            '    mode: "0644"\n  vars:\n    ansible_host: 198.51.100.7\n',
            "roles/page/tasks/main.yml:8: `ansible_host` is no variable",
        ),
        (
            "playbooks/look.yml",
            "      ansible.builtin.ping:\n",
            "      ansible.builtin.add_host:\n        name: another.example.invalid\n",
            "playbooks/look.yml:8: `name` is no variable",
        ),
        (
            "molecule/racks/verify.yml",
            "  hosts: racks\n",
            "  hosts: north.example.invalid\n",
            "molecule/racks/verify.yml:3: the host north.example.invalid",
        ),
        (
            "molecule/racks/verify.yml",
            "  hosts: racks\n",
            "  hosts: another.example.invalid\n",
            "molecule/racks/verify.yml:3: `hosts` is no",
        ),
        (
            "molecule/racks/molecule.yml",
            "      rack-one:\n",
            "      rack-one:\n        ansible_host: 198.51.100.7\n",
            "molecule/racks/molecule.yml:25: `ansible_host` is no variable",
        ),
        (
            "molecule/racks/converge.yml",
            "../../site.yml",
            "../../../elsewhere.yml",
            "molecule/racks/converge.yml:3: `import_playbook` is no play",
        ),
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


GIT = "https://example.invalid/c.git"
COMMIT = "a" * 40


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "community.general", "version": "12.1.0"},
        {"name": "community.general", "version": "12.1.0", "type": "galaxy"},
        {"name": "community.general", "version": "12.1.0", "source": "https://example.invalid/"},
        {"name": GIT, "type": "git", "version": COMMIT},
        {"name": "git@example.invalid:me/c.git", "version": COMMIT},
        {"name": f"git+{GIT}#/collections/c/", "version": COMMIT},
        {"name": "me.c", "source": GIT, "type": "git", "version": COMMIT},
    ],
)
def test_a_collection_at_one_version_is_taken(tree: Path, entry: dict[str, str]) -> None:
    path = tree / "requirements.yml"
    path.write_text(yaml.safe_dump({"collections": [entry]}))
    assert GATE.requirements(tree) == path


@pytest.mark.parametrize(
    ("entry", "says"),
    [
        ({"name": "community.general", "version": ">=12.1.0"}, "version is not one version"),
        ({"name": "community.general", "version": "*"}, "version is not one version"),
        ({"name": "community.general", "version": 12.1}, "version is no text"),
        ({"name": "community.general"}, "version is no text"),
        ({"version": "12.1.0"}, "name is no text"),
        ("community.general", "is not pinned"),
        ("community.general:12.1.0", "is not pinned"),
        (["community.general"], "is no mapping"),
        ({"name": GIT, "type": "git", "version": "main"}, "version is no commit"),
        ({"name": GIT, "type": "git", "version": "1.2.3"}, "version is no commit"),
        ({"name": GIT, "version": "1.2.3"}, "version is no commit"),
        ({"name": f"git+{GIT}", "version": "1.2.3"}, "version is no commit"),
        ({"name": "git@example.invalid:me/c", "version": "1.2.3"}, "version is no commit"),
        ({"name": "me.c", "source": GIT, "version": "1.2.3"}, "version is no commit"),
        # ansible-galaxy takes the version from behind the comma, whatever `version` says
        ({"name": f"{GIT},main", "version": COMMIT}, "name has a comma"),
        ({"name": f"{GIT},main", "type": "git", "version": COMMIT}, "name has a comma"),
        (
            {"name": "me.c", "source": f"{GIT},main", "type": "git", "version": COMMIT},
            "has a comma",
        ),
        ({"name": "me.c,1.0.0", "version": "1.2.3"}, "name has a comma"),
        ({"name": "https://example.invalid/c.tar.gz", "version": "1.2.3"}, "name is neither"),
        ({"name": "me.c", "source": "./c", "type": "dir", "version": "1.2.3"}, "type is neither"),
        ({"name": "me.c", "version": "1.2.3", "include": "more.yml"}, "may hold name, version"),
        ({"name": f"https://me:{MARKER}@example.invalid/c.git", "version": COMMIT}, "a login"),
        ({"name": f"https://{MARKER}@example.invalid/c.git", "version": COMMIT}, "a login"),
    ],
)
def test_a_collection_that_could_be_another_one_tomorrow_is_refused(
    tree: Path, entry: object, says: str
) -> None:
    good = {"name": "community.general", "version": "12.1.0"}
    (tree / "requirements.yml").write_text(yaml.safe_dump({"collections": [good, entry]}))
    with pytest.raises(GATE.ProjectError) as refused:
        GATE.requirements(tree)
    assert "requirements.yml: collections[1]" in str(refused.value)
    assert says in str(refused.value)
    assert MARKER not in str(refused.value)


@pytest.mark.parametrize(
    ("written", "says"),
    [
        ("packages:\n  - name: a.b\n    version: 1.2.3\n", "1 other key"),
        ("- name: a.b\n  version: 1.2.3\n", "requirements.yml is no mapping"),
        ("collections: {a.b: 1.2.3}\n", "collections is no list"),
        ("roles:\n  - src: a.b\n", "`collections:` only"),
        (f"collections: [{MARKER}\n", "requirements.yml:2:1 is no valid YAML"),
        (f"collections: *{MARKER}\n", "requirements.yml:1:14 is no valid YAML"),
    ],
)
def test_requirements_of_another_shape_are_refused(tree: Path, written: str, says: str) -> None:
    (tree / "requirements.yml").write_text(written)
    with pytest.raises(GATE.ProjectError) as refused:
        GATE.requirements(tree)
    assert says in str(refused.value)
    assert MARKER not in str(refused.value)


@pytest.mark.parametrize(
    "path",
    [
        "requirements.yaml",
        "collections.yml",
        "roles/requirements.yml",
        "molecule/racks/requirements.yml",
        "molecule/racks/collections.yml",
    ],
)
def test_requirements_in_another_file_are_refused(tree: Path, path: str) -> None:
    """Molecule would install its own, and the others would be passed over without a word."""
    (tree / path).write_text("collections: []\n")
    with pytest.raises(GATE.ProjectError, match=r"installs requirements\.yml only"):
        GATE.requirements(tree)


def test_two_files_of_requirements_are_refused(tree: Path) -> None:
    for path in (tree / "requirements.yml", tree / "collections" / "requirements.yml"):
        path.parent.mkdir(exist_ok=True)
        path.write_text("collections: []\n")
    with pytest.raises(GATE.ProjectError, match="keep one"):
        GATE.requirements(tree)


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("  - name: rack-one\n", "  - title: rack-one\n", "platforms[0].name is no text"),
        (
            "    groups: [racks]\n  - name: rack-two",
            "    groups: racks\n  - name: rack-two",
            "is no list",
        ),
        ("platforms:\n", "platform:\n", "platforms is no list"),
        (
            "  inventory:\n",
            "  inventory:\n    links: {hosts: ../../inventory}\n",
            "gives it other hosts",
        ),
        ("  inventory:\n", "  inventory:\n    hosts: {all: {}}\n", "gives it other hosts"),
        (
            "  name: ansible\n  inventory:",
            "  name: ansible\n  ansible_args: [-i, ../../inventory]\n  inventory:",
            "passes an inventory",
        ),
        ("prerun: false\n", "dependency: {name: shell, command: x}\n", "dependency may hold"),
        ("prerun: false\n", f"prerun: [{MARKER}\n", "is no valid YAML"),
    ],
)
def test_a_scenario_that_is_not_its_own_is_refused(
    tree: Path, old: str, new: str, says: str
) -> None:
    path = tree / "molecule/racks/molecule.yml"
    assert GATE.scenario(path, tree).platforms == {"rack-one", "rack-two"}
    path.write_text(path.read_text().replace(old, new, 1))
    with pytest.raises(GATE.ProjectError) as refused:
        GATE.scenario(path, tree)
    assert says in str(refused.value)
    assert MARKER not in str(refused.value)


def test_every_step_that_proves_something_runs(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The populated scenario's own test_sequence is `[syntax]`: the gate asks for each step."""
    ran: list[str] = []
    monkeypatch.setattr(GATE, "run", lambda *argv, cwd, env: ran.append(" ".join(argv)))
    assert "[syntax]" in (tree / "molecule/racks/molecule.yml").read_text()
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
    assert "MOLECULE_FILE" not in env
    # nor ansible.cfg's own inventory, for a tool that is not given one: a file without a host
    assert yaml.safe_load(Path(env["ANSIBLE_INVENTORY"]).read_text()) == {"all": {}}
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
    found = GATE.resolved(tree, {})
    assert set(found.hosts) == {"a.example.invalid", "b.example.invalid"}
    assert found.groups == {"all", "racks"}
    assert "planted-value" not in capsys.readouterr().out


@pytest.mark.parametrize("action", ["static", "lint"])
@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_a_program_that_fails_on_the_inventory_is_not_quoted(
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: str,
    stream: str,
) -> None:
    """Its messages quote lines and values. The error has the places in them, and nothing else."""
    hosts = tree / "inventory/hosts.yml"
    said = f"[ERROR]: bad value '{MARKER}'\nOrigin: {hosts}:5:3\n\n5   token: {MARKER}\n"
    said += f"in '{tree / 'site.yml'}', line 4, column 1\n"
    streams = {"stdout": "", "stderr": "", stream: said}
    done = GATE.subprocess.CompletedProcess([], 4, **streams)
    monkeypatch.setattr(GATE.subprocess, "run", lambda *_, **__: done)
    monkeypatch.setattr("sys.argv", ["project.py", str(tree), action])
    assert GATE.main() == 1
    out, err = capsys.readouterr()
    assert MARKER not in out + err
    assert "inventory/hosts.yml:5:3" in err
    assert "site.yml:4:1" in err
    assert "run it yourself" in err


@pytest.mark.parametrize(
    "path",
    [
        "inventory/hosts.yml",
        "inventory/group_vars/racks.yml",
        "site.yml",
        "roles/page/tasks/main.yml",
        "roles/workspace/defaults/main.yml",
        "molecule/racks/molecule.yml",
        "molecule/racks/verify.yml",
    ],
)
def test_a_file_that_is_no_yaml_is_named_and_not_quoted(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], path: str
) -> None:
    (tree / path).write_text(f"---\nkey: *{MARKER}\ntoken: [{MARKER}\n")
    listed = {"_meta": {"hostvars": {}}, "racks": {"hosts": ["north.example.invalid"]}}
    done = GATE.subprocess.CompletedProcess([], 0, stdout=json.dumps(listed), stderr="")
    monkeypatch.setattr(GATE.subprocess, "run", lambda *_, **__: done)
    monkeypatch.setattr("sys.argv", ["project.py", str(tree), "static"])
    assert GATE.main() == 1
    out, err = capsys.readouterr()
    assert re.search(rf"{re.escape(path)}:\d+:\d+ is no valid YAML", err)
    assert MARKER not in out + err


@pytest.mark.parametrize(
    ("listed", "says"),
    [
        (f"{{{MARKER}", "is no JSON"),
        (json.dumps([MARKER]), "is no mapping"),
        (json.dumps({"_meta": {"hostvars": {"a": MARKER}}}), "hostvars[0] is no mapping"),
        (json.dumps({"racks": {"hosts": MARKER}}), "group 0: hosts is no list"),
        (json.dumps({"racks": {"hosts": []}}), "resolves to no host"),
    ],
)
def test_an_inventory_of_another_shape_is_refused(
    tree: Path, monkeypatch: pytest.MonkeyPatch, listed: str, says: str
) -> None:
    done = GATE.subprocess.CompletedProcess([], 0, stdout=listed, stderr="")
    monkeypatch.setattr(GATE.subprocess, "run", lambda *_, **__: done)
    with pytest.raises(GATE.ProjectError) as refused:
        GATE.resolved(tree, {})
    assert says in str(refused.value)
    assert MARKER not in str(refused.value)


def test_ansible_lint_gets_the_names_and_no_value_of_the_inventory(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = {
        "_meta": {"hostvars": {"north.example.invalid": {"token": MARKER}}},
        "racks": {"hosts": ["north.example.invalid"]},
    }
    done = GATE.subprocess.CompletedProcess([], 0, stdout=json.dumps(listed), stderr="")
    monkeypatch.setattr(GATE.subprocess, "run", lambda *_, **__: done)
    given = tmp_path / "nobody.yml"
    GATE.lint(tree, {"ANSIBLE_INVENTORY": str(given)})
    groups = json.loads(given.read_text())["all"]["children"]
    assert groups == {"racks": {"hosts": {"rack-one": None, "rack-two": None}}}


def test_the_docs_say_which_ansible_stack_to_take(tmp_path: Path) -> None:
    """A4: the choice between the three, and how an adoption is taken back."""
    out = render(tmp_path / "p", stacks=[STACK])
    text = (out / "docs/template/ansible-project.md").read_text()
    table = text.partition("## Which Ansible stack")[2].partition("\n## ")[0]
    for stack in ("ansible", "deploy", STACK):
        assert f"| `{stack}` |" in table
    assert "git revert <commit>" in text
    assert "ansible_project_adopt=true" in text
    # what this stack leaves to others, and who has it
    left = text.partition("## What this does not do")[2].partition("\n## ")[0]
    for ticket in ("511", "513"):
        assert f"https://github.com/Richard-Lynch/template-core/issues/{ticket}" in left
