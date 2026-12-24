"""Run the prek hooks over every file git doesn't ignore, the ones not yet added included.

managed by template-core.

    python3 make/prek_lint.py <prek run's arguments...>    (each layer's lint, in the devcontainer)

`prek run --all-files` takes only the files git tracks, so a new one passed the gate and failed at
the commit hook. Here prek gets the tracked files as before (`--directory .`) and the new ones by
name, on stdin. Nothing writes to git's index. Standard library only.

prek sees that a hook rewrote a file through `git diff`, which leaves new files out, so a formatter
would fix one and pass. This compares them itself, and fails naming those that changed.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

NEW_FILES = ["git", "ls-files", "-z", "--others", "--exclude-standard"]
# --refresh: otherwise prek remembers for an hour which directories have hooks, missing a new one.
PREK = ["prek", "run", "--refresh", "--directory", ".", "--files0-from", "-"]


def digest(name: bytes) -> bytes | None:
    try:
        with Path(name.decode(errors="surrogateescape")).open("rb") as file:
            return hashlib.file_digest(file, "sha256").digest()
    except OSError:
        return None


def main(args: list[str]) -> int:
    listed = subprocess.run(NEW_FILES, stdout=subprocess.PIPE, check=False)
    if listed.returncode:  # git said why
        return listed.returncode
    # A nested repository or another worktree is listed as one directory: not this checkout's files.
    before = {name: seen for name in listed.stdout.split(b"\0") if name and (seen := digest(name))}
    code = subprocess.run([*PREK, *args], input=b"\0".join(before), check=False).returncode
    changed = [name for name, seen in before.items() if digest(name) != seen]
    if changed:
        print("Hooks changed these new files (not yet added to git); look, then run it again:")
        for name in changed:
            print(f"  {name.decode(errors='backslashreplace')}")
    return code or int(bool(changed))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:  # Ctrl-C, which reaches prek too
        sys.exit(130)
