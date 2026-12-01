"""Copier assertions: one answers file, the answers it holds, and no leftover conflict."""

from pathlib import Path

import yaml

ANSWERS = ".copier-answers.yml"
CONFLICT = ("<<<<<<< ", ">>>>>>> ")


def answers(out: Path) -> dict[str, object]:
    loaded = yaml.safe_load((out / ANSWERS).read_text())
    assert isinstance(loaded, dict), f"{ANSWERS} is not a mapping"
    return loaded


def assert_answers(out: Path, **want: object) -> None:
    have = answers(out)
    wrong = {k: have.get(k, "<absent>") for k, v in want.items() if have.get(k, "<absent>") != v}
    assert not wrong, f"answers differ from {want}: {wrong}"


def assert_one_answers_file(out: Path) -> None:
    """AC1: exactly one copier answers file in the repo."""
    found = sorted(str(p.relative_to(out)) for p in out.rglob(".copier-answers*.yml"))
    assert found == [ANSWERS], f"answers files: {found}"


def assert_no_conflicts(out: Path) -> None:
    """No `.rej` file and no conflict marker left by an update."""
    rejects = sorted(str(p.relative_to(out)) for p in out.rglob("*.rej"))
    marked = sorted(
        str(p.relative_to(out))
        for p in out.rglob("*")
        if p.is_file()
        and ".git" not in p.parts
        and "node_modules" not in p.parts  # installed, not rendered
        and any(line.startswith(CONFLICT) for line in p.read_text(errors="replace").splitlines())
    )
    assert not rejects, f".rej files: {rejects}"
    assert not marked, f"conflict markers: {marked}"
