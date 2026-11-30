"""Add or remove a stack: `make add-stack STACK=x`, `make remove-stack STACK=x`.

managed by template-core (moves into devkit-core's `dk` later). Stdlib only.

A stack is a directory switched on by the `stacks` answer, so both are a `copier update` with that
answer changed. Adding also passes `-d reseed=[x]`: seeded files are written on copy only, and this
is how the new stack's seeds arrive (S9) - `make add-stack` is the only way to add a stack. Both
refuse a dirty tree, so the change is one reviewable diff; removing deletes the stack's directory,
edits included. The dev container's config changes with the stacks, so the next `make` from the
host rebuilds it (tools/dev.py).
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANSWERS = ROOT / ".copier-answers.yml"


class StackError(Exception):
    """The request can't be carried out."""


def stacks() -> list[str]:
    """The `stacks` answer, read from the answers file copier writes (a block list)."""
    found = re.search(r"(?m)^stacks:\n((?:- .+\n)*)", ANSWERS.read_text())
    if found is None:
        found = re.search(r"(?m)^stacks: \[(.*)\]$", ANSWERS.read_text())
        return [s.strip() for s in found.group(1).split(",") if s.strip()] if found else []
    return [line.removeprefix("- ").strip() for line in found.group(1).splitlines()]


def require_clean() -> None:
    status = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=True, cwd=ROOT
    ).stdout
    if status.strip():
        msg = "the working tree has changes: commit or stash them first, so the stack is one diff"
        raise StackError(msg)


def update(new: list[str], *extra: str) -> None:
    listed = "[" + ", ".join(new) + "]"
    argv = ["copier", "update", "--defaults", "--data", f"stacks={listed}", *extra]
    if subprocess.run(argv, check=False, cwd=ROOT).returncode != 0:
        msg = "copier update failed (see above)"
        raise StackError(msg)


def add(stack: str) -> None:
    have = stacks()
    if stack in have:
        msg = f"{stack} is already a stack here ({', '.join(have)})"
        raise StackError(msg)
    require_clean()
    update([*have, stack], "--data", f"reseed=[{stack}]")
    print(f"stack {stack}: added. The next `make` on the host rebuilds the devcontainer.")


def remove(stack: str) -> None:
    have = stacks()
    if stack not in have:
        msg = f"{stack} is not a stack here ({', '.join(have) or 'none'})"
        raise StackError(msg)
    require_clean()
    update([s for s in have if s != stack])
    # What copier never rendered (python/uv.lock, say) goes too: it was committed, so git has it.
    shutil.rmtree(ROOT / stack, ignore_errors=True)
    print(f"stack {stack}: removed. The next `make` on the host rebuilds the devcontainer.")


def main(argv: list[str]) -> int:
    match argv:
        case ["add", stack]:
            add(stack)
        case ["remove", stack]:
            remove(stack)
        case [_]:
            print("STACK is required, e.g. make add-stack STACK=python", file=sys.stderr)
            return 2
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except StackError as error:
        sys.exit(f"stack.py: {error}")
