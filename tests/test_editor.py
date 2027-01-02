"""The environments VS Code uses (.vscode/settings.json, tools/editor.py, `collection.py link`).

https://github.com/Richard-Lynch/template-core/issues/507. No docker, no network: the environments
are venvs of the interpreter the tests run on, and a stand-in for uv answers for the lock.
tests/test_e2e.py has the real ones, in the devcontainer and on the host.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import venv
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from tests.conftest import Project, params
from tests.kit.answers import answers
from tests.kit.files import load
from tests.kit.gate import clean_env, make
from tests.kit.render import render

ALL = params()
WORKSPACE = "${workspaceFolder}/"
# `uv sync`: --check says no when the environment lacks a file, as uv does for a lost package.
UV = """#!/bin/sh
echo "$UV_PROJECT_ENVIRONMENT $*" >> "$CALLS"
case "$*" in
  *--check*)
    [ -f "$UV_PROJECT_ENVIRONMENT/as-locked" ] || { echo "Would install 1 package" >&2; exit 1; };;
  *)
    [ ! -d "$UV_PROJECT_ENVIRONMENT/lib" ] || touch "$UV_PROJECT_ENVIRONMENT/lib/installed";;
esac
"""


def settings(out: Path) -> dict[str, object]:
    loaded = load(out / ".vscode" / "settings.json")
    assert isinstance(loaded, dict)
    return loaded


def listed(out: Path) -> list[str]:
    projects = settings(out)["python-envs.pythonProjects"]
    assert isinstance(projects, list)
    return [project["path"] for project in projects]


def environment(project: Path, *packages: str) -> Path:
    """A venv at the project's .venv that has ``packages`` (metadata alone), as locked."""
    venv.create(project / ".venv", symlinks=True)
    (project / ".venv" / "as-locked").touch()
    (site,) = (project / ".venv" / "lib").glob("python*/site-packages")
    for package in packages:
        name, version = package.split("==")
        info = site / f"{name.replace('-', '_')}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    return site


def ansible_command(project: Path, config: Path | None, of: Path | None = None) -> None:
    """The project's `ansible`, which runs the ansible-core of ``of`` (its own)."""
    command = project / ".venv" / "bin" / "ansible"
    (site,) = ((of or project) / ".venv" / "lib").glob("python*/site-packages")
    (site / "ansible").mkdir(exist_ok=True)
    command.write_text(
        f"#!/bin/sh\necho 'ansible [core 2.21.0]'\necho '  config file = {config}'\n"
        f"echo '  ansible python module location = {site}/ansible'\n"
    )
    command.chmod(0o755)


type Editor = Callable[..., subprocess.CompletedProcess[str]]


def own_git() -> dict[str, str]:
    """The environment without the GIT_* of whoever runs the tests, and without the system's
    configuration: git then acts on the directory it is run in, by that directory's rules."""
    kept = {k: v for k, v in clean_env().items() if not k.startswith("GIT_")}
    return kept | {"GIT_CONFIG_NOSYSTEM": "1"}


@pytest.fixture
def editor(tmp_path: Path) -> Editor:
    """Runs a checkout's own tools/editor.py, with the stand-in for uv."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "uv").write_text(UV)
    (fake / "uv").chmod(0o755)

    def run(out: Path, action: str, **env: str) -> subprocess.CompletedProcess[str]:
        # editor.py asks git about the checkout it is in
        base = {k: v for k, v in own_git().items() if k != "IN_DEVCONTAINER"}
        path = {"PATH": f"{fake}{os.pathsep}{os.environ['PATH']}", "CALLS": str(tmp_path / "calls")}
        return subprocess.run(
            [sys.executable, "tools/editor.py", action],
            cwd=out,
            env=base | path | env,
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def own_project(out: Path) -> Path:
    """The populated fixture: a repo without a stack, with an Ansible project of its own."""
    render(out, stacks=[], ansible_project="automation")
    project = out / "automation"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
    (project / "uv.lock").write_text("version = 1\n")
    (project / "ansible.cfg").write_text("[defaults]\n")
    environment(project, "ansible-core==2.21.0", "ansible-lint==26.1.0")
    ansible_command(project, project / "ansible.cfg")
    return project


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_each_uv_project_has_one_interpreter_path_everywhere(project: Project) -> None:
    """The host and the devcontainer read the same setting, so it can only name a path both have."""
    want = [name for name in ("python", "ansible") if getattr(project, name)]
    assert listed(project.path) == want
    found = settings(project.path)
    paths = [f"{WORKSPACE}{name}/.venv/bin/python" for name in want]
    assert found.get("python.defaultInterpreterPath") == (paths[0] if paths else None)
    assert found.get("ansible.python.interpreterPath") == (
        f"{WORKSPACE}ansible/.venv/bin/python" if project.ansible else None
    )
    devcontainer = (project.path / ".devcontainer" / "devcontainer.json").read_text()
    assert "nterpreterPath" not in devcontainer  # the workspace's setting would win over it
    # the devcontainer has this checkout's volume at each of those paths, the one `make` fills
    compose = load(project.path / "compose.yaml")
    assert isinstance(compose, dict)
    volume = {"python": "venv", "ansible": "ansible-venv"}
    own = "${DEV_WORKSPACE:?run python3 tools/dev.py env}"
    nested = {name: mount for name, mount in volume.items() if name in want}
    volumes = compose["services"]["dev"]["volumes"]
    mounts = [v for v in volumes if isinstance(v, dict)]
    project_id = "${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}"
    for name, mount in nested.items():
        subpath = f"envs/{project_id}/{mount}"
        expected = {"type": "volume", "source": "uv-shared", "volume": {"subpath": subpath}}
        assert {**expected, "target": f"{own}/{name}/.venv"} in mounts
        assert {**expected, "target": f"/opt/{mount}"} in mounts
    assert [v["target"] for v in mounts if v["target"].endswith("/.venv")] == [
        f"{own}/{name}/.venv" for name in nested
    ]
    assert compose["volumes"]["uv-shared"] == {"external": True}
    if project.ansible:
        stack = (project.path / "ansible" / "stack.mk").read_text()
        assert "$(patsubst %/venv,%/ansible-venv,$(UV_PROJECT_ENVIRONMENT))" in stack
        # the host's uv takes the Python that the devcontainer has
        python = (project.path / "ansible" / ".python-version").read_text().strip()
        assert python == compose["services"]["dev"]["build"]["args"]["PYTHON_VERSION"]


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_setup_and_the_host_target_make_and_check_them(project: Project) -> None:
    setup = make(project.path, "--dry-run", "setup")
    assert (
        setup.index("editor.py sync")
        < setup.index("editor.py check")
        < setup.index("protect_venv.py")
    )
    if project.ansible:
        assert setup.index("sync --all-groups") < setup.index(" link")
    host = clean_env() | {"IN_DEVCONTAINER": "0"}
    steps = make(project.path, "--dry-run", "editor", env=host)
    assert "tools/dev.py run" not in steps  # it stays on the host
    order = ["editor.py sync", *(["collection.py"] if project.ansible else []), "editor.py check"]
    assert [steps.index(step) for step in order] == sorted(steps.index(step) for step in order)


def test_an_ansible_project_of_your_own(tmp_path: Path) -> None:
    out = render(tmp_path / "out", stacks=[], ansible_project="tools/automation")
    assert answers(out)["ansible_project"] == "tools/automation"
    assert listed(out) == ["tools/automation"]
    path = f"{WORKSPACE}tools/automation/.venv/bin/python"
    assert settings(out)["python.defaultInterpreterPath"] == path
    assert settings(out)["ansible.python.interpreterPath"] == path
    compose = (out / "compose.yaml").read_text()
    assert (
        "target: ${DEV_WORKSPACE:?run python3 tools/dev.py env}/tools/automation/.venv" in compose
    )
    assert "subpath: envs/${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}/venv" in compose
    assert "redhat.ansible" in (out / ".devcontainer" / "devcontainer.json").read_text()


@pytest.mark.parametrize("bad", ["../other", "/etc", "a/../b", "a b", ".hidden", "a/"])
def test_an_ansible_project_is_a_directory_of_the_repo(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ValueError, match="a directory below the repo's root"):
        render(tmp_path / "out", stacks=[], ansible_project=bad)


def test_check_says_what_the_editor_has(tmp_path: Path, editor: Editor) -> None:
    project = own_project(tmp_path / "out")
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 0, done.stderr
    python = ".".join(map(str, sys.version_info[:3]))
    for said in (
        f"{project}/.venv/bin/python: Python {python}",
        "ansible-core 2.21.0",
        "ansible-lint 26.1.0",
        f"ansible config {project}/ansible.cfg",
    ):
        assert said in done.stdout


def without_settings(out: Path, rule: str) -> Path:
    """The populated fixture as a git repo: .gitignore ends with ``rule``, the settings are gone."""
    own_project(out)
    ignore = out / ".gitignore"
    ignore.write_text(ignore.read_text() + rule)
    subprocess.run(["git", "init", "--quiet", str(out)], env=own_git(), check=True)
    (out / ".vscode" / "settings.json").unlink()
    return out


@pytest.mark.parametrize("action", ["sync", "check"])
@pytest.mark.parametrize("rule", [".vscode/\n", ".vscode/settings.json\n", "/.vscode/*\n"])
def test_a_repo_that_ignores_the_settings_needs_none(
    tmp_path: Path, editor: Editor, action: str, rule: str
) -> None:
    """https://github.com/code-is-magic/template-core/issues/632: such a repo's checkouts (CI's)
    never have the file, and `make setup` must pass there. Nothing is made or written."""
    out = without_settings(tmp_path / "out", rule)
    done = editor(out, action)
    assert done.returncode == 0, done.stderr
    assert "the repo's ignore rules keep it out of git" in done.stdout
    assert not (out / ".vscode" / "settings.json").exists()
    assert not (tmp_path / "calls").exists()  # uv was not asked


@pytest.mark.parametrize("action", ["sync", "check"])
@pytest.mark.parametrize(
    "how", ["no-rule", "a-person-s-rule", "another-repo-s-rule", "tracked", "no-repo"]
)
def test_settings_that_are_gone_for_another_reason_still_fail(
    tmp_path: Path, editor: Editor, action: str, how: str
) -> None:
    """Only the repo's own rule says that the file is meant to be absent: one person's ignore file
    for every repo doesn't, nor does the rule of another repo that the caller's environment names;
    a rule can't hide a file git tracks, and outside a repo there's none."""
    out = tmp_path / "out"
    home = tmp_path / "home"
    (home / "config" / "git").mkdir(parents=True)
    # git's own default place for a person's rules: no configuration names it
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config")}
    if how == "tracked":
        own_project(out)
        subprocess.run(["git", "init", "--quiet", str(out)], env=own_git(), check=True)
        add = ["git", "add", "--force", ".vscode/settings.json"]
        subprocess.run(add, cwd=out, env=own_git(), check=True)
        ignore = out / ".gitignore"
        ignore.write_text(ignore.read_text() + ".vscode/\n")
        (out / ".vscode" / "settings.json").unlink()
    else:
        without_settings(out, "")
    if how == "a-person-s-rule":
        (home / "config" / "git" / "ignore").write_text(".vscode/\n")
        asked = ["git", "check-ignore", "--quiet", ".vscode/settings.json"]
        # the premise, in the environment editor.py gets: git alone would call the file ignored
        assert subprocess.run(asked, cwd=out, env=own_git() | env, check=False).returncode == 0
    if how == "another-repo-s-rule":
        other = without_settings(tmp_path / "other", ".vscode/\n")
        env |= {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
        asked = ["git", "check-ignore", "--quiet", ".vscode/settings.json"]
        # the premise: with these, git answers for the other repo from any directory
        assert subprocess.run(asked, cwd=out, env=own_git() | env, check=False).returncode == 0
    if how == "no-repo":
        shutil.rmtree(out / ".git")
        env["GIT_CEILING_DIRECTORIES"] = str(tmp_path)
    done = editor(out, action, **env)
    assert done.returncode == 1
    assert ".vscode/settings.json is gone" in done.stderr
    # git's own words when it has no answer, and only then
    assert ("git could not say" in done.stderr) is (how == "no-repo"), done.stderr
    if how == "no-repo":
        assert "not a git repository" in done.stderr


def test_a_second_checkout_has_its_own(tmp_path: Path, editor: Editor) -> None:
    """The environment of one checkout is no answer for another."""
    first = own_project(tmp_path / "first")
    second = own_project(tmp_path / "second")
    done = editor(second.parent, "check")
    assert done.returncode == 0, done.stderr
    assert str(second) in done.stdout
    assert str(first) not in done.stdout
    shutil.rmtree(second / ".venv")
    (second / ".venv" / "bin").mkdir(parents=True)
    script = f'#!/bin/sh\nexec "{first}/.venv/bin/python" "$@"\n'
    (second / ".venv" / "bin" / "python").write_text(script)
    (second / ".venv" / "bin" / "python").chmod(0o755)
    done = editor(second.parent, "check")
    assert done.returncode == 1
    assert f"is an interpreter of {first}/.venv, not its own" in done.stderr


def tree(root: Path) -> dict[str, float]:
    return {str(path): path.lstat().st_mtime for path in root.rglob("*")}


@pytest.mark.parametrize("action", ["sync", "check"])
@pytest.mark.parametrize("link", ["", ".venv", ".venv/bin", ".venv/lib", ".venv/bin/python"])
def test_another_checkout_s_environment_is_neither_taken_nor_touched(
    tmp_path: Path, editor: Editor, link: str, action: str
) -> None:
    """A link, or a script in the interpreter's place, that leads into the first checkout."""
    first = own_project(tmp_path / "first")
    second = own_project(tmp_path / "second")
    there = second / link
    if link.endswith("python"):
        there.unlink()
        there.write_text(f'#!/bin/sh\nexec "{first}/.venv/bin/python" "$@"\n')
        there.chmod(0o755)
    else:
        shutil.rmtree(there)
        there.symlink_to(first / link)
    before = tree(first)

    done = editor(second.parent, action)

    assert done.returncode == 1, done.stdout
    assert "Traceback" not in done.stderr
    where = f"automation/{link}".rstrip("/")
    said = "not its own" if link.endswith("python") else f"{where} is a link"
    assert said in done.stderr
    assert not (tmp_path / "calls").exists()  # uv never ran
    assert tree(first) == before


def test_a_copied_checkout_s_ansible_is_not_its_own(tmp_path: Path, editor: Editor) -> None:
    """`cp -R` of a checkout: its Python is its own, and its `ansible` still starts the first's."""
    first = own_project(tmp_path / "first")
    second = own_project(tmp_path / "second")
    ansible_command(second, second / "ansible.cfg", of=first)
    done = editor(second.parent, "check")
    assert done.returncode == 1
    assert "automation: automation/.venv/bin/ansible runs the ansible-core of " in done.stderr


def test_sync_replaces_an_interpreter_that_does_not_run(tmp_path: Path, editor: Editor) -> None:
    """The ownership check asks it first: one that can't answer is for uv to make again, aloud."""
    project = own_project(tmp_path / "out")
    python = project / ".venv" / "bin" / "python"
    python.unlink()
    python.write_text("not a program")
    python.chmod(0o755)
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert "automation/.venv/bin/python does not run" in done.stderr
    assert "Traceback" not in done.stderr
    done = editor(tmp_path / "out", "sync")
    assert done.returncode == 0, done.stderr
    assert "automation/.venv/bin/python does not run" in done.stderr
    assert "--locked" in (tmp_path / "calls").read_text()


GOOD: dict[str, object] = {
    "prefix": "/x/.venv",
    "site": "/x/.venv/lib",
    "python": "3.14.0",
    "have": {"ansible-core": None, "ansible-lint": None, "ruff": None, "pyrefly": None},
}


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ("Python 3", "not JSON"),
        ("[]", "not an object"),
        (json.dumps({k: v for k, v in GOOD.items() if k != "prefix"}), "prefix"),
        (json.dumps({k: v for k, v in GOOD.items() if k != "have"}), "have"),
        (json.dumps(GOOD | {"python": 3}), "python"),
        (json.dumps(GOOD | {"prefix": "relative"}), "prefix"),
        (json.dumps(GOOD | {"site": None}), "site"),
        (json.dumps(GOOD | {"have": ["ruff"]}), "have"),
        (json.dumps(GOOD | {"have": {"ruff": "1"}}), "have"),
        (
            json.dumps(GOOD | {"have": dict.fromkeys(cast("dict[str, None]", GOOD["have"]), 1)}),
            "have",
        ),
    ],
    ids=[
        "no-json",
        "no-object",
        "no-prefix",
        "no-have",
        "python-type",
        "prefix-relative",
        "site-type",
        "have-type",
        "have-tools",
        "have-values",
    ],
)
def test_an_interpreter_s_answer_is_checked(
    tmp_path: Path, editor: Editor, answer: str, why: str
) -> None:
    project = own_project(tmp_path / "out")
    python = project / ".venv" / "bin" / "python"
    python.unlink()
    python.write_text(f"#!/bin/sh\ncat <<'END'\n{answer}\nEND\n")
    python.chmod(0o755)
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert f"automation: automation/.venv/bin/python gave no valid answer: {why}" in done.stderr
    assert "Traceback" not in done.stderr


def test_settings_as_vs_code_accepts_them_are_read(tmp_path: Path, editor: Editor) -> None:
    """Comments anywhere, trailing commas and a byte order mark; not what only looks like one."""
    own_project(tmp_path / "out")
    path = tmp_path / "out" / ".vscode" / "settings.json"
    mine = """{
  /* a block,
     of two lines */
  "files.exclude": {"**/*.pyc": true, "https://x/,]": true,}, // inline, with a "quote
  "terminal.title": "a \\\\" /* and */ ,
"""
    text = path.read_text()
    text = mine + text[text.index("{") + 1 :].rstrip().removesuffix("}").rstrip() + ", // last\n}\n"
    path.write_text(text, encoding="utf-8-sig")
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 0, done.stderr
    assert "automation/.venv/bin/python: Python " in done.stdout
    path.write_text(text.replace("*/", "", 1).replace("/* and */", ""))  # one that never ends
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert ".vscode/settings.json is not JSON with comments" in done.stderr


@pytest.mark.parametrize(
    ("where", "fix"), [({}, "make editor"), ({"IN_DEVCONTAINER": "1"}, "make setup")]
)
def test_an_absent_dependency_fails_and_says_what_to_run(
    tmp_path: Path, editor: Editor, where: dict[str, str], fix: str
) -> None:
    project = own_project(tmp_path / "out")
    (project / ".venv" / "as-locked").unlink()
    done = editor(tmp_path / "out", "check", **where)
    assert done.returncode == 1
    assert f"automation: .venv is not what uv.lock says; run `{fix}`" in done.stderr
    assert "Would install 1 package" in done.stderr
    shutil.rmtree(project / ".venv")
    done = editor(tmp_path / "out", "check", **where)
    assert done.returncode == 1
    assert f"automation: no interpreter at automation/.venv/bin/python: run `{fix}`" in done.stderr


def test_another_ansible_config_fails(tmp_path: Path, editor: Editor) -> None:
    project = own_project(tmp_path / "out")
    ansible_command(project, tmp_path / "elsewhere.cfg")
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert "not automation/ansible.cfg" in done.stderr


def test_sync_installs_the_lock_into_the_project_s_own_venv(tmp_path: Path, editor: Editor) -> None:
    """An environment setting does not change the host editor path."""
    project = own_project(tmp_path / "out")
    done = editor(tmp_path / "out", "sync", UV_PROJECT_ENVIRONMENT="/opt/venv")
    assert done.returncode == 0, done.stderr
    (call,) = (tmp_path / "calls").read_text().splitlines()
    assert call == f"{project}/.venv --directory {project} sync --all-groups --locked"
    (project / "uv.lock").unlink()
    done = editor(tmp_path / "out", "sync")
    assert done.returncode == 1
    assert "automation/uv.lock is missing" in done.stderr


def test_shared_mount_installs_through_uv_and_creates_relocatable_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location(
        "editor_shared_test", Path("template/tools/editor.py")
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    project = tmp_path / "project"
    project.mkdir()
    (project / ".venv").mkdir()
    (project / "pyproject.toml").touch()
    (project / "uv.lock").touch()
    shared = tmp_path / "shared"
    shared.symlink_to(project / ".venv", target_is_directory=True)
    fake = tmp_path / "uv"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(shared))
    monkeypatch.setattr(module, "IN_DEVCONTAINER", True)
    assert module.uv(project, "--locked").returncode == 0
    assert (tmp_path / "calls").read_text().splitlines() == [
        f"--directory {project} venv --relocatable {shared}",
        f"--directory {project} sync --all-groups --locked",
    ]
    monkeypatch.setattr(module, "IN_DEVCONTAINER", False)
    assert module.install_path(project) == project / ".venv"


@pytest.mark.parametrize(
    "case",
    [
        (True, "sync", True, False, ["sync", "venv", "sync"]),
        (True, "venv", True, False, ["venv"]),
        (True, "venv", False, False, ["venv"]),
        (True, "sync", False, False, ["sync"]),
        (True, "sync", True, True, ["sync", "venv"]),
        (False, "sync", True, False, ["sync"]),
    ],
    ids=[
        "sync-emptied",
        "venv-emptied",
        "venv-not-emptied",
        "not-emptied",
        "second-failure",
        "host",
    ],
)
def test_retry_only_an_emptied_shared_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[bool, str, bool, bool, list[str]],
) -> None:
    shared_mount, failure, empties, always, expected = case
    spec = importlib.util.spec_from_file_location(
        "editor_retry_test", Path("template/tools/editor.py")
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    project = tmp_path / "project"
    target = project / ".venv"
    target.mkdir(parents=True)
    (project / "pyproject.toml").touch()
    (project / "uv.lock").touch()
    (target / "bin").mkdir()
    (target / "bin" / "python").symlink_to(target / "missing-interpreter")
    if failure == "sync":
        (target / "pyvenv.cfg").touch()
    shared = tmp_path / "shared"
    shared.symlink_to(target, target_is_directory=True)
    fake = tmp_path / "uv"
    fake.write_text(
        "#!/bin/sh\n"
        'action="$3"\n'
        'echo "$action" >> "$CALLS"\n'
        'if [ "$ALWAYS" = 1 ] || { [ "$action" = "$FAILURE" ] && [ ! -f "$FAILED" ]; }; then\n'
        '  touch "$FAILED"\n'
        '  if [ "$EMPTIES" = 1 ]; then rm -rf "$UV_PROJECT_ENVIRONMENT/"*; fi\n'
        '  echo "failure on $action" >&2\n'
        "  exit 1\n"
        "fi\n"
        'if [ "$action" = venv ]; then touch "$UV_PROJECT_ENVIRONMENT/pyvenv.cfg"; fi\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("FAILED", str(tmp_path / "failed"))
    monkeypatch.setenv("FAILURE", failure)
    monkeypatch.setenv("EMPTIES", str(int(empties)))
    monkeypatch.setenv("ALWAYS", str(int(always)))
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(shared))
    monkeypatch.setattr(module, "IN_DEVCONTAINER", shared_mount)

    done = module.uv(project, "--locked")

    assert (tmp_path / "calls").read_text().splitlines() == expected
    recovered = shared_mount and failure == "sync" and empties and not always
    assert done.returncode == (0 if recovered else 1)
    if done.returncode:
        assert done.stderr.strip() == f"failure on {expected[-1]}"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda s: s | {"python.defaultInterpreterPath": "/usr/bin/python3"}, "not a path in this"),
        (lambda s: s | {"python.defaultInterpreterPath": WORKSPACE + "x/python"}, "is no .venv of"),
        (
            lambda s: s | {"python-envs.pythonProjects": [{"path": "../other"}]},
            "not a path in this",
        ),
        (lambda s: s | {"python-envs.pythonProjects": [{}]}, "is no path"),
        (lambda s: {}, "has no list python-envs.pythonProjects"),
    ],
    ids=["system", "no-project", "outside", "no-path", "no-list"],
)
def test_settings_that_leave_the_checkout_fail(
    tmp_path: Path, editor: Editor, change: Callable[[dict[str, object]], object], why: str
) -> None:
    own_project(tmp_path / "out")
    path = tmp_path / "out" / ".vscode" / "settings.json"
    path.write_text(json.dumps(change(settings(tmp_path / "out"))))
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert why in done.stderr
    path.unlink()
    done = editor(tmp_path / "out", "check")
    assert done.returncode == 1
    assert "settings.json is gone" in done.stderr


def linked(out: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [out / "ansible" / ".venv" / "bin" / "python", "ansible/collection.py", "ansible", "link"],
        cwd=out,
        capture_output=True,
        text=True,
        check=False,
    )


# Pyrefly as the editor runs it: on the project's own configuration, no option of ours.
def types(out: Path) -> subprocess.CompletedProcess[str]:
    pyrefly = shutil.which("pyrefly", path=str(Path(sys.executable).parent))
    assert pyrefly, "pyrefly is one of this repo's dev tools"
    return subprocess.run(
        [pyrefly, "check"], cwd=out / "ansible", capture_output=True, text=True, check=False
    )


def test_a_collection_s_imports_lead_to_its_code(tmp_path: Path) -> None:
    """Without the link the name exists only while Ansible runs, so a right import looked wrong."""
    out = render(tmp_path / "out", stacks=["ansible"])
    environment(out / "ansible")
    plugins = out / "ansible" / "plugins"
    (plugins / "module_utils").mkdir()
    (plugins / "module_utils" / "shared.py").write_text('def shared() -> str:\n    return "real"\n')
    name = "ansible_collections.richard_lynch.demo_proj.plugins.module_utils.shared"
    module = plugins / "filter" / "uses.py"
    module.write_text(f"from {name} import shared\n\nprint(shared())\n")
    before = types(out)
    assert before.returncode == 1
    assert f"Cannot find module `{name}`" in before.stdout + before.stderr

    done = linked(out)
    assert done.returncode == 0, done.stderr
    clean = types(out)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    ran = subprocess.run(
        [out / "ansible" / ".venv" / "bin" / "python", module],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout == "real\n"

    module.write_text(f"from {name.replace('shared', 'shraed')} import shared\n\nprint(shared())\n")
    wrong = types(out)
    assert wrong.returncode == 1
    assert "shraed` [missing-import]" in wrong.stdout + wrong.stderr


def test_a_renamed_collection_leaves_no_old_name(tmp_path: Path) -> None:
    out = render(tmp_path / "out", stacks=["ansible"])
    site = environment(out / "ansible")
    assert linked(out).returncode == 0
    assert linked(out).returncode == 0  # again: nothing in its own way
    home = site / "ansible_collections" / "richard_lynch"
    assert (home / "demo_proj" / "plugins").resolve() == out / "ansible" / "plugins"
    galaxy = out / "ansible" / "galaxy.yml"
    galaxy.write_text(galaxy.read_text().replace("name: demo_proj", "name: renamed"))
    assert linked(out).returncode == 0
    assert (home / "renamed" / "plugins").is_dir()
    assert not (home / "demo_proj" / "plugins").exists()
    # an installed copy would hide the checkout's code: said, not replaced
    galaxy.write_text(galaxy.read_text().replace("name: renamed", "name: copy"))
    (home / "copy" / "plugins").mkdir(parents=True)
    refused = linked(out)
    assert refused.returncode == 1
    assert "holds an installed richard_lynch.copy" in refused.stderr
    assert (home / "copy" / "plugins").is_dir()
