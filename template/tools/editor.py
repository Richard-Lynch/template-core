"""The environments VS Code uses, on the host and in the devcontainer: make them, check them.

managed by template-core.

    python3 tools/editor.py sync     each uv project's .venv, exactly as its uv.lock says
    python3 tools/editor.py check    what the editor finds there; exit 1 if it is not as locked

.vscode/settings.json is the one answer to which projects there are and which interpreter each has:
`<project>/.venv/bin/python`, a path that is the same on the host and in the devcontainer, in the
first checkout and in every worktree. What is there differs: on the host a venv of the checkout's
own (`make editor`), in the devcontainer this checkout's volume, mounted over it (compose.yaml).

`check` reads the settings the editor reads and asks the interpreters they name, so a green check is
about the environment in use, not about another one. It needs no credentials. Stdlib only; needs uv.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / ".vscode" / "settings.json"
PROJECTS = "python-envs.pythonProjects"
INTERPRETERS = ("python.defaultInterpreterPath", "ansible.python.interpreterPath")
WORKSPACE = "${workspaceFolder}/"
PYTHON = Path(".venv", "bin", "python")
SHOWN = ("ansible-core", "ansible-lint", "ruff", "pyrefly")
IN_DEVCONTAINER = os.environ.get("IN_DEVCONTAINER") == "1"
FIX = "run `make setup`" if IN_DEVCONTAINER else "run `make editor`"
# Run by the interpreter that is asked: where its environment is, and what is installed there.
PROBE = """
import importlib.metadata as m, json, platform, sys
have = {}
for name in sys.argv[1:]:
    try:
        have[name] = m.version(name)
    except m.PackageNotFoundError:
        have[name] = None
print(json.dumps({"prefix": sys.prefix, "python": platform.python_version(), "have": have}))
"""


class EditorError(Exception):
    """An environment the editor would use is missing or wrong; the message says which and why."""


@dataclass(frozen=True)
class Found:
    """What a project's interpreter says of itself."""

    prefix: Path
    python: str
    have: dict[str, str | None]


@dataclass(frozen=True)
class Settings:
    """What .vscode/settings.json says of Python."""

    projects: tuple[Path, ...]
    interpreters: dict[str, Path]  # by setting


def inside(value: object, setting: str) -> Path:
    """``value`` as a path in this checkout."""
    if not isinstance(value, str) or not value:
        msg = f".vscode/settings.json: {setting} is no path"
        raise EditorError(msg)
    path = Path(os.path.normpath(ROOT / value.removeprefix(WORKSPACE)))
    if not path.is_relative_to(ROOT) or "${" in value.removeprefix(WORKSPACE):
        msg = f".vscode/settings.json: {setting} is not a path in this checkout"
        raise EditorError(msg)
    return path


def read_settings() -> Settings:
    try:
        text = SETTINGS.read_text()
    except FileNotFoundError:
        msg = ".vscode/settings.json is gone: the editor would guess at an interpreter"
        raise EditorError(msg) from None
    try:
        found = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE))
    except ValueError as error:
        msg = f".vscode/settings.json is not JSON with whole-line comments: {error}"
        raise EditorError(msg) from None
    listed = found.get(PROJECTS) if isinstance(found, dict) else None
    if not isinstance(listed, list):
        msg = f".vscode/settings.json has no list {PROJECTS}"
        raise EditorError(msg)
    projects = [
        inside(entry.get("path") if isinstance(entry, dict) else None, PROJECTS) for entry in listed
    ]
    return Settings(
        projects=tuple(projects),
        interpreters={key: inside(found[key], key) for key in INTERPRETERS if key in found},
    )


def name(project: Path) -> str:
    return project.relative_to(ROOT).as_posix()


def uv(project: Path, *options: str) -> subprocess.CompletedProcess[str]:
    """`uv sync` for the project's own .venv, whatever environment this runs in."""
    if not shutil.which("uv"):
        msg = "no uv on PATH (https://docs.astral.sh/uv/): it makes the environments"
        raise EditorError(msg)
    for needed in ("pyproject.toml", "uv.lock"):
        if not (project / needed).is_file():
            hint = " (`make setup` writes a stack's; for a project of your own, `uv lock`)"
            msg = f"{name(project)}/{needed} is missing{hint if needed == 'uv.lock' else ''}"
            raise EditorError(msg)
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env["UV_PROJECT_ENVIRONMENT"] = str(project / ".venv")
    return subprocess.run(
        ["uv", "--directory", str(project), "sync", "--all-groups", *options],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def sync(project: Path) -> None:
    done = uv(project, "--locked")
    if done.returncode:
        msg = f"{name(project)}: uv could not install what uv.lock says:\n{done.stderr.strip()}"
        raise EditorError(msg)


def ask(project: Path) -> Found:
    """What the project's interpreter says, once it is the project's own and as locked."""
    python = project / PYTHON
    if not python.is_file():
        msg = f"{name(project)}: no interpreter at {name(python)}: {FIX}"
        raise EditorError(msg)
    done = subprocess.run(
        [str(python), "-c", PROBE, *SHOWN], capture_output=True, text=True, check=False
    )
    if done.returncode:
        msg = f"{name(project)}: {name(python)} does not run: {done.stderr.strip()}"
        raise EditorError(msg)
    said = json.loads(done.stdout)
    found = Found(prefix=Path(said["prefix"]), python=said["python"], have=said["have"])
    if found.prefix.resolve() != (project / ".venv").resolve():
        msg = f"{name(project)}: {name(python)} is an interpreter of {found.prefix}, not its own"
        raise EditorError(msg)
    locked = uv(project, "--frozen", "--check")
    if locked.returncode:
        msg = f"{name(project)}: .venv is not what uv.lock says; {FIX}:\n{locked.stderr.strip()}"
        raise EditorError(msg)
    return found


def ansible_config(project: Path) -> str:
    """The configuration file Ansible uses in ``project``: its own ansible.cfg if it has one."""
    done = subprocess.run(
        [str(project / ".venv" / "bin" / "ansible"), "--version"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
    said = re.search(r"^\s*config file = (.+)$", done.stdout, re.MULTILINE)
    if done.returncode or not said:
        msg = f"{name(project)}: `ansible --version` failed: {done.stderr.strip()}"
        raise EditorError(msg)
    own = project / "ansible.cfg"
    if own.is_file() and Path(said[1]).resolve() != own.resolve():
        msg = f"{name(project)}: Ansible uses the configuration {said[1]}, not {name(own)}"
        raise EditorError(msg)
    return said[1]


def check(project: Path) -> str:
    """One line on the project's environment."""
    found = ask(project)
    tools = [f"Python {found.python}"]
    tools += [f"{tool} {version}" for tool, version in found.have.items() if version]
    if found.have["ansible-core"]:
        tools.append(f"ansible config {ansible_config(project)}")
    return f"{name(project)}: {project / PYTHON}: {', '.join(tools)}"


def main(argv: list[str]) -> int:
    if argv not in (["sync"], ["check"]):
        print(__doc__, file=sys.stderr)
        return 2
    failed = 0
    try:
        settings = read_settings()
        for setting, path in settings.interpreters.items():
            if path not in [project / PYTHON for project in settings.projects]:
                msg = f".vscode/settings.json: {setting} is no .venv of a project in {PROJECTS}"
                raise EditorError(msg)
    except EditorError as error:
        print(f"editor.py: {error}", file=sys.stderr)
        return 1
    for project in settings.projects:  # each one, so that one run names all that is wrong
        try:
            if argv == ["sync"]:
                sync(project)
            else:
                print(check(project))
        except EditorError as error:
            print(f"editor.py: {error}", file=sys.stderr)
            failed = 1
    if not settings.projects:
        print("no Python project here: the editor needs no environment")
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
