"""Updates over released versions of this template: owned files follow, seeds and choices stick.

Each test releases versions of the working tree (tests/kit/render.py TemplateRepo) and takes them
with `copier update`, as Renovate's copier PRs and `make update` do. The ownership rules (plan §3,
S9) are pinned here: an example turned off never returns, a deleted seed stays deleted, `reseed`
restores it, and a stack arrives with its seeds only through `make add-stack`.
"""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.kit.answers import assert_answers, assert_no_conflicts, assert_one_answers_file
from tests.kit.docs import assert_docs_check
from tests.kit.files import (
    assert_absent,
    assert_changed_only,
    assert_exists,
    assert_line,
    assert_text,
    ca_check_script,
)
from tests.kit.gate import (
    assert_lint_clean,
    assert_warning_free,
    devcontainer_env,
    make,
    targets,
    web_setup,
)
from tests.kit.ignores import assert_ignore_rules, ignored
from tests.kit.render import TEMPLATE, TemplateRepo, commit, git, render, update
from tools.workflow_pins import constants, question_files

# Not in the local `make check`: slow, and few changes reach them (D156). CI runs them on every PR.
pytestmark = pytest.mark.update

HELLO = ("python/src/demo_proj/modules/hello", "python/tests/modules/hello")
HELLO_MODELS = "python/src/{{ package_name }}/modules/hello/domain/models.py"
# The python layer's files outside python/ (template/python/layer.toml `shared`), plus the answers.
PYTHON_SHARED = [
    "python/*",
    ".copier-answers.yml",
    ".claude/settings.json",
    ".claude/skills/template-deps/SKILL.md",
    ".claude/skills/template-module/SKILL.md",
    ".devcontainer/devcontainer.json",
    ".github/CODEOWNERS",
    ".github/repo-settings.json",
    ".github/rulesets/ci-python.json",
    ".github/workflows/image.yml",  # an app's, while `publish_image` is on (D206)
    ".github/workflows/python.yml",
    ".mcp.json",
    ".vscode/settings.json",  # the editor's projects
    "REPO.md",  # a seed: `dk stack` sets its stacks and index
    "compose.yaml",
    "docs/template/README.md",  # the layer docs index (D150)
    "docs/template/lifecycles.md",
    "docs/template/python.md",
    "renovate.json5",  # its ignorePaths gain the stack's owned files (#35)
    "REPO.md",  # its index (`make add-stack` runs `dk docs index`)
]
# The db layer's paths (template/db/layer.toml `shared`): with a python app, python/ too.
DB_SHARED = [
    "db/*",
    "python/*",
    ".copier-answers.yml",
    ".github/CODEOWNERS",
    "REPO.md",
    "compose.yaml",
    "docs/template/db.md",
    "docs/template/README.md",  # the layer docs index (D150)
    "docs/template/lifecycles.md",
    ".claude/skills/template-db-migrations/SKILL.md",
    "renovate.json5",
]
DB_FILES = (
    "db/services.yaml",
    "python/src/demo_proj/migrations/env.py",
    "python/src/demo_proj/migrations/versions/hello_0001_echoes.py",
    "python/src/demo_proj/modules/hello/adapters/db.py",
)
# db's seeds in python's seeded `common`: a reseed of db brings them, removing db deletes them.
DB_SEEDS = (
    "python/src/demo_proj/modules/common/adapters/db.py",
    "python/tests/modules/common/test_db.py",
)

WEB_HELLO = ("web/src/modules/hello",)
WEB_HELLO_FILE = "web/src/modules/hello/ui/HelloPage.tsx"
# The web layer's files outside web/ (template/web/layer.toml `shared`), plus the answers.
WEB_SHARED = [
    "web/*",
    ".copier-answers.yml",
    ".claude/skills/template-web/SKILL.md",
    "REPO.md",
    "docs/template/README.md",  # the layer docs index (D150)
    "docs/template/lifecycles.md",
    ".devcontainer/devcontainer.json",
    ".github/CODEOWNERS",
    ".github/rulesets/ci-web.json",
    ".github/workflows/web.yml",
    "compose.yaml",
    "docs/template/web.md",
    "renovate.json5",
]
ANSIBLE_SHARED = [
    "ansible/*",
    ".copier-answers.yml",
    "REPO.md",
    ".devcontainer/devcontainer.json",  # the editor's extensions
    ".github/CODEOWNERS",
    ".github/repo-settings.json",
    ".github/rulesets/ci-ansible.json",
    ".github/rulesets/tags.json",
    ".github/workflows/ansible-disclose.yml",
    ".github/workflows/ansible.yml",
    ".vscode/settings.json",  # the editor's projects
    "compose.yaml",  # the volume of the collection's environment
    "docs/template/README.md",
    "docs/template/ansible.md",
    "renovate.json5",
]
ANSIBLE_PROJECT_SHARED = [
    "ansible-project/*",
    "automation/*",
    ".copier-answers.yml",
    "REPO.md",
    ".github/CODEOWNERS",
    ".github/rulesets/ci-ansible-project.json",
    ".github/workflows/ansible-project.yml",
    "docs/template/README.md",
    "docs/template/ansible-project.md",
    "renovate.json5",
]
DEPLOY_SHARED = [
    "deploy/*",
    ".claude/settings.json",
    ".copier-answers.yml",
    "REPO.md",
    ".github/CODEOWNERS",
    ".github/actionlint.yaml",
    ".github/repo-settings.json",
    ".github/rulesets/ci-deploy.json",
    ".github/workflows/cd.yml",
    ".github/workflows/deploy.yml",
    ".github/workflows/runner-guards.yml",
    "docs/template/README.md",
    "docs/template/deploy.md",
    "renovate.json5",
]
# Per stack: a seed and an owned file that must arrive with it, and what it may change.
STACKS = {
    "ansible": (("ansible/galaxy.yml", "ansible/stack.mk"), ANSIBLE_SHARED),
    "ansible-project": (
        ("automation/site.yml", "automation/PURPOSE.md", "ansible-project/stack.mk"),
        ANSIBLE_PROJECT_SHARED,
    ),
    "deploy": (("deploy/deploy.toml", "deploy/stack.mk"), DEPLOY_SHARED),
    "python": (
        (
            "python/ruff.toml",
            "python/src/demo_proj/main.py",
            "python/stack.mk",
            "python/src/demo_proj/modules/hello/MODULE.md",
        ),
        PYTHON_SHARED,
    ),
    "web": (("web/eslint.config.js", "web/src/App.tsx", "web/stack.mk"), WEB_SHARED),
}


def released_project(repo: TemplateRepo, dst: Path, **answers: object) -> Path:
    """A project rendered from v1.0.0 of ``repo`` and committed, as after `copier copy`."""
    render(dst, template=repo.path, vcs_ref="v1.0.0", **answers)
    commit(dst, "copier copy")
    return dst


def test_owned_files_follow_and_seeded_files_stay(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    out = released_project(template_repo, tmp_path / "p")
    (out / "README.md").write_text("# mine\n")
    gitignore = out / ".gitignore"
    gitignore.write_text(gitignore.read_text() + "local-only/\n")
    commit(out, "project edits")
    bridge = template_repo.read("make/bridge.mk") + "\n# v1.1 marker\n"
    template_repo.release("v1.1.0", {"make/bridge.mk": bridge})

    update(out)

    assert_text(out / "make" / "bridge.mk", "# v1.1 marker")
    assert (out / "README.md").read_text() == "# mine\n"
    assert_text(out / ".gitignore", "local-only/")
    assert_no_conflicts(out)
    assert_one_answers_file(out)
    assert_answers(out, _commit="v1.1.0")


def test_regenerate_restores_owned_files_and_keeps_project_code(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """F4: `make regenerate` re-applies the template; seeds and project code stay (clean tree)."""
    out = released_project(template_repo, tmp_path / "p", stacks=[])
    owned = (out / "Makefile").read_text()
    (out / "Makefile").write_text(owned + "# a hand edit\n")
    (out / "README.md").write_text("# mine\n")
    (out / "docs" / "notes.md").write_text("# notes\n")
    output = make(out, "regenerate", check=False)
    assert "commit or stash" in output
    commit(out, "drifted")
    make(out, "regenerate")
    assert (out / "Makefile").read_text() == owned
    assert (out / "README.md").read_text() == "# mine\n"
    assert (out / "docs" / "notes.md").read_text() == "# notes\n"
    assert_answers(out, _commit="v1.0.0")


def test_update_args_reach_copier_only(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """`make update ARGS="-d reseed=[python]"` (v2.1.0's migration step) passes ARGS to copier,
    never to the gate's pytest: a command-line variable reaches every sub-make
    (https://github.com/Richard-Lynch/template-core/issues/189). The setup and gate sub-makes run
    dry (`make -n`), so their commands show what each tool would be given."""
    out = released_project(template_repo, tmp_path / "p", kind="library")
    (out / "python" / "changelog.d" / "README.md").unlink()
    commit(out, "drop the fragments seed")
    template_repo.release("v1.1.0", {"make/bridge.mk": template_repo.read("make/bridge.mk") + "\n"})

    output = make(out, "update", "ARGS=-d reseed=[python]", "MAKE=make -n")

    assert_exists(out, "python/changelog.d/README.md")  # copier got ARGS
    pytest = [line for line in output.splitlines() if " pytest" in line]
    assert pytest, f"the gate never reached pytest:\n{output}"
    assert not [line for line in pytest if "reseed" in line], pytest


def test_drift_fails_until_the_newest_release_is_taken(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """L4: `make drift` names a waiting release; once `copier update` takes it, it passes."""
    out = released_project(template_repo, tmp_path / "p", stacks=[])
    make(out, "drift")
    template_repo.release("v1.1.0", {"make/bridge.mk": template_repo.read("make/bridge.mk") + "\n"})
    output = make(out, "drift", check=False)
    assert "latest version is 1.1.0" in output
    assert "make update" in output
    update(out)
    commit(out, "take v1.1.0")
    make(out, "drift")


def test_an_example_turned_off_never_returns(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """Friction #2 / S9 (a): `make example-off` removes hello once, for good, with its registry
    lines and index entry. Its last step, the project's `make check`, needs the project's own venv:
    here it is swapped for `make lint` (the e2e runs the whole gate after the same steps)."""
    out = released_project(template_repo, tmp_path / "p")
    assert_exists(out, *HELLO)

    output = make(out, "example-off", "MAKE=true")

    assert_warning_free(output)
    assert_lint_clean(out)
    assert_absent(out, *HELLO)
    assert "hello" not in (out / "python/src/demo_proj/registry.py").read_text()
    assert "modules/hello" not in (out / "REPO.md").read_text()
    assert_answers(out, python_example=False, _commit="v1.0.0")  # the toggle only, no upgrade
    commit(out, "example off")
    changed = template_repo.read(HELLO_MODELS).replace('"hello"', '"hi"')
    template_repo.release("v1.1.0", {HELLO_MODELS: changed})

    update(out)

    assert_absent(out, *HELLO)
    assert_answers(out, python_example=False, _commit="v1.1.0")


def example_off_with(out: Path, alembic: str, *, check: bool = True) -> str:
    """`make example-off` where ``alembic``, a line of shell, stands in for `uv run alembic heads`:
    this repo's venv has no Alembic (the e2e runs the real one)."""
    uv = out.parent / "uv"
    uv.write_text(f"#!/bin/sh\n{alembic}\n")
    uv.chmod(0o755)
    return make(out, "example-off", "MAKE=true", f"UV={uv}", check=check)


def test_example_off_changes_nothing_if_alembic_can_t_load_the_revisions(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """A mistake in a revision of the project's is no reason to keep the example's: Alembic's own
    error says what to mend, before anything has changed."""
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "db"])
    output = example_off_with(out, "echo 'SyntaxError in mine.py' >&2; exit 1", check=False)
    assert "SyntaxError in mine.py" in output
    assert "kept" not in output
    assert git(out, "status", "--porcelain") == ""


@pytest.mark.parametrize("kept", [False, True])
def test_example_off_keeps_a_revision_the_project_builds_on(
    template_repo: TemplateRepo, tmp_path: Path, *, kept: bool
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/238: the example's revision goes, and
    comes back only if Alembic can't load the project's own without it. The next update leaves a
    kept one alone."""
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "db"])
    revision = "python/src/demo_proj/migrations/versions/hello_0001_echoes.py"
    before = (out / revision).read_text()

    output = example_off_with(out, f"test -f {revision}" if kept else "true")

    assert (out / revision).exists() == kept
    assert (f"kept {revision}" in output) == kept
    assert "true db-migrate" in output  # this checkout's database, which env.py takes hello out of
    assert_absent(out, *HELLO)
    commit(out, "example off")
    template_repo.release("v1.1.0", {"make/bridge.mk": template_repo.read("make/bridge.mk") + "\n"})
    update(out)
    assert_answers(out, python_example=False, _commit="v1.1.0")
    assert (out / revision).exists() == kept
    assert not kept or (out / revision).read_text() == before


def test_example_off_turns_webs_half_off_too(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/278: hello's web half was deleted but
    its answer stayed true. With both off, `make web-example-off` has nothing left to do."""
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "web"])
    assert_exists(out, *HELLO, *WEB_HELLO)

    output = make(out, "example-off", "MAKE=true")

    assert_warning_free(output)
    assert_absent(out, *HELLO, *WEB_HELLO)
    assert_answers(out, python_example=False, web_example=False, _commit="v1.0.0")
    assert_docs_check(out)
    commit(out, "example off")
    make(out, "web-example-off", "MAKE=true")
    assert git(out, "status", "--porcelain") == ""


def test_a_deleted_example_stays_deleted(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """S9 (b): with the toggle still on, a deleted owned example is not brought back."""
    out = released_project(template_repo, tmp_path / "p")
    git(out, "rm", "-r", "--quiet", *HELLO)
    commit(out, "drop hello")
    changed = template_repo.read(HELLO_MODELS).replace('"hello"', '"hi"')
    template_repo.release("v1.1.0", {HELLO_MODELS: changed})

    update(out)

    assert_absent(out, *HELLO)


def test_a_deleted_seed_stays_deleted_and_reseed_restores_it(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """S9 (f): seeds are written on copy; `-d reseed=[core]` restores a deleted one, edits kept."""
    out = released_project(template_repo, tmp_path / "p")
    (out / "README.md").unlink()
    (out / "AGENTS.md").write_text("# my rules\n")
    commit(out, "project edits")
    readme = template_repo.read("README.md.jinja") + "\nNew in v1.1.\n"
    template_repo.release("v1.1.0", {"README.md.jinja": readme})

    update(out)
    assert_absent(out, "README.md")
    commit(out, "v1.1.0")

    update(out, {"reseed": ["core"]})
    assert_text(out / "README.md", "New in v1.1.")
    assert (out / "AGENTS.md").read_text() == "# my rules\n"
    assert "reseed" not in (out / ".copier-answers.yml").read_text()


def test_a_stack_added_by_a_plain_update_lacks_its_seeds(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """Why `make add-stack` is the only way to add a stack: a bare update skips the seeds."""
    out = released_project(template_repo, tmp_path / "p", stacks=[])
    update(out, {"stacks": ["python"]}, vcs_ref="v1.0.0")
    assert_exists(out, "python/ruff.base.toml", "python/stack.mk")
    assert_absent(out, "python/ruff.toml", "python/src/demo_proj/main.py")


BEFORE_EDITOR = "v2.10.1"  # no .vscode/settings.json yet
OWN_SETTINGS = """{
  /* ours,
     from before the template had this file */
  "editor.rulers": [100,], // inline
  "files.exclude": {"**/*.pyc": true, "https://x/,]": true,},
}
"""


def editor_projects(out: Path) -> list[str]:
    """The projects tools/editor.py, which `make setup` ends with, reads in the settings."""
    script = "import editor; print(*[editor.name(p) for p in editor.read_settings().projects])"
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=out,
        env=os.environ | {"PYTHONPATH": str(out / "tools"), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_edited_editor_settings_survive_an_update(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/507: what VS Code accepts in the file,
    written into the template's own, is there after an update that changes the file, and is read."""
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "ansible"])
    settings = out / ".vscode" / "settings.json"
    text = settings.read_text().rstrip().removesuffix("}").rstrip()
    mine = OWN_SETTINGS.removeprefix("{\n").removesuffix("}\n")
    settings.write_text(f"{text},\n{mine}}}\n")
    commit(out, "settings of ours")
    source = ".vscode/settings.json.jinja"
    head = template_repo.read(source)
    template_repo.release("v1.1.0", {source: "// v1.1 marker\n" + head})

    update(out)

    assert_text(settings, "// v1.1 marker", mine)
    assert_no_conflicts(out)
    assert editor_projects(out) == ["python", "ansible"]


def test_editor_settings_from_before_the_template_s_survive(tmp_path: Path) -> None:
    """A repo that had the file first gets both in a conflict, which the check names; joined by
    hand, both are read."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_EDITOR)
    out = released_project(repo, tmp_path / "p", stacks=["python"])
    settings = out / ".vscode" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(OWN_SETTINGS)
    commit(out, "settings of ours")
    repo.release_working_tree("v1.1.0")

    update(out)

    mine = OWN_SETTINGS.removeprefix("{\n").removesuffix("}\n")
    assert_text(settings, mine, "python-envs.pythonProjects")
    with pytest.raises(AssertionError, match="has an update's conflict in it"):
        editor_projects(out)
    joined = re.sub(
        r"=======\n(//.*\n)*\{\n|^[<>]{7} .*\n", "", settings.read_text(), flags=re.MULTILINE
    )
    settings.write_text(joined)
    assert_text(settings, mine)
    assert editor_projects(out) == ["python"]


@pytest.mark.parametrize("rule", [".vscode/", ".vscode/settings.json"])
@pytest.mark.parametrize("stacks", [[], ["python"]], ids=["blank", "python"])
def test_a_repo_that_ignores_editor_settings_sets_up_without_them(
    tmp_path: Path, stacks: list[str], rule: str
) -> None:
    """https://github.com/code-is-magic/template-core/issues/632: the update writes the file, the
    repo's own rule keeps it out of the commit, and a checkout of that commit (CI's) has none. Its
    `make setup` ends with tools/editor.py all the same. The rule is the repo's to keep."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_EDITOR)
    out = released_project(repo, tmp_path / "p", stacks=stacks)
    ignore = out / ".gitignore"
    ignore.write_text(ignore.read_text() + f"{rule}\n")
    commit(out, "editor settings are each person's own here")
    repo.release_working_tree("v1.1.0")

    update(out)
    commit(out, "take v1.1.0")  # what git sees, as Renovate commits it

    assert_no_conflicts(out)
    assert ignore.read_text().endswith(f"{rule}\n")
    assert_exists(out, ".vscode/settings.json", "tools/editor.py")
    assert ".vscode" not in git(out, "ls-files")
    checkout = tmp_path / "ci"
    git(tmp_path, "clone", "--quiet", str(out), str(checkout))
    assert_absent(checkout, ".vscode")
    # `make setup`'s last steps (tests/test_editor.py has their order)
    for action in ("sync", "check"):
        done = subprocess.run(
            [sys.executable, "tools/editor.py", action],
            cwd=checkout,
            env=devcontainer_env(checkout),
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        assert "the repo's ignore rules keep it out of git" in done.stdout
    if not stacks:  # all of it: without a stack, setup installs nothing
        assert "keep it out of git" in make(checkout, "setup")


DESTINATIONS = ("publish_github_ansible", "publish_galaxy_ansible")


@pytest.mark.parametrize("rooted", [False, True], ids=["in-ansible", "at-the-root"])
@pytest.mark.parametrize("github", [True, False])
@pytest.mark.parametrize("galaxy", [True, False])
def test_a_collection_from_before_the_destinations_takes_them(
    tmp_path: Path, *, rooted: bool, github: bool, galaxy: bool
) -> None:
    """D211, from v2.8.0, whose one workflow waited for GALAXY_PUBLISH. The update alone turns
    nothing on, and says so where the variable was the switch; each answer brings its own job, and
    turned off again leaves nothing."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_PUBLISH_IMAGE)
    out = released_project(repo, tmp_path / "p", stacks=["ansible"])
    workflows = out / ".github" / "workflows"
    assert "GALAXY_PUBLISH" in (workflows / "ansible-release.yml").read_text()
    if rooted:
        for name in ("galaxy.yml", "meta", "plugins", "roles", "tests", "CHANGELOG.md"):
            (out / "ansible" / name).rename(out / name)
        with (out / "project.mk").open("a") as mine:
            mine.write("ANSIBLE_COLLECTION := .\n")
        commit(out, "at the root")
    repo.release_working_tree("v1.1.0")
    chosen: dict[str, object] = dict(zip(DESTINATIONS, (github, galaxy), strict=True))

    update(out, {name: True for name, on in chosen.items() if on})

    assert_no_conflicts(out)
    assert_answers(out, **chosen)
    jobs = {"publish-github": github, "immutable-release": github, "publish-galaxy": galaxy}
    assert_absent(out, ".github/workflows/ansible-release.yml")  # the old one, and no conflict
    release = workflows / "ansible-publish.yml"
    assert release.exists() is (github or galaxy)
    if release.exists():
        assert all((f"\n  {job}:\n" in release.read_text()) is on for job, on in jobs.items())
    assert ("retired-switch" in (workflows / "ansible.yml").read_text()) is not galaxy
    root = out if rooted else out / "ansible"
    assert f"collection.py {root} build --committed" in make(out, "-n", "ansible-release-build")
    commit(out, "take v1.1.0")

    update(out, dict.fromkeys(DESTINATIONS, False))

    assert_absent(out, ".github/workflows/ansible-publish.yml")
    assert_text(workflows / "ansible.yml", "retired-switch")
    assert_no_conflicts(out)


@pytest.mark.parametrize("stack", sorted(STACKS))
def test_add_stack_then_remove_stack(
    template_repo: TemplateRepo, tmp_path: Path, stack: str
) -> None:
    """L3 and L9: the stack arrives with its seeds and touches only its directory and `shared`."""
    out = released_project(template_repo, tmp_path / "p", stacks=[])
    core_only = sorted(git(out, "ls-files").split())
    arrives, shared = STACKS[stack]

    output = make(out, "add-stack", f"STACK={stack}")

    assert f"stack {stack}: added" in output
    assert_exists(out, *arrives)
    assert_answers(out, stacks=[stack])
    assert_line(out / "REPO.md", f"stacks: [{stack}]")  # dk keeps the seed in step
    assert_docs_check(out)  # so `make lint` passes as left
    assert_changed_only(out, shared)
    assert_no_conflicts(out)
    commit(out, f"add {stack}")

    refused = make(out, "add-stack", f"STACK={stack}", check=False)
    assert "already a stack here" in refused

    make(out, "remove-stack", f"STACK={stack}")
    assert_absent(out, stack)
    assert_line(out / "REPO.md", "stacks: []")
    assert_docs_check(out)
    commit(out, f"remove {stack}")
    assert sorted(git(out, "ls-files").split()) == core_only


def test_a_stack_just_added_is_linted_before_any_git_add(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/249: all of web/ is new to git after
    `make add-stack`, and `make lint`, part of its acceptance check (L3), took none of it."""
    out = released_project(template_repo, tmp_path / "p", stacks=[])
    make(out, "add-stack", "STACK=web")
    web_setup(out)  # as the rebuilt devcontainer's `make setup` does
    status = git(out, "status", "--porcelain")
    assert "?? web/" in status

    output = make(out, "lint")

    assert_warning_free(output)
    assert "(no files to check)Skipped" not in output.partition("prek_lint.py web/")[2], output
    bad = out / "web" / "src" / "bad.ts"
    bad.write_text("export const probe: any = 1;\n")
    output = make(out, "lint", check=False)
    assert "/web/src/bad.ts" in output
    assert "no-explicit-any" in output
    assert "web-lint] Error 1" in output
    assert git(out, "status", "--porcelain") == status


def test_the_web_example_turned_off_never_returns(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """S9 (a) for web: `make web-example-off` removes hello for good; App.tsx finds modules by
    glob, so nothing else names it. Its last step, `make check`, is swapped for `make lint` (the
    e2e runs the whole gate)."""
    out = released_project(template_repo, tmp_path / "p", stacks=["web"])
    assert_exists(out, *WEB_HELLO)

    output = make(out, "web-example-off", "MAKE=true")

    assert_warning_free(output)
    assert_lint_clean(out)
    assert_absent(out, *WEB_HELLO)
    assert_answers(out, web_example=False, _commit="v1.0.0")
    commit(out, "example off")
    changed = template_repo.read(WEB_HELLO_FILE).replace("'hello'", "'hi'")
    template_repo.release("v1.1.0", {WEB_HELLO_FILE: changed})

    update(out)

    assert_absent(out, *WEB_HELLO)
    assert_answers(out, web_example=False, _commit="v1.1.0")


def test_example_off_refuses_a_dirty_tree(template_repo: TemplateRepo, tmp_path: Path) -> None:
    out = released_project(template_repo, tmp_path / "p")
    (out / "README.md").write_text("# uncommitted\n")
    output = make(out, "example-off", check=False)
    assert "commit or stash" in output.lower()
    assert git(out, "status", "--porcelain") == " M README.md\n"
    assert_exists(out, *HELLO)


@pytest.mark.parametrize("target", ["add-stack", "remove-stack"])
def test_a_stack_change_refuses_a_dirty_tree(
    template_repo: TemplateRepo, tmp_path: Path, target: str
) -> None:
    out = released_project(
        template_repo, tmp_path / "p", stacks=[] if target == "add-stack" else ["python"]
    )
    (out / "README.md").write_text("# uncommitted\n")
    output = make(out, target, "STACK=python", check=False)
    assert "commit or stash them first" in output
    assert git(out, "status", "--porcelain") == " M README.md\n"


def test_add_db_to_a_python_app_then_remove_it(template_repo: TemplateRepo, tmp_path: Path) -> None:
    """L3/L9 for db: its seeds inside python's `common` arrive (re-included by the reseed), the
    project passes its lint, and removing it leaves the app as it was."""
    out = released_project(template_repo, tmp_path / "p")
    app_only = sorted(git(out, "ls-files").split())

    output = make(out, "add-stack", "STACK=db")

    assert "stack db: added" in output
    assert_line(out / "REPO.md", "stacks: [python, db]")
    assert_exists(out, *DB_FILES, *DB_SEEDS)
    assert_text(out / "compose.yaml", "db/services.yaml")
    assert_text(out / "REPO.md", "[`db/`](db/PURPOSE.md)")
    assert_answers(out, stacks=["python", "db"])
    assert_changed_only(out, DB_SHARED)
    assert_no_conflicts(out)
    assert_lint_clean(out)
    commit(out, "add db")

    make(out, "remove-stack", "STACK=db")
    # dk v0.5.0 also deletes db's seeds outside db/ (in python's `common`): they are as rendered.
    assert_absent(out, "db", *DB_FILES, *DB_SEEDS)
    assert_line(out / "REPO.md", "stacks: [python]")
    assert_lint_clean(out)
    commit(out, "remove db")
    assert sorted(git(out, "ls-files").split()) == app_only
    assert not git(out, "diff", "HEAD~2", "--stat")


# main just before #43 (D116): `make_client` in the seeded `common/adapters/http.py` (D77).
COMMON_HTTP_LAYOUT = "acf8f53419ff0d135c059fad7670236916775104"


def test_an_app_keeps_its_seeded_http_helper_beside_the_owned_one(tmp_path: Path) -> None:
    """D116 moved `make_client` to the owned `outbound/http.py`. An app from before keeps its seeded
    copy (seeds are never removed) and the two coexist: the update passes the project's lint."""
    repo = TemplateRepo.at(tmp_path / "template-core", COMMON_HTTP_LAYOUT)
    out = released_project(repo, tmp_path / "p", kind="app")
    seeded = (
        "python/src/demo_proj/modules/common/adapters/http.py",
        "python/tests/modules/common/test_http.py",
    )
    assert_exists(out, *seeded)
    assert_absent(out, "python/src/demo_proj/outbound")
    repo.release_working_tree("v1.1.0")

    update(out)
    commit(out, "take v1.1.0")

    assert_exists(
        out, *seeded, "python/src/demo_proj/outbound/http.py", "python/tests/test_outbound.py"
    )
    assert_exists(out, "python/scaffold/integration/copier.yml")
    assert_no_conflicts(out)
    make(out, "docs-index")  # as `make update` does: REPO.md gains its checks table (D141)
    assert_lint_clean(out)


# main just before #281: the seeded db.py gave DATABASE_URL a default and had no `AppSessions`.
DATABASE_URL_DEFAULT = "96d10285f7c8669c73ce6e7525f51cf5f244924c"


def test_a_kept_db_seed_works_with_the_restored_one_and_outlives_the_stack(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """A seed of db's the project kept is its code now. A reseed leaves it and restores the deleted
    test, which must import only what the old file has; removing db leaves it too, named."""
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "db"])
    kept, deleted = DB_SEEDS
    source = "template/" + kept.replace("demo_proj", "{{ package_name }}")
    old = git(TEMPLATE, "show", f"{DATABASE_URL_DEFAULT}:{source}")
    (out / kept).write_text(old)
    (out / deleted).unlink()
    commit(out, "an older db seed, and no test")

    update(out, {"reseed": ["db"]}, vcs_ref="v1.0.0")

    assert (out / kept).read_text() == old
    imported = {
        alias.name
        for node in ast.walk(ast.parse((out / deleted).read_text()))
        if isinstance(node, ast.ImportFrom)
        and node.module == "demo_proj.modules.common.adapters.db"
        for alias in node.names
    }
    defined = {getattr(node, "name", None) for node in ast.parse(old).body}
    assert imported
    assert imported <= defined
    commit(out, "reseed db")

    output = make(out, "remove-stack", "STACK=db")

    assert f"{kept}: edited, left" in output
    assert_exists(out, kept)
    assert_absent(out, "db", deleted)


# The last release before the required-checks block and changelog fragments (#116, #117).
BEFORE_CHECKS_BLOCK = "v2.0.5"


def test_an_update_from_before_the_checks_block_passes_after_docs_index(tmp_path: Path) -> None:
    """A library from before D141/D143 takes the release: the seeded REPO.md has no checks table,
    so `dk docs check` fails until `make docs-index` (which `make update` runs) inserts it; the
    fragments' seed arrives only with a reseed, and the old CHANGELOG header (a seed) stays."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_CHECKS_BLOCK)
    out = released_project(repo, tmp_path / "p", kind="library")
    changelog = (out / "python" / "CHANGELOG.md").read_text()
    repo.release_working_tree("v1.1.0")

    update(out)
    commit(out, "take v1.1.0")

    assert_no_conflicts(out)
    assert "dk:checks" not in (out / "REPO.md").read_text()
    stale = make(out, "lint-core", check=False)
    assert "no required-checks block" in stale
    assert_absent(out, "python/changelog.d/README.md")  # a seed: copier may leave the bare dir
    assert (out / "python" / "CHANGELOG.md").read_text() == changelog
    git(out, "update-ref", "refs/remotes/origin/main", "HEAD")  # as if pushed
    # no changelog.d/: the flow is off. As CI runs it: elsewhere a pushed commit is not looked at
    in_ci = devcontainer_env(out) | {"CI": "true"}
    assert "not in use" in make(out, "python-fragments", env=in_ci)

    make(out, "docs-index")
    assert_text(out / "REPO.md", "## Required checks", "<!-- dk:checks -->", "make check-core")
    assert_lint_clean(out)
    commit(out, "make docs-index")

    update(out, {"reseed": ["python"]})
    assert_exists(out, "python/changelog.d/README.md")
    assert (out / "python" / "CHANGELOG.md").read_text() == changelog


# main just before python/conftest.py came to every app (D179): only those with a database had it.
BEFORE_ROOT_CONFTEST = "87e2de6a023232db81b375d65f37adeb287edc7b"


@pytest.mark.parametrize("own", [False, True])
def test_a_root_conftest_arrives_and_never_replaces_the_projects_own(
    tmp_path: Path, *, own: bool
) -> None:
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_ROOT_CONFTEST)
    out = released_project(repo, tmp_path / "p")
    conftest = out / "python" / "conftest.py"
    assert not conftest.exists()
    if own:
        conftest.write_text('"""The project\'s own."""\n')
        commit(out, "a conftest of its own")
    repo.release_working_tree("v1.1.0")

    update(out)

    assert_text(conftest, "observability.LOCAL_ONLY")
    if own:  # both, for a person to merge: the hooks and CI refuse the markers
        assert_text(conftest, "The project's own.", "<<<<<<<", ">>>>>>>")
    else:
        assert_no_conflicts(out)


@pytest.mark.parametrize("version", ["v2.1.0", "v2.7.0"])
def test_a_check_on_a_stack_list_in_project_mk_survives_the_update(
    version: str, tmp_path: Path
) -> None:
    """D204: `project.mk` is the project's, so an update can't rename a list in it, and make says
    nothing about a list nobody reads: the project's check would drop out of the gate."""
    repo = TemplateRepo.at(tmp_path / "template-core", version)
    out = released_project(repo, tmp_path / "p", stacks=["python", "web"])
    own = "ifeq ($(IN_DEVCONTAINER),1)\nSTACK_CHECK += own-check\nown-check:\n\t@echo own\nendif\n"
    with (out / "project.mk").open("a") as project_mk:
        project_mk.write(own)
    commit(out, "the project's own check")
    assert "echo own" in make(out, "--dry-run", "check")
    repo.release_working_tree("v1.1.0")

    update(out)
    commit(out, "take v1.1.0")

    assert_no_conflicts(out)
    assert_exists(out, "make/core.mk", "python/stack.mk", "web/stack.mk")
    dry_run = make(out, "--dry-run", "check")
    for command in ("echo own", "gitleaks git", "pyrefly check", "exec vitest run"):
        assert command in dry_run, command


# main just before the weekly check stopped being `.github/workflows/drift.yml`.
BEFORE_TEMPLATE_DRIFT = "fb1b5b4f40a252f1dc4b3e6295cf13ab271ced57"
DRIFT = ".github/workflows/drift.yml"


def test_an_update_renames_the_drift_workflow(tmp_path: Path) -> None:
    """`make update` ends with the renamed caller and without the old one.
    https://github.com/Richard-Lynch/template-core/issues/423"""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_TEMPLATE_DRIFT)
    out = released_project(repo, tmp_path / "p", stacks=[])
    assert_exists(out, DRIFT)
    repo.release_working_tree("v1.1.0")

    make(out, "update", "MAKE=make -n")

    assert_no_conflicts(out)
    assert_exists(out, ".github/workflows/template-drift.yml")
    assert_absent(out, DRIFT)


def test_a_repo_keeps_a_drift_workflow_of_its_own(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """workflows-python's `drift.yml` is its product: taking the template, and then an update of
    it, leaves the file alone. https://github.com/Richard-Lynch/template-core/issues/423"""
    out = tmp_path / "p"
    own = "name: reusable drift\non:\n  workflow_call:\njobs: {}\n"
    (out / DRIFT).parent.mkdir(parents=True)
    (out / DRIFT).write_text(own)
    released_project(template_repo, out, stacks=[])
    assert (out / DRIFT).read_text() == own
    template_repo.release("v1.1.0", {"make/bridge.mk": template_repo.read("make/bridge.mk") + "\n"})

    make(out, "update", "MAKE=make -n")

    assert (out / DRIFT).read_text() == own
    assert_exists(out, ".github/workflows/template-drift.yml")


# The release before an app published its image (D206,
# https://github.com/Richard-Lynch/template-core/issues/483): what its release notes say an update
# does to each kind of repository, and how each declines.
BEFORE_PUBLISH_IMAGE = "v2.8.0"
IMAGE = ".github/workflows/image.yml"
OWN_PUBLISH = "name: our own publish\non:\n  push:\n    branches: [main]\njobs: {}\n"
DECLINE = "ARGS=-d publish_image=false"


def before_publish_image(tmp_path: Path, own: str | None = None) -> tuple[TemplateRepo, Path]:
    """An app of that release, with a workflow of its own at ``own``, and the release after."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_PUBLISH_IMAGE)
    out = released_project(repo, tmp_path / "p")
    assert_absent(out, IMAGE)
    if own:
        (out / own).write_text(OWN_PUBLISH)
        commit(out, "a publish workflow of its own")
    repo.release_working_tree("v1.1.0")
    return repo, out


def publishes(out: Path) -> bool:
    """Whether the repo has the template's workflow, its target and Renovate's exemption for it."""
    has = [
        "managed by template-core" in (out / IMAGE).read_text()
        if (out / IMAGE).exists()
        else False,
        "python-image" in targets(out),
        "workflows/image.yml" in (out / "renovate.json5").read_text(),
    ]
    assert len(set(has)) == 1, f"half of it arrived: {has}"
    return has[0]


def test_an_app_that_published_nothing_starts_to_with_the_update(tmp_path: Path) -> None:
    _, out = before_publish_image(tmp_path)

    make(out, "update", "MAKE=make -n")

    assert_no_conflicts(out)
    assert publishes(out)
    assert_answers(out, publish_image=True, image_platforms=["linux/amd64"])


def test_an_app_from_before_the_ca_certificates_takes_them_with_the_update(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/401: `python/Dockerfile` is owned, so
    an app of the release that broke in production has the fixed prod stage after `make update`.
    Its Dockerfile is then, byte for byte, the one a new app gets: the image that tests/test_e2e.py
    builds and makes TLS calls from is this app's too."""
    _, out = before_publish_image(tmp_path)
    dockerfile = Path("python") / "Dockerfile"
    assert "ca-certificates" not in (out / dockerfile).read_text()

    make(out, "update", "MAKE=make -n")

    assert_no_conflicts(out)
    ca_check_script(out / dockerfile)
    new = render(tmp_path / "new" / out.name)
    assert (out / dockerfile).read_text() == (new / dockerfile).read_text()


def test_an_app_that_declines_the_image_takes_the_update_without_it(tmp_path: Path) -> None:
    """Before updating, from the clean tree, with the version named: also what the release notes
    tell a repo to do in place of merging an automated update pull request."""
    _, out = before_publish_image(tmp_path)

    make(out, "update", "VERSION=v1.1.0", DECLINE, "MAKE=make -n")

    assert_no_conflicts(out)
    assert_absent(out, IMAGE)
    assert not publishes(out)
    assert_answers(out, publish_image=False)
    commit(out, "take v1.1.0")
    make(out, "update", "ARGS=--vcs-ref v1.1.0", "MAKE=make -n")  # and it stays declined
    assert not publishes(out)


def test_an_image_workflow_of_the_repos_own_becomes_a_conflict_to_resolve(tmp_path: Path) -> None:
    """Never replaced unseen and never kept unseen: both texts, for a person to choose from."""
    _, out = before_publish_image(tmp_path, own=IMAGE)

    make(out, "update", "MAKE=make -n", check=False)

    assert_text(out / IMAGE, "<<<<<<<", "name: our own publish", "name: image", ">>>>>>>")
    assert "python-image" in targets(out)


def test_an_image_workflow_of_the_repos_own_stays_when_the_repo_declines(tmp_path: Path) -> None:
    _, out = before_publish_image(tmp_path, own=IMAGE)

    make(out, "update", DECLINE, "MAKE=make -n")

    assert_no_conflicts(out)
    assert (out / IMAGE).read_text() == OWN_PUBLISH
    assert "python-image" not in targets(out)
    assert "workflows/image.yml" not in (out / "renovate.json5").read_text()


@pytest.mark.parametrize("declined", [False, True])
def test_a_publish_workflow_under_another_name_is_left_alone(
    tmp_path: Path, *, declined: bool
) -> None:
    """Nothing conflicts, so without the answer both publish from the next push: the release notes
    tell such a repo to decline until its own workflow is gone."""
    other = ".github/workflows/publish.yml"
    _, out = before_publish_image(tmp_path, own=other)

    make(out, "update", *([DECLINE] if declined else []), "MAKE=make -n")

    assert_no_conflicts(out)
    assert (out / other).read_text() == OWN_PUBLISH
    assert publishes(out) is not declined


def test_an_update_already_committed_is_declined_with_the_same_command(tmp_path: Path) -> None:
    """An app that took the update and published, then decides not to."""
    _, out = before_publish_image(tmp_path)
    make(out, "update", "MAKE=make -n")
    commit(out, "take v1.1.0")
    assert publishes(out)

    make(out, "update", DECLINE, "MAKE=make -n")

    assert_no_conflicts(out)
    assert_absent(out, IMAGE)
    assert not publishes(out)
    assert_answers(out, publish_image=False)


def stash(out: Path) -> subprocess.CompletedProcess[str]:
    """`git stash`, with an identity for its commits, whether or not git takes the tree."""
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    argv = ["git", *identity, "stash"]
    return subprocess.run(argv, cwd=out, capture_output=True, text=True, check=False)


def test_an_update_that_left_a_conflict_is_set_aside_and_then_declined(tmp_path: Path) -> None:
    """The steps docs/template/python.md gives a repo whose update is in its tree, uncommitted, with
    the conflict in its own image.yml and with work done since: `git add -A && git stash`, the
    update again with the answer off, and the work taken back out of the stash. Each step is needed:
    the update refuses the tree as it is, and so does a plain `git stash`."""
    _, out = before_publish_image(tmp_path, own=IMAGE)
    make(out, "update", "MAKE=make -n", check=False)
    assert_text(out / IMAGE, "<<<<<<<", ">>>>>>>")
    (out / "notes.md").write_text("written after the update\n")
    assert "dirty" in make(out, "update", DECLINE, "MAKE=make -n", check=False)
    refused = stash(out)
    assert refused.returncode != 0, "a tree with a conflict: git refuses to stash it"
    assert f"{IMAGE}: needs merge" in refused.stdout + refused.stderr

    git(out, "add", "-A")
    assert stash(out).returncode == 0
    assert git(out, "status", "--porcelain") == ""
    assert (out / IMAGE).read_text() == OWN_PUBLISH
    make(out, "update", DECLINE, "MAKE=make -n")

    assert_no_conflicts(out)
    assert (out / IMAGE).read_text() == OWN_PUBLISH
    assert "python-image" not in targets(out)
    assert_answers(out, publish_image=False, _commit="v1.1.0")
    git(out, "checkout", "stash@{0}", "--", "notes.md")
    assert (out / "notes.md").read_text() == "written after the update\n"
    assert "<<<<<<<" in git(out, "show", f"stash@{{0}}:{IMAGE}"), "the conflicted update is kept"


def rendered_files(out: Path) -> dict[str, str]:
    """Every file of a rendered project, without what an answers file says of its own render: where
    its template was, and the answers that the release before did not ask for."""
    own = (
        "_commit:",
        "_src_path:",
        "publish_image:",
        "publish_openartifact_ansible:",
        "macos_ansible:",
        *(f"{name}:" for name in DESTINATIONS),
    )
    found = {}
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        text = path.read_text(errors="replace")
        if path.name == ".copier-answers.yml":
            text = "".join(ln for ln in text.splitlines(keepends=True) if not ln.startswith(own))
        found[str(path.relative_to(out))] = text
    return found


# The files that got an ownership header, or a table of those without one, after this release
# (https://github.com/Richard-Lynch/template-core/issues/515).
BEFORE_HEADERS = "v2.11.0"
BEFORE_IGNORE_RULES = "v2.11.0"
COMMON = "python/src/demo_proj/modules/common"
SEEDED_LABELLED = (
    "ansible/plugins/filter/greeting.yml",
    "ansible/roles/hello/README.md",
    "ansible/roles/hello/defaults/main.yml",
    "ansible/roles/hello/meta/argument_specs.yml",
    "ansible/roles/hello/meta/main.yml",
    "python/src/demo_proj/__init__.py",
    "python/src/demo_proj/cli.py",
    "python/src/demo_proj/modules/__init__.py",
    f"{COMMON}/MODULE.md",
    f"{COMMON}/__init__.py",
    f"{COMMON}/adapters/__init__.py",
    f"{COMMON}/adapters/clock.py",
    f"{COMMON}/adapters/db.py",
    f"{COMMON}/domain/__init__.py",
    f"{COMMON}/ports/__init__.py",
    f"{COMMON}/ports/outbound.py",
    "python/tests/__init__.py",
    "python/tests/modules/__init__.py",
    "python/tests/modules/common/__init__.py",
    "python/tests/modules/common/test_clock.py",
    "python/tests/modules/common/test_db.py",
    "web/tsconfig.json",
)
OWNED_LABELLED = (
    "python/astgrep/rules/fastapi-route-needs-return-type.yml",
    "python/astgrep/rules/httpx-client-needs-timeout.yml",
    "python/astgrep/rules/no-any-param.yml",
    "python/astgrep/rules/suppression-needs-reason.yml",
    "python/astgrep/tests/httpx-client-needs-timeout-test.yml",
    "python/astgrep/tests/suppression-needs-reason-test.yml",
    "python/sgconfig.yml",
    "python/src/demo_proj/migrations/__init__.py",
    "python/src/demo_proj/migrations/script.py.mako",
    "python/src/demo_proj/migrations/versions/__init__.py",
    "python/src/demo_proj/migrations/versions/hello_0001_echoes.py",
)


# A path that later work changed, on purpose, for a repo that publishes no image: it is left out of
# the comparison below, with the pull request that changed it. Empty when the answer arrived.
CHANGED_SINCE: dict[str, str] = (
    dict.fromkeys(
        (
            "ansible/collection.py",
            "ansible/galaxy.yml",
            "ansible/stack.mk",
            "docs/template/ansible.md",
            ".github/workflows/ansible.yml",
            ".github/workflows/ansible-release.yml",
            "renovate.json5",
        ),
        "https://github.com/Richard-Lynch/template-core/issues/503 (a collection's destinations)",
    )
    | {
        ".devcontainer/stop-when-idle.sh": "https://github.com/Richard-Lynch/template-core/issues/574"
    }
    | {
        ".claude/settings.json": "https://github.com/Richard-Lynch/template-core/pull/534",
        ".claude/skills/template-friction/SKILL.md": "https://github.com/Richard-Lynch/template-core/pull/534",
        ".claude/skills/template-module/SKILL.md": "https://github.com/Richard-Lynch/template-core/pull/534",
        ".claude/skills/template-release/SKILL.md": "https://github.com/Richard-Lynch/template-core/pull/534",
        "docs/template/lifecycles.md": "https://github.com/Richard-Lynch/template-core/pull/534",
        "make/bridge.mk": "https://github.com/Richard-Lynch/template-core/pull/534",
        "python/stack.mk": "https://github.com/Richard-Lynch/template-core/pull/534",
        "tools/dev.py": "https://github.com/Richard-Lynch/template-core/issues/503 and https://github.com/Richard-Lynch/template-core/pull/534",
        "python/Dockerfile": "https://github.com/Richard-Lynch/template-core/issues/401",
        "docs/template/python.md": "https://github.com/Richard-Lynch/template-core/issues/401",
        "web/pnpm-workspace.yaml": "https://github.com/Richard-Lynch/template-core/pull/551",
        "db/services.yaml": "https://github.com/Richard-Lynch/template-core/issues/568",
        ".devcontainer/supervise.sh": "https://github.com/Richard-Lynch/template-core/issues/568",
        "web/services.yaml": "https://github.com/Richard-Lynch/template-core/issues/568",
        ".githooks/pre-commit": "https://github.com/Richard-Lynch/template-core/issues/590",
        ".githooks/pre-push": "https://github.com/Richard-Lynch/template-core/issues/590",
        "make/prek_lint.py": "https://github.com/Richard-Lynch/template-core/issues/590",
        "python/.pre-commit-config.yaml": "https://github.com/Richard-Lynch/template-core/issues/590",
        "web/.pre-commit-config.yaml": "https://github.com/Richard-Lynch/template-core/issues/590",
        ".github/rulesets/main.json": "https://github.com/code-is-magic/template-core/issues/550",
    }
    | dict.fromkeys(
        (
            ".copier-answers.yml",  # `ansible_project`, where it is asked
            ".devcontainer/Dockerfile",
            ".devcontainer/devcontainer.json",
            ".gitignore",
            ".pre-commit-config.yaml",
            ".vscode/settings.json",
            "Makefile",
            "REPO.md",
            "ansible/.python-version",
            "ansible/PURPOSE.md",
            "ansible/pyrefly.toml",
            "compose.yaml",
            "docs/template/core.md",
            "make/core.mk",
            "tools/PURPOSE.md",
            "tools/editor.py",
        ),
        "https://github.com/Richard-Lynch/template-core/issues/507 (the editor's environments)",
    )
    | dict.fromkeys(
        (
            "ansible/.gitignore",
            "ansible/collection_source.py",
            "deploy/PURPOSE.md",
            "deploy/collection_source.py",
            "deploy/play.py",
            "deploy/cd.py",
            "deploy/stack.mk",
            "docs/template/deploy.md",
        ),
        "https://github.com/Richard-Lynch/template-core/issues/523 (collection source)",
    )
    | dict.fromkeys(
        (
            ".github/workflows/core.yml",
            ".github/workflows/deploy.yml",
            ".github/workflows/docs.yml",
            ".github/workflows/python.yml",
            ".github/workflows/release.yml",
            ".github/workflows/runner-guards.yml",
            ".github/workflows/template-drift.yml",
            ".github/workflows/web.yml",
            "zizmor.yml",
        ),
        "https://github.com/Richard-Lynch/template-core/issues/510 (callers at a commit)",
    )
    | {
        "ansible/registry_fetch.py": (
            "https://github.com/Richard-Lynch/template-core/issues/579 (locked collection reader)"
        )
    }
    | dict.fromkeys(
        (*SEEDED_LABELLED, *OWNED_LABELLED, "docs/template/web.md"),
        "https://github.com/Richard-Lynch/template-core/issues/515 (ownership headers)",
    )
)
for path in (
    ".claude/skills/template-clean/SKILL.md",
    ".devcontainer/Dockerfile",
    "Makefile",
    "ansible/collection.py",
    "ansible/stack.mk",
    "compose.yaml",
    "deploy/stack.mk",
    "docs/template/core.md",
    "python/stack.mk",
    "tools/PURPOSE.md",
    "tools/dev.py",
    "tools/editor.py",
    "tools/protect_venv.py",
):
    issue = "https://github.com/Richard-Lynch/template-core/issues/569"
    CHANGED_SINCE[path] = f"{CHANGED_SINCE[path]} and {issue}" if path in CHANGED_SINCE else issue
CHANGED_SINCE |= dict.fromkeys(
    (
        "ansible/roles/hello/tasks/main.yml",
        *(
            f"ansible/extensions/molecule/default/{name}.yml"
            for name in ("converge", "molecule", "verify")
        ),
    ),
    "https://github.com/code-is-magic/template-core/issues/511",
)
EVERY_STACK = {
    "stacks": ["ansible", "deploy", "python", "db", "web"],
    "interfaces": ["rest", "mcp", "cli", "worker"],
    "features": ["data"],
    "has_docs": True,
}


@pytest.mark.parametrize(
    "answers",
    [
        {"publish_image": False},
        {"publish_image": False} | EVERY_STACK,
        {"kind": "library"},
        {"kind": "library", "publish_image": True},
        {"stacks": []},
    ],
    ids=["app", "app-with-every-stack", "library", "library-that-answers-yes", "no-python"],
)
def test_a_repo_that_publishes_no_image_renders_as_the_release_before_did(
    tmp_path: Path, answers: dict[str, object]
) -> None:
    """Byte for byte against the template at the release before the answer, not against this tree's
    own render with the answer on: a change that reached every render alike would show here."""
    before = TemplateRepo.at(tmp_path / "template-core", BEFORE_PUBLISH_IMAGE)
    asked_then = {name: value for name, value in answers.items() if name != "publish_image"}
    old = rendered_files(
        render(tmp_path / "old" / "demo-proj", asked_then, template=before.path, vcs_ref="v1.0.0")
    )
    new = rendered_files(render(tmp_path / "new" / "demo-proj", answers))
    # The transfer changed only the generator link in the seeded README (#602).
    # Keep checking the entire file, including its new URL, against the historical render.
    previous = "https://github.com/Richard-Lynch/template-core"
    assert old["README.md"].count(previous) == 1
    old["README.md"] = old["README.md"].replace(
        previous, "https://github.com/code-is-magic/template-core"
    )
    # D231 replaces just the tool source. Keep comparing every other byte of the file.
    manifest = "ansible/pyproject.toml"
    if manifest in old:
        previous_tool = 'git = "https://github.com/Richard-Lynch/ansible-devkit", tag = "v0.8.0"'
        assert old[manifest].count(previous_tool) == 1
        (pin,) = [c for c in constants(question_files()) if c.name == "ansible_devkit"]
        old[manifest] = old[manifest].replace(
            previous_tool,
            'git = "https://github.com/code-is-magic/devkit-core", '
            f'rev = "{pin.sha}", subdirectory = "ansible-tools"',
        )
    differing = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
    assert differing - CHANGED_SINCE.keys() == set(), (
        "a repo without an image no longer renders as it did at "
        f"{BEFORE_PUBLISH_IMAGE}: if that is the change's purpose, add the path to CHANGED_SINCE"
    )


def test_an_update_labels_owned_files_and_leaves_seeded_ones_alone(tmp_path: Path) -> None:
    """A seeded file is the project's from the first copy, so its new header reaches new projects
    only. An owned file gets its header beside an edit made here, with no conflict."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_HEADERS)
    out = released_project(repo, tmp_path / "p", **EVERY_STACK)
    edited = out / "python/astgrep/rules/no-any-param.yml"
    edited.write_text(edited.read_text() + "# ours\n")
    commit(out, "an edit to an owned file")
    before = {path: (out / path).read_text() for path in (*SEEDED_LABELLED, *OWNED_LABELLED)}
    repo.release_working_tree("v1.1.0")

    update(out)

    assert_no_conflicts(out)
    assert {path: (out / path).read_text() for path in SEEDED_LABELLED} == {
        path: before[path] for path in SEEDED_LABELLED
    }
    for path in OWNED_LABELLED:
        header, _, rest = (out / path).read_text().partition("\n")
        assert "managed by template-core" in header, path
        assert rest == before[path], path


@pytest.mark.parametrize("answers", [{"stacks": []}, EVERY_STACK], ids=["blank", "every-stack"])
def test_an_update_brings_the_ignore_rules_and_keeps_the_projects_own(
    tmp_path: Path, answers: dict[str, object]
) -> None:
    """In every ignore file the template owns; one of the additions takes back a rule it brings."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_IGNORE_RULES)
    out = released_project(repo, tmp_path / "p", **answers)
    ignore_files = [out / path for path in git(out, "ls-files", "*.gitignore").splitlines()]
    for path in ignore_files:
        path.write_text(path.read_text() + "local-only/\n!.env.shared\n")
    commit(out, "ignore rules of our own")
    repo.release_working_tree("v1.1.0")

    update(out)

    assert_no_conflicts(out)
    assert_ignore_rules(out)
    for path in ignore_files:
        assert path.read_text().endswith("local-only/\n!.env.shared\n"), path
        folder = path.parent.relative_to(out)
        assert ignored(out, str(folder / "local-only" / "file")), path
        assert not ignored(out, str(folder / ".env.shared")), path


def test_lint_fails_on_a_rejection_an_update_left(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """`make update ARGS="--conflict rej"` writes them, beside the file: in a stack's directory the
    core's hooks see them too, and beside files that an ignore rule makes an exception for. They are
    not added to git first."""
    owned = (
        "make/bridge.mk",
        "python/ruff.base.toml",
        "db/.env.example",
        "logs/PURPOSE.md",
        "data/PURPOSE.md",
    )
    out = released_project(template_repo, tmp_path / "p", stacks=["python", "db"])
    theirs = {path: template_repo.read(path) + "# theirs\n" for path in owned}
    for path in owned:
        (out / path).write_text((out / path).read_text() + "# ours\n")
    commit(out, "edits to owned files")
    template_repo.release("v1.1.0", theirs)

    update(out, conflict="rej")

    with pytest.raises(AssertionError, match="make lint-core failed") as failed:  # its exit status
        make(out, "lint-core")
    output = str(failed.value)
    assert "found copier rejection files" in output, output
    for path in owned:
        assert_exists(out, f"{path}.rej")
        assert f"{path}.rej" in output, output


BEFORE_COMMIT_PINS = "v2.11.0"
CALLERS = {
    f".github/workflows/{name}.yml"
    for name in ("core", "template-drift", "python", "web", "ansible", "deploy", "docs", "release")
}
OWN_CALLER = ".github/workflows/mine.yml"


def with_a_caller_of_its_own(repo: TemplateRepo, dst: Path) -> Path:
    out = released_project(repo, dst, **EVERY_STACK, kind="library")
    call = "Richard-Lynch/workflows-python/.github/workflows/python.yml@v4.0.1"
    (out / OWN_CALLER).write_text(f"on: push\njobs:\n  x:\n    uses: {call}\n")
    commit(out, "a caller of the project's own")
    return out


def test_an_update_moves_the_callers_from_the_tag_to_its_commit(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/510: a project's own caller stays."""
    repo = TemplateRepo.at(tmp_path / "template-core", BEFORE_COMMIT_PINS)
    out = with_a_caller_of_its_own(repo, tmp_path / "p")
    own = (out / OWN_CALLER).read_bytes()
    ours = re.compile(r"uses: Richard-Lynch/\S+@(.+)$", re.MULTILINE)
    before = {name: ours.findall((out / name).read_text()) for name in CALLERS}
    assert all(refs and all(ref.startswith("v") for ref in refs) for refs in before.values())
    repo.release_working_tree("v1.1.0")
    update(out)
    assert_no_conflicts(out)
    assert (out / OWN_CALLER).read_bytes() == own
    current = re.compile(r"uses: code-is-magic/\S+@(.+)$", re.MULTILINE)
    for name in CALLERS:
        refs = current.findall((out / name).read_text())
        assert len(refs) == len(before[name]), name
        assert all(re.fullmatch(r"[0-9a-f]{40} # v[0-9.]+", ref) for ref in refs), (name, refs)


def test_a_moved_pin_changes_only_the_commit_and_its_release(
    template_repo: TemplateRepo, tmp_path: Path
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/240, AC1: what Renovate's bump of one
    pair in the template brings a project."""
    out = with_a_caller_of_its_own(template_repo, tmp_path / "p")
    constants = template_repo.path / "template" / "copier.core.yml"
    pair = re.compile(
        r"(workflows_ref:\n.*\n  default: )(v\S+)"
        r"( .*\n.*\nworkflows_sha:\n.*\n  default: )(\w+)( # )\S+"
    )
    text = constants.read_text()
    found = pair.search(text)
    assert found is not None
    tag, sha, new = found[2], found[4], ("v99.0.0", "e" * 40)
    constants.write_text(pair.sub(rf"\g<1>{new[0]}\g<3>{new[1]}\g<5>{new[0]}", text, count=1))
    commit(template_repo.path, "a new release")
    git(template_repo.path, "tag", "v1.1.0")
    update(out)
    diff = git(out, "diff", "--unified=0", "--no-color")
    changed = set(git(out, "diff", "--name-only").split())
    assert changed == (CALLERS - {".github/workflows/web.yml"}) | {".copier-answers.yml"}
    lines = [ln for ln in diff.splitlines() if re.match(r"[-+](?![-+]{2} |_commit: )", ln)]
    gone = [ln[1:] for ln in lines if ln.startswith("-")]
    come = [ln[1:] for ln in lines if ln.startswith("+")]
    assert gone
    assert all(f"@{sha} # {tag}" in line for line in gone)
    assert come == [ln.replace(f"@{sha} # {tag}", f"@{new[1]} # {new[0]}") for ln in gone]


def test_an_existing_collection_opts_in_to_the_third_destination(tmp_path: Path) -> None:
    old = TemplateRepo.at(tmp_path / "release", "v2.10.1")
    repo = released_project(
        old, tmp_path / "project", stacks=["ansible"], publish_github_ansible=True
    )
    workflow = repo / ".github" / "workflows" / "ansible-publish.yml"
    before = workflow.read_text()
    (python,) = [c for c in constants(question_files()) if c.name == "workflows"]
    pinned = f"/devcontainer-run@{python.sha} # {python.tag}"
    want, moved = re.subn(r"/devcontainer-run@v\S+", pinned, before)  # by tag until v2.11.0
    assert moved == 2
    want = want.replace("Richard-Lynch/workflows-python/", f"{python.repo}/")
    old.release_working_tree("v1.1.0")
    update(repo)
    assert_no_conflicts(repo)
    assert workflow.read_text() == want, "only the shared action's reference changed"
    assert_answers(repo, publish_openartifact_ansible=False)
    commit(repo, "take the update")
    update(repo, {"publish_openartifact_ansible": True})
    assert_no_conflicts(repo)
    assert_text(workflow, "publish-openartifact:", "publish-github:")
    assert "publish-galaxy:" not in workflow.read_text()


def test_collection_update_moves_both_devkit_sources_together(tmp_path: Path) -> None:
    """An existing collection replaces both installs without changing the protected job."""
    old = TemplateRepo.at(tmp_path / "release", "v2.14.0")
    repo = released_project(old, tmp_path / "project", stacks=["ansible"])
    tools = repo / "ansible/pyproject.toml"
    guards = repo / ".github/workflows/runner-guards.yml"
    disclosure = repo / ".github/workflows/ansible-disclose.yml"
    trusted = disclosure.read_bytes()
    old_source = "github.com/Richard-Lynch/ansible-devkit"
    assert all(old_source in path.read_text() for path in (tools, guards))
    marker = repo / "project.mk"
    with marker.open("a") as f:
        f.write("\n# Preserve this collection's own targets.\n")
    kept = marker.read_bytes()
    commit(repo, "custom collection targets")
    old.release_working_tree("v1.1.0")
    update(repo)
    assert_no_conflicts(repo)
    (pin,) = [c for c in constants(question_files()) if c.name == "ansible_devkit"]
    assert all(old_source not in path.read_text() for path in (tools, guards))
    assert f"devkit-core@{pin.sha}#subdirectory=ansible-tools" in guards.read_text()
    assert f'rev = "{pin.sha}", subdirectory = "ansible-tools"' in tools.read_text()
    assert "name: runner guards (ansible-devkit)" in guards.read_text()
    assert disclosure.read_bytes() == trusted
    assert marker.read_bytes() == kept
