"""Gate assertions: run a rendered project's own make targets as its devcontainer does."""

import fcntl
import hashlib
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from tests.kit.render import TEMPLATE, git

# Names the directory this test run's processes share (tests/conftest.py makes and removes it).
SHARED_DIR = "TEMPLATE_TESTS_SHARED_DIR"
WEB_LINT = "web-lint-"  # one file there per distinct web/ linted (claim_web_lint)
# What `make test ARGS=...` hands every process under it, and a make started there would obey:
# make's own variables, and those people type after a target (the bridge's list of them).
MAKES_OWN = {"GNUMAKEFLAGS", "MAKEFILES", "MAKEFLAGS", "MAKELEVEL", "MAKEOVERRIDES", "MFLAGS"}
BRIDGE = (TEMPLATE / "make" / "bridge.mk").read_text()
(TYPED,) = re.findall(r"^FORWARD_VARS := (.+)$", BRIDGE, re.MULTILINE)
OUTER_MAKE = MAKES_OWN | set(TYPED.split())
# A green gate is a quiet one: any tool's warning line fails (D37).
WARNING = re.compile(r"^.*\b(warn|warning|deprecat\w*)\b.*$", re.IGNORECASE | re.MULTILINE)


def clean_env() -> dict[str, str]:
    """This process's environment without the make that started the tests, and without `CI`: a test
    that starts make uses this, or `devcontainer_env` or docker.py's `host_env`, which build on it.
    Some targets do less outside CI: a test that needs `CI` sets it, and answers alike anywhere."""
    return {k: v for k, v in os.environ.items() if k not in OUTER_MAKE | {"CI"}}


def devcontainer_env(out: Path) -> dict[str, str]:
    """Run as inside the devcontainer, with this repo's tool venv (D43): nothing is installed.

    `uv lock --check` is skipped: there is no lock offline (the e2e checks it); so is Pyrefly, which
    needs the project's synced venv (the e2e runs it, and a commit hook of it, D228). The package is
    importable from its source, as the project's own venv installs it (import-linter needs it).
    """
    env = clean_env() | {
        "IN_DEVCONTAINER": "1",
        "UV_NO_SYNC": "1",
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        "PREK_HOME": str(out.parent / f".prek-{out.name}"),
    }
    if (out / "python").is_dir():
        env["SKIP"] = "uv-lock,pyrefly"
        env["PYTHONPATH"] = str(out / "python" / "src")
    return env


def make(out: Path, *argv: str, check: bool = True, env: dict[str, str] | None = None) -> str:
    """`make <argv>` in ``out``; its combined output. Fails the test on a non-zero exit."""
    result = subprocess.run(
        ["make", *argv],
        cwd=out,
        env=env or devcontainer_env(out),
        capture_output=True,
        text=True,
        check=False,
    )
    output = result.stdout + result.stderr
    if check:
        assert result.returncode == 0, f"make {' '.join(argv)} failed:\n{output}"
    return output


def targets(out: Path) -> set[str]:
    """The targets `make help` lists."""
    lines = make(out, "help").splitlines()[2:]
    return {line.split()[0] for line in lines if line.strip()}


def assert_targets(out: Path, want: Iterable[str]) -> None:
    have, wanted = targets(out), set(want)
    assert have == wanted, f"missing {sorted(wanted - have)}, unexpected {sorted(have - wanted)}"


# The kit's own SKIPs (devcontainer_env): prek says so in every run without python's hooks (web/'s):
# one line for one selector, a heading and one line each for several. Any other selector that
# matches nothing, a misspelled hook, is still a warning.
OWN_SKIPS = ("uv-lock", "pyrefly")
OWN_SELECTORS = {f"SKIP={name}" for name in OWN_SKIPS}
UNMATCHED = re.compile(
    r"^warning: (?:selector `SKIP=([^`\n]*)` did not match any hooks"
    r"|the following selectors did not match any hooks or projects:((?:\n  - `[^`\n]*`)+))$",
    re.MULTILINE,
)


def without_own_skips(output: str) -> str:
    def own(found: re.Match[str]) -> str:
        selectors = [f"SKIP={found[1]}"] if found[1] else re.findall(r"`([^`\n]*)`", found[2])
        return "" if all(name in OWN_SELECTORS for name in selectors) else found[0]

    return UNMATCHED.sub(own, output)


def assert_warning_free(output: str) -> None:
    found = [m.group(0) for m in WARNING.finditer(without_own_skips(output))]
    assert not found, "warnings:\n" + "\n".join(found)


def web_setup(out: Path) -> None:
    """`make web-setup`, with web/'s versions resolved and downloaded once per test run.

    The first project with a given package.json installs as a new repo does and shares the lockfile
    it made. The others start from that lockfile, so pnpm links them from its store, offline.
    """
    web = out / "web"
    lock = web / "pnpm-lock.yaml"
    if lock.is_file():
        make(out, "web-setup")
        return
    sources = [(web / name).read_bytes() for name in ("package.json", "pnpm-workspace.yaml")]
    digest = hashlib.sha256(b"\0".join(sources)).hexdigest()[:16]
    shared = Path(os.environ[SHARED_DIR]) / f"pnpm-lock-{digest}.yaml"
    with shared.with_suffix(".mutex").open("w") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)  # the others wait for the first, not download beside it
        if not shared.is_file():
            make(out, "web-setup")
            shutil.copyfile(lock, shared)
            return
    shutil.copyfile(shared, lock)
    make(out, "web-setup", env=devcontainer_env(out) | {"pnpm_config_offline": "true"})
    assert lock.read_bytes() == shared.read_bytes(), "pnpm changed the shared lockfile"


def claim_web_lint(out: Path) -> bool:
    """Whether ``out`` is the first project of this test run with exactly this web/ (staged).

    web/'s hooks read only web/ and the root .editorconfig (Prettier's), and most combinations
    render those byte for byte the same: linting them again repeats ESLint's ~450 MB typed program
    for the same answer. A changed byte or path is a new tree, linted in full.
    """
    tree = git(out, "ls-files", "--stage", "web", ".editorconfig")
    claim = Path(os.environ[SHARED_DIR]) / f"{WEB_LINT}{hashlib.sha256(tree.encode()).hexdigest()}"
    try:
        claim.touch(exist_ok=False)
    except FileExistsError:
        return False
    return True


def assert_lint_clean(out: Path) -> str:
    """The project's own `make lint` passes with no warning; its output.

    `web-lint` runs once per distinct web/ in a test run (`claim_web_lint`): if it fails, that test
    fails the run. Everything else runs for every project.
    """
    if not (out / ".git").exists():
        git(out, "init", "--quiet")
    git(out, "add", "-A")
    linted: list[str] = []
    if (out / "web").is_dir():
        if claim_web_lint(out):
            web_setup(out)  # the web hooks run the tools from web/node_modules
        else:
            linted = ["--old-file=web-lint"]  # make counts the target as already made
    output = make(out, *linted, "lint")
    assert_warning_free(output)
    return output


def assert_format_clean(out: Path) -> None:
    """Ruff would reformat nothing in the python stack."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        cwd=out / "python",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def assert_no_diff(out: Path) -> None:
    """Tracked files are as committed (a formatter or a lock rewrite would hide a failure)."""
    diff = git(out, "status", "--porcelain", "--untracked-files=no")
    assert diff == "", f"tracked files changed:\n{diff}"


def assert_git_clean(out: Path) -> None:
    """Nothing changed and nothing new (ignored files aside)."""
    status = git(out, "status", "--porcelain")
    assert status == "", f"the tree is not clean:\n{status}"
