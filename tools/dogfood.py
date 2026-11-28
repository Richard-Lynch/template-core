"""Copy the files this repo shares with every generated repo from a fresh render (D38).

Usage: `make dogfood` after changing any of them in template/. tests/test_repo.py fails until then.
"""

import shutil
import sys
import tempfile
from pathlib import Path

from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]
# Rendered as a library named like this repo: byte-identical in both places.
SHARED = (
    "Dockerfile",
    "make/bridge.mk",
    "tools/make_help.py",
    ".python-version",
    ".claude/settings.json",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    "tools/dev.py",
    "tools/repo.py",
    ".github/rulesets/tags.json",
)
ANSWERS = {"project_name": "template-python-app", "kind": "library"}


def render(dst: Path) -> Path:
    run_copy(str(ROOT), dst, data=ANSWERS, vcs_ref="HEAD", defaults=True, quiet=True)
    return dst


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = render(Path(tmp) / "p")
        for path in SHARED:
            shutil.copy2(out / path, ROOT / path)
            print(f"dogfood: {path}")


if __name__ == "__main__":
    sys.exit(main())
