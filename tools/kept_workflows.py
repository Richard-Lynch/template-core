"""The shared workflows a generated repo calls, kept here as they are at the pinned tag (D177).

tests/test_workflows_contract.py reads the copies in tests/kit/workflows/, so a PR's checks need no
download. A copy's path names its repo and tag: move a pin and the tests fail until `make dogfood`
has fetched the files at the new one. What a path can't show is a copy that was edited, or a tag
that was moved, so a full run (`make check-full`: nightly and before a release) runs this module,
which compares every copy with GitHub.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import jinja2

from tests.kit.tiers import questions

ROOT = Path(__file__).resolve().parents[1]
KEPT = ROOT / "tests" / "kit" / "workflows"
CALL = re.compile(r"\buses: (\S.*/\.github/workflows/.+)$", re.MULTILINE)
RAW = "https://raw.githubusercontent.com"
TIMEOUT = 30  # seconds, each try


def calls() -> set[str]:
    """Every reusable workflow the template calls: `owner/repo/.github/workflows/x.yml@tag`."""
    constants = {name: spec.get("default") for name, spec in questions().items()}
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, autoescape=False)  # ruff: ignore[jinja2-autoescape-false] renders workflow names, not HTML
    return {
        env.from_string(call).render(constants)
        for source in (ROOT / "template" / ".github" / "workflows").iterdir()
        for call in CALL.findall(source.read_text())
    }


def kept(call: str) -> Path:
    """Where a called workflow's copy is: not under a `.github/`, where Renovate would edit it."""
    name, ref = call.split("@")
    owner, repo, *_, file = name.split("/")
    return KEPT / owner / f"{repo}@{ref}" / file


def fetch(call: str) -> str:
    """The file on GitHub. curl waits and tries again when GitHub limits it or doesn't answer.

    Into a file, which curl empties before it tries again: in a pipe, what a try that broke off had
    sent would stay.

    Raises:
        RuntimeError: the answer isn't the file, such as a redirect (no error to curl).
    """
    name, ref = call.split("@")
    owner, repo, path = name.split("/", 2)
    url = f"{RAW}/{owner}/{repo}/{ref}/{path}"
    argv = ["curl", "-fsS", "--max-time", str(TIMEOUT), "--retry", "5", "--retry-max-time", "300"]
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "file"
        argv += ["--output", str(file), "--write-out", "%{http_code}", url]
        status = subprocess.run(argv, stdout=subprocess.PIPE, text=True, check=True).stdout
        if status != "200":
            msg = f"{url} answered {status}, not the file"
            raise RuntimeError(msg)
        return file.read_text()


def write() -> list[Path]:
    """Fetch the copies that are missing and drop those nothing calls any more; the new ones."""
    wanted = {kept(call): call for call in calls()}
    new = {path: fetch(call) for path, call in sorted(wanted.items()) if not path.is_file()}
    for path in {*KEPT.rglob("*.yml")} - wanted.keys():
        path.unlink()
    for path, text in new.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return list(new)


def main() -> int:
    """Compare every copy with GitHub; 1 if one differs."""
    different = [call for call in sorted(calls()) if kept(call).read_text() != fetch(call)]
    for call in different:
        print(f"{kept(call).relative_to(ROOT)} is not {call}: delete it and run `make dogfood`")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
