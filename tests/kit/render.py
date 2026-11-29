"""Render, update and commit: the template driven through copier's API, as `copier copy` does."""

import atexit
import functools
import shutil
import subprocess
import tempfile
from pathlib import Path

from copier import run_copy, run_update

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
    dst: Path, data: dict[str, object] | None = None, /, *, vcs_ref: str | None = None
) -> Path:
    """`copier update` ``dst`` (committed) to ``vcs_ref`` (default: the newest tag)."""
    run_update(dst, data=data or {}, vcs_ref=vcs_ref, defaults=True, overwrite=True, quiet=True)
    return dst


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
