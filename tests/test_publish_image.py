"""An app publishes its production image on every push to main (D206,
https://github.com/Richard-Lynch/template-core/issues/483).

What is rendered and when; what `.github/workflows/image.yml` may do; and what its jobs do, each
step run as GitHub runs it against a stand-in for Docker (tests/kit/workflow_job.py). The real
build, and `make clean` removing its image, are the end-to-end test's (tests/test_e2e.py).
"""

import itertools
import re
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.kit.gate import targets
from tests.kit.render import render
from tests.kit.workflow_job import DENIED, DIGEST, MANIFEST, SHA, TOKEN, UNREACHABLE, Ran, Runner

WORKFLOW = ".github/workflows/image.yml"
AMD, ARM = "linux/amd64", "linux/arm64"
# Each answer the tests render once: a name, and what is asked beside the defaults (an app).
ANSWERS: dict[str, dict[str, object]] = {
    "default": {},
    "arm": {"image_platforms": [ARM]},
    "both": {"image_platforms": [ARM, AMD]},  # asked in the other order: the jobs' order is fixed
    "off": {"publish_image": False},
    "library": {"kind": "library", "publish_image": True},
}
PUBLISHING = ["default", "arm", "both"]
RUNNER_OF = {AMD: "ubuntu-latest", ARM: "ubuntu-24.04-arm"}
# The stand-in runner's repository in lower case, the service, the commit.
NAME = f"ghcr.io/some-owner/demo-proj/api:sha-{SHA}"
PIN = f"{NAME}@{DIGEST}"
# What a consumer's deploy configuration takes: a tag and a digest.
PINNED = re.compile(r"ghcr\.io/[a-z0-9._-]+/[a-z0-9._-]+/api:sha-[0-9a-f]{40}@sha256:[0-9a-f]{64}")
ACTION = re.compile(r"[\w./-]+@[0-9a-f]{40}")
# As the deploy stack's check reads a runner (template/deploy/cd.py): a literal hosted label.
HOSTED = re.compile(
    r"(ubuntu|windows|macos)-(latest|slim|\d+(\.\d+)?)(-(arm|intel|large|xlarge|vs\d+))?"
)
SETTINGS = "packages/container/demo-proj%2Fapi/settings"
INSPECT = ["buildx", "imagetools", "inspect"]

type Rendered = Callable[[str], Path]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Rendered:
    """The project rendered with ``ANSWERS[name]``, once for this module: read-only."""
    made: dict[str, Path] = {}

    def get(name: str) -> Path:
        if name not in made:
            made[name] = render(tmp_path_factory.mktemp(name) / "demo-proj", ANSWERS[name])
        return made[name]

    return get


def answers(out: Path) -> dict[str, Any]:
    return yaml.safe_load((out / ".copier-answers.yml").read_text())


def workflow(out: Path) -> dict[str, Any]:
    return yaml.safe_load((out / WORKFLOW).read_text())


def files(out: Path) -> dict[str, str]:
    """Every rendered file's text, by its path."""
    return {
        str(path.relative_to(out)): path.read_text(errors="replace")
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }


# --- what is rendered, and when ---


def test_an_app_publishes_its_image_for_amd64_unless_it_answers_otherwise(
    rendered: Rendered,
) -> None:
    out = rendered("default")
    assert (out / WORKFLOW).is_file()
    assert "python-image" in targets(out)
    assert answers(out)["publish_image"] is True
    assert answers(out)["image_platforms"] == [AMD]


def test_with_the_answer_off_the_workflow_and_the_target_are_not_rendered(
    rendered: Rendered,
) -> None:
    out = rendered("off")
    assert not (out / WORKFLOW).exists()
    assert "python-image" not in targets(out)
    assert answers(out)["publish_image"] is False


def test_the_answer_changes_nothing_but_what_publishes(rendered: Rendered) -> None:
    """On and off differ in nothing but the workflow, the target, their lines in the docs and in
    Renovate's list, and each of those files only loses lines when the answer goes off. Nothing
    left in the repo names the workflow or the target. That an off render is the render of the
    release before is tests/test_update.py's comparison with that release."""
    on, off = files(rendered("default")), files(rendered("off"))
    differing = {path for path in on.keys() | off.keys() if on.get(path) != off.get(path)}
    assert differing == {
        WORKFLOW,
        ".copier-answers.yml",
        "docs/template/python.md",
        "python/stack.mk",
        "renovate.json5",
    }
    assert WORKFLOW not in off
    for path in differing - {WORKFLOW, ".copier-answers.yml"}:
        kept = iter(on[path].splitlines())
        own = [line for line in off[path].splitlines() if line not in kept]
        assert not own, f"{path}: with the answer off it has lines of its own: {own}"
    names = re.compile(r"python-image|workflows/image\.yml|image_platforms")
    assert not [path for path, text in off.items() if names.search(text)]


def test_the_platforms_are_asked_only_of_a_repo_that_publishes(rendered: Rendered) -> None:
    assert "image_platforms" not in answers(rendered("off"))
    assert "image_platforms" not in answers(rendered("library"))


def test_a_library_publishes_no_image_whatever_it_answers(rendered: Rendered) -> None:
    out = rendered("library")
    assert not (out / WORKFLOW).exists()
    assert "python-image" not in targets(out)
    assert "publish_image" not in answers(out), "the question is an app's: a library is not asked"


@pytest.mark.parametrize("platforms", [[], ["linux/riscv64"], [AMD, "linux/386"]])
def test_no_platform_or_one_without_a_hosted_runner_is_refused(
    tmp_path: Path, platforms: list[str]
) -> None:
    with pytest.raises(ValueError, match=r"choose at least one platform|Invalid choice"):
        render(tmp_path / "demo-proj", image_platforms=platforms)
    assert not (tmp_path / "demo-proj" / WORKFLOW).exists()


# --- what the workflow may do ---


def logs_in(step: dict[str, Any]) -> bool:
    return "docker login" in str(step.get("run", ""))


def checks_out(step: dict[str, Any]) -> bool:
    return "actions/checkout@" in str(step.get("uses", ""))


def step_problems(step: dict[str, Any]) -> list[str]:
    uses, run = step.get("uses"), str(step.get("run", ""))
    rules = {
        f"{uses} is not pinned to a commit": uses is not None and not ACTION.fullmatch(str(uses)),
        "its checkout keeps the token in the clone": checks_out(step)
        and (step.get("with") or {}).get("persist-credentials") is not False,
        "a step that does not log in has the token": "github.token" in str(step)
        and not logs_in(step),
        "the token is written into a script, not passed in its env": "github.token" in run,
    }
    return [problem for problem, broken in rules.items() if broken]


def job_problems(job: dict[str, Any]) -> list[str]:
    steps = job["steps"]
    allowed = ({"contents": "read"} if any(map(checks_out, steps)) else {}) | (
        {"packages": "write"} if any(map(logs_in, steps)) else {}
    )
    rules = {
        f"its permissions are {job.get('permissions')}, not {allowed}": job.get("permissions")
        != allowed,
        "runs-on is not a literal GitHub-hosted label": not HOSTED.fullmatch(str(job["runs-on"])),
        "it has no deadline": not isinstance(job.get("timeout-minutes"), int),
    }
    found = [problem for problem, broken in rules.items() if broken]
    return found + [problem for step in steps for problem in step_problems(step)]


def problems(text: str) -> list[str]:
    """What a publishing workflow must never be, whatever it builds: each rule ``text`` breaks."""
    loaded = yaml.safe_load(text)
    concurrency = loaded.get("concurrency", {})
    rules = {
        "it starts on something other than a push to main": loaded.get("on", loaded.get(True))
        != {"push": {"branches": ["main"]}},  # YAML 1.1 reads a bare `on` as true
        "the workflow's own permissions are not `contents: read` alone": loaded.get("permissions")
        != {"contents": "read"},
        "its concurrency group is not one commit's, so a newer push can replace a waiting run": (
            "${{ github.sha }}" not in str(concurrency.get("group"))
        ),
        "a run in progress can be cancelled": concurrency.get("cancel-in-progress") is not False,
        "its shell is not bash with pipefail, so a failed push piped to `tee` would pass": (
            loaded.get("defaults") != {"run": {"shell": "bash"}}
        ),
        "it reads a stored secret": "secrets." in text,
        "it builds for a platform other than its runner's": bool(
            re.search(r"qemu|--platform|buildx build", text)
        ),
    }
    found = [problem for problem, broken in rules.items() if broken]
    return found + [
        f"job {name}: {problem}"
        for name, job in loaded["jobs"].items()
        for problem in job_problems(job)
    ]


@pytest.mark.parametrize("name", PUBLISHING)
def test_the_workflow_runs_on_a_push_to_main_alone_with_only_the_permission_to_publish(
    rendered: Rendered, name: str
) -> None:
    """One trigger; read-only but for the jobs that push; actions pinned to a commit; checkouts
    that keep no credential; the job's own token, given only to the step that logs in; a
    concurrency group per commit; hosted runners by their literal labels; no emulation."""
    assert problems((rendered(name) / WORKFLOW).read_text()) == []


CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
MAIN = "    branches: [main]\n"
# A change to the rendered workflow that breaks one rule: the text it replaces, and with what.
MUTATIONS = {
    "a pull request starts it": (MAIN, f"{MAIN}  pull_request:\n"),
    "any branch starts it": (MAIN, "    branches: ['**']\n"),
    "it can be started by hand": ("\non:\n", "\non:\n  workflow_dispatch:\n"),
    "every job may write packages": (
        "permissions:\n  contents: read\n",
        "permissions:\n  contents: read\n  packages: write\n",
    ),
    "a job may write the repository": ("      contents: read\n", "      contents: write\n"),
    "a job may get an identity token": (
        "      packages: write\n",
        "      packages: write\n      id-token: write\n",
    ),
    "a checkout keeps its credential": ("persist-credentials: false", "persist-credentials: true"),
    "a checkout says nothing of credentials": (
        "        with:\n          persist-credentials: false\n",
        "",
    ),
    "an action is pinned to a tag": (CHECKOUT, "actions/checkout@v7"),
    "one group for every commit": ("image-${{ github.sha }}", "image"),
    "a newer run cancels an older": ("cancel-in-progress: false", "cancel-in-progress: true"),
    "the default shell": ("    shell: bash", "    shell: sh"),
    "the runner is an expression": ("runs-on: ubuntu-latest", "runs-on: ${{ vars.RUNNER }}"),
    "the token is in the script": (
        '"$GH_TOKEN" | docker login',
        '"${{ github.token }}" | docker login',
    ),
    "the build has the token": (
        "        env:\n          IMAGE:",
        "        env:\n          GH_TOKEN: ${{ github.token }}\n          IMAGE:",
    ),
    "a stored secret": ("GH_TOKEN: ${{ github.token }}", "GH_TOKEN: ${{ secrets.GHCR_TOKEN }}"),
    "a build under emulation": (
        'make "$TARGET" "${variable//-/_}=${IMAGE}"',
        "docker buildx build --platform linux/arm64 .",
    ),
    "no deadline": ("    timeout-minutes: 20\n", ""),
}


@pytest.mark.parametrize("change", MUTATIONS)
def test_the_check_above_refuses_a_workflow_in_which(rendered: Rendered, change: str) -> None:
    """Each rule of `problems` is seen to refuse a workflow that breaks it."""
    text = (rendered("default") / WORKFLOW).read_text()
    old, new = MUTATIONS[change]
    assert old in text
    assert problems(text.replace(old, new, 1))


def test_one_platform_is_one_job_on_that_platforms_runner(rendered: Rendered) -> None:
    for name, platform in (("default", AMD), ("arm", ARM)):
        jobs = workflow(rendered(name))["jobs"]
        assert list(jobs) == ["publish"]
        assert jobs["publish"]["runs-on"] == RUNNER_OF[platform]
        assert "needs" not in jobs["publish"]
    default = (rendered("default") / WORKFLOW).read_text()
    assert "arm" not in default, "amd64 alone: no arm runner, job or tag is mentioned"
    assert "imagetools create" not in default


def test_two_platforms_are_built_side_by_side_on_their_own_runners_and_joined_without_a_checkout(
    rendered: Rendered,
) -> None:
    jobs = workflow(rendered("both"))["jobs"]
    assert list(jobs) == ["build-amd64", "build-arm64", "publish"]
    assert jobs["build-amd64"]["runs-on"] == RUNNER_OF[AMD]
    assert jobs["build-arm64"]["runs-on"] == RUNNER_OF[ARM]
    assert "needs" not in jobs["build-amd64"], "neither build waits for the other"
    assert "needs" not in jobs["build-arm64"]
    join = jobs["publish"]
    assert join["needs"] == ["build-amd64", "build-arm64"]
    assert join["permissions"] == {"packages": "write"}
    assert not [step for step in join["steps"] if "uses" in step], "it runs no action"
    assert "make " not in str(join), "it builds nothing"


@pytest.mark.parametrize("name", PUBLISHING)
def test_each_service_is_a_row_of_the_matrix_with_the_make_target_that_builds_it(
    rendered: Rendered, name: str
) -> None:
    """One job definition for every image the repository will publish: a second service is a row."""
    for key, job in workflow(rendered(name))["jobs"].items():
        builds = any("make " in str(step.get("run", "")) for step in job["steps"])
        row = {"service": "api"} | ({"target": "python-image"} if builds else {})
        assert job["strategy"] == {"fail-fast": False, "matrix": {"include": [row]}}, key
        assert builds is (key != "publish" or name != "both")


# --- what its jobs do ---


@pytest.fixture
def runner(rendered: Rendered, tmp_path: Path) -> Callable[[str], Runner]:
    """A runner for the project rendered with ``ANSWERS[name]``, one per name in a test."""
    made: dict[str, Runner] = {}

    def get(name: str) -> Runner:
        if name not in made:
            made[name] = Runner(rendered(name), tmp_path / name)
        return made[name]

    return get


def run(
    on: Runner, job: str = "publish", *, pushes: Sequence[str] = (), manifest: str = MANIFEST
) -> Ran:
    """The job, for the one row of its matrix."""
    loaded = workflow(on.project)
    (row,) = loaded["jobs"][job]["strategy"]["matrix"]["include"]
    return on.job(loaded, job, row, pushes=pushes, manifest=manifest)


def option(call: list[str], flag: str) -> list[str]:
    """Every value ``flag`` was given in a command line."""
    return [value for at, value in itertools.pairwise(call) if at == flag]


def labels(call: list[str]) -> dict[str, str]:
    return dict(label.split("=", 1) for label in option(call, "--label"))


def test_the_job_builds_the_prod_stage_with_make_and_pushes_it_named_for_its_repository(
    runner: Callable[[str], Runner],
) -> None:
    """ghcr.io/<owner>/<repo>/<service>:sha-<commit>: lower case, from the run's own repository
    (whose name has capitals here), labelled with the repository and the commit it was built of."""
    ran = run(runner("default"))
    assert ran.status == 0, ran.output
    assert [call[0] for call in ran.calls] == ["build", "login", "push", "buildx", "logout"]
    build = ran.calls[0]
    assert option(build, "--target") == ["prod"]
    assert option(build, "--tag") == [NAME]
    assert build[-1] == "python"
    assert "--platform" not in build, "its runner's own platform"
    told = labels(build)
    assert told["org.opencontainers.image.source"] == "https://github.com/Some-Owner/Demo-Proj"
    assert told["org.opencontainers.image.revision"] == SHA
    assert ran.pushes == [["push", NAME]]


def test_the_last_line_of_the_job_is_the_pin_and_the_summary_has_it(
    runner: Callable[[str], Runner],
) -> None:
    """Tag and digest together, the digest the registry serves for the tag after the push."""
    ran = run(runner("default"))
    assert ran.output.splitlines()[-1] == PIN
    assert ran.summary == f"{PIN}\n"
    assert PINNED.fullmatch(PIN)
    assert [call[3] for call in ran.calls if call[:3] == INSPECT] == [NAME]
    assert ran.calls.index(["push", NAME]) < [call[:3] for call in ran.calls].index(INSPECT)


@pytest.mark.parametrize(
    ("name", "job"), [("default", "publish"), ("both", "build-arm64"), ("both", "publish")]
)
def test_the_token_reaches_docker_on_stdin_and_is_never_printed_or_on_a_command_line(
    runner: Callable[[str], Runner], name: str, job: str
) -> None:
    ran = run(runner(name), job)
    assert ran.status == 0, ran.output
    login = ["login", "ghcr.io", "--username", "octo", "--password-stdin"]
    assert [call for call in ran.calls if call[0] == "login"] == [login]
    assert ran.stdin == [TOKEN]
    assert TOKEN not in ran.output + ran.summary
    assert not [call for call in ran.calls if any(TOKEN in word for word in call)]
    assert ran.calls[-1] == ["logout", "ghcr.io"], "the login does not outlive the step"


def test_a_first_push_the_registry_denies_is_pushed_again_and_says_so(
    runner: Callable[[str], Runner],
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/481: a new package's first push."""
    ran = run(runner("default"), pushes=[DENIED])
    assert ran.status == 0, ran.output
    assert ran.pushes == [["push", NAME]] * 2
    assert ran.slept == [15]
    (warning,) = [line for line in ran.output.splitlines() if line.startswith("::warning::")]
    assert "ghcr.io/some-owner/demo-proj/api" in warning
    assert ran.output.splitlines()[-1] == PIN


def test_three_denied_pushes_are_each_waited_out_longer(runner: Callable[[str], Runner]) -> None:
    ran = run(runner("default"), pushes=[DENIED] * 3)
    assert ran.status == 0, ran.output
    assert len(ran.pushes) == 4
    assert ran.slept == [15, 30, 60]
    assert ran.output.count("::warning::") == 3
    assert ran.output.splitlines()[-1] == PIN


def test_a_push_denied_four_times_fails_and_names_the_packages_settings(
    runner: Callable[[str], Runner],
) -> None:
    """Under two minutes of waiting, then the one cause left: a package that was there before and is
    not linked to the repository. Nothing is pinned."""
    ran = run(runner("default"), pushes=[DENIED] * 5)
    assert ran.status != 0
    assert len(ran.pushes) == 4
    assert ran.slept == [15, 30, 60]
    (error,) = [line for line in ran.output.splitlines() if line.startswith("::error::")]
    assert "ghcr.io/some-owner/demo-proj/api" in error
    assert "Manage Actions access" in error
    assert f"https://github.com/users/Some-Owner/{SETTINGS}" in ran.output
    assert f"https://github.com/orgs/Some-Owner/{SETTINGS}" in ran.output
    assert "@sha256:" not in ran.output + ran.summary
    assert not [call for call in ran.calls if call[:3] == INSPECT]
    assert ran.calls[-1] == ["logout", "ghcr.io"]


def test_a_push_that_fails_for_any_other_reason_is_not_tried_again(
    runner: Callable[[str], Runner],
) -> None:
    ran = run(runner("default"), pushes=[UNREACHABLE])
    assert ran.status != 0
    assert ran.pushes == [["push", NAME]]
    assert ran.slept == []
    assert "::warning::" not in ran.output
    assert "@sha256:" not in ran.output + ran.summary


@pytest.mark.parametrize("served", ["", "{}", '{"digest": "sha256:short"}', "not json"])
def test_a_tag_the_registry_serves_no_digest_for_fails_and_pins_nothing(
    runner: Callable[[str], Runner], served: str
) -> None:
    ran = run(runner("default"), manifest=served)
    assert ran.status != 0
    assert f"::error::The registry served no digest for {NAME}" in ran.output
    assert ran.summary == ""


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_each_platforms_job_pushes_its_own_tag_and_pins_nothing(
    runner: Callable[[str], Runner], arch: str
) -> None:
    ran = run(runner("both"), f"build-{arch}")
    assert ran.status == 0, ran.output
    (build,) = [call for call in ran.calls if call[0] == "build"]
    assert option(build, "--tag") == [f"{NAME}-{arch}"]
    assert "--platform" not in build, "its runner's own platform"
    assert ran.pushes == [["push", f"{NAME}-{arch}"]]
    assert "@sha256:" not in ran.output + ran.summary


def test_the_joining_job_puts_both_platforms_under_the_one_tag_and_prints_the_pin(
    runner: Callable[[str], Runner],
) -> None:
    """In the registry, from the tags the build jobs pushed, in a directory with no checkout."""
    ran = run(runner("both"))
    assert ran.status == 0, ran.output
    create = ["buildx", "imagetools", "create", "--tag", NAME, f"{NAME}-amd64", f"{NAME}-arm64"]
    assert ran.pushes == [create]
    assert not [call for call in ran.calls if call[0] in {"build", "push"}]
    assert ran.output.splitlines()[-1] == PIN
    assert ran.summary == f"{PIN}\n"


def test_a_join_the_registry_denies_is_tried_again_like_a_push(
    runner: Callable[[str], Runner],
) -> None:
    ran = run(runner("both"), pushes=[DENIED])
    assert ran.status == 0, ran.output
    assert len(ran.pushes) == 2
    assert ran.slept == [15]
    assert ran.output.splitlines()[-1] == PIN


# --- the target, on a host ---


def test_on_a_host_the_target_builds_a_local_image_that_clean_can_find_and_pushes_nothing(
    runner: Callable[[str], Runner],
) -> None:
    on = runner("default")
    _, (build,) = on.make("python-image")
    assert build[0] == "build"
    assert option(build, "--target") == ["prod"]
    assert option(build, "--tag") == ["demo-proj:local"]
    assert build[-1] == "python"
    assert labels(build) == {
        "template-core.checkout": str(on.project.resolve()),  # what `make clean` looks for
        "template-core.image": "demo-proj:local",  # so no other image has its id
    }, "and no repository or commit: there is none outside a GitHub job"


def test_an_image_name_is_passed_to_docker_as_typed_and_nothing_in_it_runs(
    runner: Callable[[str], Runner], tmp_path: Path
) -> None:
    """Neither make nor the recipe's shell expands it: PYTHON_IMAGE is a host variable
    (make/bridge.mk)."""
    marker = tmp_path / "ran"
    name = f"x:y $(shell touch {marker}) $(touch {marker}) `touch {marker}` ; touch {marker}"
    _, (build,) = runner("default").make("python-image", f"PYTHON_IMAGE={name}")
    assert option(build, "--tag") == [name]
    assert labels(build)["template-core.image"] == name
    assert not marker.exists()


# A project's own image, named the way a project names one: from other variables, one of them
# defined further down, so only a variable that make still expands when it is used gives the name.
OWN_IMAGE = """
REGISTRY = registry.example
IMAGE = $(REGISTRY)/$(OWN_NAME)
OWN_NAME = app
HOST_TARGETS += own-image
own-image:
	@echo "own: $(IMAGE)"
"""


@pytest.mark.parametrize(
    ("typed", "name"),
    [([], "registry.example/app"), (["REGISTRY=elsewhere"], "elsewhere/app"), (["IMAGE=x"], "x")],
)
def test_a_variable_named_image_of_the_projects_own_works_as_it_did_before(
    rendered: Rendered, tmp_path: Path, typed: list[str], name: str
) -> None:
    """A host target of the project's that builds `IMAGE` from other make variables: the same with
    the answer on as with it off, which is the render from before the answer existed. And the
    template's target does not read that variable, from the makefile or from the environment."""
    said = {}
    for answer in ("off", "default"):
        out = shutil.copytree(rendered(answer), tmp_path / answer / "demo-proj")
        with (out / "project.mk").open("a") as project_mk:
            project_mk.write(OWN_IMAGE)
        on = Runner(out, tmp_path / answer / "runner")
        said[answer], _ = on.make("own-image", *typed)
    assert said["default"] == said["off"] == f"own: {name}\n"
    _, (build,) = on.make("python-image", *typed, env={"IMAGE": "from-the-environment"})
    assert option(build, "--tag") == ["demo-proj:local"]
