"""Render a sample project from the working tree into .render/<project_name> for inspection.

Usage: `make render ARGS="kind=library has_docs=false"` (key=value answers, values read as YAML).
"""

import shutil
import sys
from pathlib import Path

import yaml
from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> None:
    """Render with defaults plus the ``key=value`` answers in ``argv``."""
    answers: dict[str, object] = {"project_name": "sample"}
    for arg in argv:
        key, sep, value = arg.partition("=")
        if not sep:
            msg = f"expected key=value, got {arg!r}"
            raise SystemExit(msg)
        answers[key] = yaml.safe_load(value)
    dst = ROOT / ".render" / str(answers["project_name"])
    shutil.rmtree(dst, ignore_errors=True)
    run_copy(str(ROOT), dst, data=answers, vcs_ref="HEAD", defaults=True, quiet=True)
    print(dst)


if __name__ == "__main__":
    main(sys.argv[1:])
