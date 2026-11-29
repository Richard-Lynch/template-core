"""Render, update and commit: the template driven through copier's API, as `copier copy` does."""

import shutil
import subprocess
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


def render(
    dst: Path,
    data: dict[str, object] | None = None,
    /,
    *,
    template: Path = TEMPLATE,
    vcs_ref: str | None = "HEAD",
    **answers: object,
) -> Path:
    """Render ``template`` into ``dst`` with the defaults plus ``data`` and ``answers``."""
    merged = {**DEFAULTS, **(data or {}), **answers}
    run_copy(str(template), dst, data=merged, vcs_ref=vcs_ref, defaults=True, quiet=True)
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
        for name in ("copier.yml", "template"):
            source = TEMPLATE / name
            if source.is_dir():
                shutil.copytree(source, path / name, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                path.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, path / name)
        repo = cls(path)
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
