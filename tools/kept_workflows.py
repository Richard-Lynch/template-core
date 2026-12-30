"""The shared workflows a generated repo calls, kept here as they are at the pinned release (D177).

tests/test_workflows_contract.py reads the copies in tests/kit/workflows/, so a PR's checks need no
download. A copy's path names its repo and tag: move a pin and the tests fail until `make dogfood`
has fetched the files at the new one. They are fetched at the commit the call names, so a moved
tag changes nothing here. What a path can't show is a copy that was edited, so a full run
(`make check-full`: nightly and before a release) runs this module, which compares every copy with
GitHub.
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


def constants(env: jinja2.Environment, repo_owner: str | None) -> dict[str, object]:
    """Each question's default for a repo of ``repo_owner`` (None: the default owner's).

    A derived constant (D193) is Jinja over the constants before it, so they render in order; a
    question's own Jinja default stays as written.
    """
    values: dict[str, object] = {}
    for name, spec in questions().items():
        default = spec.get("default")
        if name == "repo_owner" and repo_owner is not None:
            default = repo_owner
        constant = spec.get("when") is False or name == "repo_owner"  # the rest isn't needed here
        if constant and isinstance(default, str) and "{{" in default:
            default = env.from_string(default).render(values)
        values[name] = default
    return values


def calls(call: re.Pattern[str] = CALL) -> set[str]:
    """Every reusable workflow the template calls: `owner/repo/.github/workflows/x.yml@sha # tag`.

    Or every other text of its workflows that ``call`` finds.

    For a repo of the default owner and for one in the organisation, which calls its own copies at
    their own releases (D193).
    """
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, autoescape=False)  # ruff: ignore[jinja2-autoescape-false] renders workflow names, not HTML
    org = str(constants(env, None)["org_owner"])
    return {
        env.from_string(found).render(values)
        for values in (constants(env, None), constants(env, org))
        for source in (ROOT / "template" / ".github" / "workflows").iterdir()
        for found in call.findall(source.read_text())
    }


def kept(call: str) -> Path:
    """Where a called workflow's copy is: not under a `.github/`, where Renovate would edit it."""
    name, ref = call.split("@")
    owner, repo, *_, file = name.split("/")
    sha, _, tag = ref.partition(" # ")
    return KEPT / owner / f"{repo}@{tag or sha}" / file


def fetch(call: str) -> str:
    """The file on GitHub. curl waits and tries again when GitHub limits it or doesn't answer.

    Into a file, which curl empties before it tries again: in a pipe, what a try that broke off had
    sent would stay.

    Raises:
        RuntimeError: the answer isn't the file, such as a redirect (no error to curl).
    """
    name, ref = call.split(" # ", maxsplit=1)[0].split("@")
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
