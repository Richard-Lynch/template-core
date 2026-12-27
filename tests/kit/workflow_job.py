"""A workflow's job, run step by step as a GitHub runner would, with stand-ins for Docker and sleep.

Each `run` step goes to the shell GitHub starts for it, with the job's and the step's `env`, the few
expressions the template's workflows use (anything else fails the test) and the files GitHub gives
a step: `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY`. A `uses` step is not run. A job that checks its
repository out runs in the rendered project, so `make` there is the project's own; any other job
runs in an empty directory, where nothing of the repository can help it.

`docker` writes down what it was asked and answers from `plan.json` beside it: each push (`push`, or
`buildx imagetools create`) takes the next outcome of `pushes` and is accepted once they are used
up. `sleep` writes down the seconds and returns at once. Nothing here reaches Docker or a registry.
"""

import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.kit.docker import host_env

# What GitHub runs a step with: `shell: bash`, or no shell named at all.
SHELLS = {"bash": ("bash", "--noprofile", "--norc", "-eo", "pipefail"), None: ("bash", "-e")}
EXPRESSION = re.compile(r"\$\{\{\s*([\w.-]+)\s*\}\}")
TOKEN = "made-up-token-of-the-job"  # ruff: ignore[hardcoded-password-string] no credential: the stand-in's
SHA = "0123456789abcdef0123456789abcdef01234567"
DIGEST = "sha256:" + "5e" * 32
ACCEPTED, DENIED, UNREACHABLE = "accepted", "denied", "unreachable"
# What `docker buildx imagetools inspect --format '{{json .Manifest}}'` prints for an image that
# was pushed with its attestation: the index's digest first, then each manifest's.
MANIFEST = json.dumps(
    {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "digest": DIGEST,
        "size": 855,
        "manifests": [
            {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": f"sha256:{part}"}
            for part in ("a1" * 32, "b2" * 32)
        ],
    },
    indent=2,
)
PUSHES = (["push"], ["buildx", "imagetools", "create"])  # how a `docker` command line starts
FAKE_DOCKER = f"""#!{sys.executable}
import json, sys
from pathlib import Path

here, argv = Path(__file__).parent, sys.argv[1:]
stdin = sys.stdin.read() if "--password-stdin" in argv else ""
with (here / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps({{"argv": argv, "stdin": stdin}}) + "\\n")
plan = json.loads((here / "plan.json").read_text())
if argv[:1] == ["push"] or argv[:3] == ["buildx", "imagetools", "create"]:
    outcome = plan["pushes"].pop(0) if plan["pushes"] else "{ACCEPTED}"
    (here / "plan.json").write_text(json.dumps(plan))
    print("1b190d97d81f: Pushed")
    if outcome == "{DENIED}":  # as GHCR ends the first push to a new package
        sys.exit("error from registry: denied\\ndenied")
    if outcome == "{UNREACHABLE}":
        sys.exit("dial tcp: lookup ghcr.io: i/o timeout")
elif argv[:3] == ["buildx", "imagetools", "inspect"]:
    print(plan["manifest"])
elif argv[:1] == ["login"]:
    print("Login Succeeded")
elif argv[:1] == ["logout"]:
    print("Removing login credentials for ghcr.io")
"""
FAKE_SLEEP = '#!/bin/sh\necho "$1" >> "$(dirname "$0")/sleeps"\n'


@dataclass(frozen=True)
class Ran:
    """What a job did: the status of the step that ended it, and everything it left behind."""

    status: int
    output: str  # every step's stdout and stderr, as the job's log has them
    summary: str
    calls: list[list[str]]  # each `docker` command line, in order
    stdin: list[str]  # what each `docker ... --password-stdin` read
    slept: list[int]

    @property
    def pushes(self) -> list[list[str]]:
        return [call for call in self.calls if any(call[: len(p)] == p for p in PUSHES)]


class Runner:
    """A GitHub-hosted runner for the rendered project ``project``: see the module's docstring.

    The repository's name has capitals, as an owner's or a repository's may.
    """

    repository = "Some-Owner/Demo-Proj"

    def __init__(self, project: Path, tmp: Path) -> None:
        self.project, self.tmp = project, tmp
        self.bin = tmp / "bin"
        self.bin.mkdir(parents=True)
        for name, script in (("docker", FAKE_DOCKER), ("sleep", FAKE_SLEEP)):
            (self.bin / name).write_text(script)
            (self.bin / name).chmod(0o755)
        self.empty = tmp / "no-checkout"
        self.empty.mkdir()
        self.reset()

    def reset(self, pushes: Sequence[str] = (), manifest: str = MANIFEST) -> None:
        """Forget what was asked of `docker` and `sleep`; say how the registry answers next."""
        for path in ("calls.jsonl", "sleeps"):
            (self.bin / path).write_text("")
        (self.bin / "plan.json").write_text(json.dumps({"pushes": [*pushes], "manifest": manifest}))
        (self.tmp / "summary").write_text("")

    def host(self) -> dict[str, str]:
        """A host's environment, outside any GitHub job, with the stand-ins first on its PATH."""
        env = {k: v for k, v in host_env().items() if not k.startswith(("GITHUB_", "RUNNER_"))}
        return env | {"PATH": f"{self.bin}:{env['PATH']}"}

    def make(self, *argv: str, env: dict[str, str] | None = None) -> tuple[str, list[list[str]]]:
        """`make <argv>` in the project, on a host outside a GitHub job (plus ``env``): what it
        printed, and what it asked of Docker."""
        self.reset()
        done = subprocess.run(
            ["make", *argv],
            cwd=self.project,
            env=self.host() | (env or {}),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout, self.asked()[0]

    def asked(self) -> tuple[list[list[str]], list[str]]:
        """Each `docker` command line since the last reset, and what each login read on stdin."""
        calls = [json.loads(line) for line in (self.bin / "calls.jsonl").read_text().splitlines()]
        logins = [call["stdin"] for call in calls if "--password-stdin" in call["argv"]]
        return [call["argv"] for call in calls], logins

    def environment(self) -> dict[str, str]:
        return self.host() | {
            "GITHUB_ACTOR": "octo",
            "GITHUB_REPOSITORY": self.repository,
            "GITHUB_REPOSITORY_OWNER": self.repository.split("/")[0],
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_SHA": SHA,
            "GITHUB_OUTPUT": str(self.tmp / "output"),
            "GITHUB_STEP_SUMMARY": str(self.tmp / "summary"),
            "RUNNER_TEMP": str(self.tmp),
        }

    def job(
        self,
        workflow: dict[str, Any],
        name: str,
        matrix: dict[str, str],
        *,
        pushes: Sequence[str] = (),
        manifest: str = MANIFEST,
    ) -> Ran:
        """Run the job ``name`` for one row of its matrix, until a step fails.

        ``pushes`` is how the registry answers each push in turn (then it accepts), ``manifest``
        what it serves for the tag afterwards.
        """
        job, defaults = workflow["jobs"][name], workflow.get("defaults", {})
        steps = job["steps"]
        checked_out = any(str(s.get("uses", "")).startswith("actions/checkout@") for s in steps)
        known = {f"matrix.{key}": value for key, value in matrix.items()}
        known |= {"github.token": TOKEN, "github.sha": SHA}
        self.reset(pushes, manifest)
        status, output = 0, ""
        for number, step in enumerate(s for s in steps if "run" in s):
            (self.tmp / "output").write_text("")
            script = self.tmp / f"step-{number}.sh"
            script.write_text(step["run"])
            declared = {**job.get("env", {}), **step.get("env", {})}
            env = self.environment() | {
                key: EXPRESSION.sub(lambda found: known[found[1]], str(value))
                for key, value in declared.items()
            }
            shell = SHELLS[step.get("shell", defaults.get("run", {}).get("shell"))]
            done = subprocess.run(
                [*shell, str(script)],
                cwd=self.project if checked_out else self.empty,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
                timeout=60,
            )
            output += done.stdout
            for line in (self.tmp / "output").read_text().splitlines():
                key, _, value = line.partition("=")
                known[f"steps.{step.get('id')}.outputs.{key}"] = value
            if done.returncode != 0:
                status = done.returncode
                break
        calls, logins = self.asked()
        return Ran(
            status=status,
            output=output,
            summary=(self.tmp / "summary").read_text(),
            calls=calls,
            stdin=logins,
            slept=[int(line) for line in (self.bin / "sleeps").read_text().split()],
        )
