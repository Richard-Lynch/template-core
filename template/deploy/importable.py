# managed by template-core
"""Refuse a checkout with files in deploy/ that git does not track and Python or ansible would load.

The devcontainer writes to the checkout, and `git diff` shows none of these: a `json.py` beside the
scripts, a module in `library/`. `make play` and `make deploy` run this before the script that reads
the credentials, as `python -I`, which itself looks for no module here. Compiled files in
`__pycache__/` are let through: PYTHONPYCACHEPREFIX has Python look elsewhere (stack.mk).
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOADED = {".py", ".pyc", ".so"}


def loadable(name: str) -> bool:
    """``name`` as git lists it. A link, and a repository in this one (`x/`), hide what they hold."""
    path = Path(name)
    if path.parent.name == "__pycache__" and path.suffix == ".pyc":
        return False
    return path.suffix in LOADED or name.endswith("/") or (ROOT / path).is_symlink()


def main() -> int:
    argv = ["git", "-C", str(ROOT), "ls-files", "--others", "-z", "--", "deploy"]  # the ignored too
    done = subprocess.run(argv, capture_output=True, check=False)
    if done.returncode != 0:
        print(f"importable: {done.stderr.decode(errors='replace').strip()}", file=sys.stderr)
        return 1
    names = done.stdout.decode(errors="surrogateescape").split("\0")
    found = sorted(ascii(name) for name in names if name and loadable(name))
    if found:
        print(
            "refused: git does not track these, and Python or ansible could load them beside the"
            f" credentials. Commit or remove them: {', '.join(found)}",
            file=sys.stderr,
        )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
