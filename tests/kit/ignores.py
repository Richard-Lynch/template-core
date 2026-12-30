"""What a generated repo's ignore files must hide from git, and what they must not.

https://github.com/Richard-Lynch/template-core/issues/516. The answer is git's own
(`git check-ignore`), and the files needn't exist.
"""

import os
import subprocess
from pathlib import Path

IGNORED = {
    "worktrees": [".claude/worktrees/agent/README.md"],
    "env variants": [".env", ".env.local", "db/.env", "python/.env.test", "web/.env.dev.local"],
    "local directories": ["logs/session.txt", "data/export.csv", "data/raw/export.csv"],
}
VISIBLE = {
    "examples": [".env.example", "db/.env.example", "web/.env.example"],
    "editor files": [".editorconfig", ".vscode/settings.json", ".vscode/extensions.json"],
    "lockfiles": [
        ".devcontainer/devcontainer-lock.json",
        "ansible/uv.lock",
        "deploy/uv.lock",
        "python/uv.lock",
        "web/pnpm-lock.yaml",
    ],
    "PURPOSE files": ["logs/PURPOSE.md", "data/PURPOSE.md"],
    "Copier rejections": [
        "Makefile.rej",
        "data/PURPOSE.md.rej",
        "db/.env.example.rej",
        "logs/PURPOSE.md.rej",
        "python/ruff.base.toml.rej",
        "web/package.json.rej",
    ],
}


def ignored(out: Path, path: str) -> bool:
    """Whether ``out``'s own rules, not the user's global ones, ignore ``path``."""
    own = ["-c", f"core.excludesFile={os.devnull}"]
    check = ["git", *own, "check-ignore", "--no-index", "-q", path]
    code = subprocess.run(check, cwd=out, check=False).returncode
    assert code in {0, 1}, f"git check-ignore could not answer for {path} in {out}: exit {code}"
    return code == 0


def assert_ignore_rules(out: Path) -> None:
    wrong = [
        f"{group}: {path} is {'visible' if hide else 'ignored'}"
        for groups, hide in ((IGNORED, True), (VISIBLE, False))
        for group, paths in groups.items()
        for path in paths
        if ignored(out, path) is not hide
    ]
    assert not wrong, f"{out}'s ignore files are wrong: {wrong}"
