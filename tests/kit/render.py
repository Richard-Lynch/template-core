"""Render, update and commit: the template driven through copier's API, as `copier copy` does."""

import atexit
import functools
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

import yaml
from copier import run_copy, run_update

from tests.kit import cheaper_copier  # ruff: ignore[unused-import] patches Jinja

TEMPLATE = Path(__file__).resolve().parents[2]
DEFAULTS: dict[str, object] = {"project_name": "demo-proj"}


def git(cwd: Path, *args: str) -> str:
    """Run git in ``cwd`` with a throwaway identity; its stdout."""
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def copy_template(dst: Path) -> Path:
    """The template's sources as they are on disk (copier.yml and template/), into ``dst``."""
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATE / "copier.yml", dst / "copier.yml")
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(TEMPLATE / "template", dst / "template", ignore=ignore)
    return dst


@functools.cache
def working_tree() -> Path:
    """A plain (not git) copy of the working tree: copier renders it without cloning the repo.

    One per test process; renders that need versions (updates) use a TemplateRepo instead.
    """
    root = Path(tempfile.mkdtemp(prefix="template-core-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    return copy_template(root / "template-core")


def render(
    dst: Path,
    data: dict[str, object] | None = None,
    /,
    *,
    template: Path | None = None,
    vcs_ref: str | None = None,
    **answers: object,
) -> Path:
    """Render ``template`` (default: the working tree) into ``dst`` with the defaults plus
    ``data`` and ``answers``."""
    merged = {**DEFAULTS, **(data or {}), **answers}
    source = template or working_tree()
    run_copy(str(source), dst, data=merged, vcs_ref=vcs_ref, defaults=True, quiet=True)
    return dst


def commit(cwd: Path, message: str = "commit") -> str:
    """Stage everything and commit (a repo is made on first use); the new HEAD."""
    if not (cwd / ".git").exists():
        git(cwd, "init", "--quiet", "--initial-branch=main")
    git(cwd, "add", "-A")
    git(cwd, "commit", "--quiet", "--no-verify", "--allow-empty", "-m", message)
    return git(cwd, "rev-parse", "HEAD").strip()


def update(
    dst: Path,
    data: dict[str, object] | None = None,
    /,
    *,
    vcs_ref: str | None = None,
    conflict: Literal["inline", "rej"] = "inline",
) -> Path:
    """`copier update` ``dst`` (committed) to ``vcs_ref`` (default: the newest tag)."""
    run_update(
        dst,
        data=data or {},
        vcs_ref=vcs_ref,
        conflict=conflict,
        defaults=True,
        overwrite=True,
        quiet=True,
    )
    return dst


def add_module(out: Path, name: str, kind: str, **data: str) -> Path:
    """Render ``python/scaffold/<kind>/`` into ``out`` as `dk module new NAME --kind KIND` does.

    The same ``--data`` (each a string: the repo's answers, lists as JSON) and the answers file that
    is never written. dk then registers a ``module.py`` (if the kind has one), records MODULE.md's
    ``scaffold:`` and runs Ruff; this leaves the rendered files as copier wrote them. Returns the
    module's directory.
    """
    answers = yaml.safe_load((out / ".copier-answers.yml").read_text())
    passed = {
        "name": name,
        "package_name": answers["package_name"],
        "stacks": json.dumps(answers["stacks"]),
        "kind": answers["kind"],
        "interfaces": json.dumps(answers["interfaces"]),
        **data,
    }
    run_copy(
        str(out / "python" / "scaffold" / kind),
        out / "python",
        data=passed,
        answers_file=".copier-answers.module.yml",
        defaults=True,
        quiet=True,
    )
    return out / "python" / "src" / answers["package_name"] / "modules" / name


class TemplateRepo:
    """A git copy of this template's working tree, to release versions of it in a test.

    copier renders a template from git: an update needs tagged versions, and the working tree may
    hold uncommitted changes, so tests release exactly what is on disk.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def snapshot(cls, path: Path) -> TemplateRepo:
        """The working tree as one commit, tagged v1.0.0."""
        repo = cls(copy_template(path))
        commit(path, "v1")
        git(path, "tag", "v1.0.0")
        return repo

    @classmethod
    def at(cls, path: Path, ref: str) -> TemplateRepo:
        """This repo's template as it was at commit ``ref``, as one commit tagged v1.0.0.

        For updates from an earlier layout (CI checks out the whole history).
        """
        path.mkdir(parents=True)
        archive = subprocess.run(
            ["git", "archive", ref, "copier.yml", "template"],
            cwd=TEMPLATE,
            check=True,
            capture_output=True,
        ).stdout
        subprocess.run(["tar", "-x", "-C", str(path)], input=archive, check=True)
        commit(path, "v1")
        git(path, "tag", "v1.0.0")
        return cls(path)

    def release_working_tree(self, version: str) -> str:
        """Replace the template with the working tree's, commit and tag ``version``."""
        shutil.rmtree(self.path / "template")
        copy_template(self.path)
        commit(self.path, version)
        git(self.path, "tag", version)
        return version

    def clone(self, path: Path) -> TemplateRepo:
        git(self.path.parent, "clone", "--quiet", str(self.path), str(path))
        return TemplateRepo(path)

    def release(self, version: str, edits: dict[str, str] | None = None) -> str:
        """Commit ``edits`` (path under template/ -> new text) and tag ``version``."""
        for rel, text in (edits or {}).items():
            target = self.path / "template" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        commit(self.path, version)
        git(self.path, "tag", version)
        return version

    def read(self, rel: str) -> str:
        return (self.path / "template" / rel).read_text()
