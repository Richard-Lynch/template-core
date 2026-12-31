"""The commit of each release the template calls (tools/workflow_pins.py, D219).

Real git against repos on disk that stand in for GitHub's: each has the release the template names,
so nothing here needs the network or follows a pin's next bump. In the gate
`make workflow-pins-check` asks GitHub about the real ones.
"""

import errno
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from tests.kit import tiers
from tests.kit.files import load
from tests.kit.render import TEMPLATE, commit, git, render
from tools import kept_workflows, workflow_pins
from tools.workflow_pins import SHA, TRUSTED, Constant, Pin

CORE = "template/copier.core.yml"
WEB = "template/web/copier.web.yml"
FORK = "someone/workflows-python"
LIGHTWEIGHT = TRUSTED["ansible_devkit"]  # its tag is the commit; the others' are annotated


@dataclass
class World:
    """A copy of the template's sources, and the repos its releases come from."""

    root: Path
    github: Path

    def files(self) -> dict[str, str]:
        return workflow_pins.question_files()

    def constant(self, name: str) -> Constant:
        (found,) = [c for c in workflow_pins.constants(self.files()) if c.name == name]
        return found

    def released(self, constant: Constant) -> str:
        """The commit the release is at in its own repo, as git there says."""
        ref = f"refs/tags/{constant.tag}^{{commit}}"
        return git(self.github / constant.repo, "rev-parse", ref).strip()

    def edit(self, file: str, old: str, new: str) -> None:
        text = (self.root / file).read_text()
        assert text.count(old) == 1, old
        (self.root / file).write_text(text.replace(old, new))

    def merged(self) -> None:
        """What is on disk now is on main."""
        git(self.root, "update-ref", "refs/remotes/origin/main", commit(self.root))


def repo(path: Path, tag: str, *, annotated: bool = True) -> None:
    path.mkdir(parents=True)
    commit(path, f"{path.parent.name}/{path.name}'s release")  # so that no two have one commit
    git(path, "tag", *(["-a", "-m", tag] if annotated else []), tag)
    commit(path, "after the release")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The question files with no commits yet, and a repo for each release they name."""
    top = tmp_path_factory.mktemp("built")
    root = top / "template-core"
    # The real commits are GitHub's: these repos have their own.
    for file, text in workflow_pins.question_files().items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_text(re.sub(r"  default: [0-9a-f]{40} # v\S+", "  default:", text))
    workflows = Path("template", ".github", "workflows")
    shutil.copytree(TEMPLATE / workflows, root / workflows)
    git(root, "init", "--quiet", "--initial-branch=main")
    for c in workflow_pins.constants(workflow_pins.question_files()):
        repo(top / "github" / c.repo, c.tag, annotated=c.repo != LIGHTWEIGHT)
        if c.name == "workflows":
            repo(top / "github" / FORK, c.tag)
    return top


@pytest.fixture
def world(built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """Every commit written by the updater; main has none of them yet."""
    shutil.copytree(built, tmp_path, dirs_exist_ok=True)
    made = World(tmp_path / "template-core", tmp_path / "github")
    monkeypatch.setattr(workflow_pins, "ROOT", made.root)
    monkeypatch.setattr(workflow_pins, "GITHUB", str(made.github))
    # What the workflows call is read from this copy too.
    monkeypatch.setattr(kept_workflows, "ROOT", made.root)
    monkeypatch.setattr(tiers, "TEMPLATE", made.root)
    assert workflow_pins.main(["update"]) == 0
    return made


def refused(world: World, capsys: pytest.CaptureFixture[str], why: str, *commands: str) -> None:
    """Each command fails for this reason, and what is on disk stays as it was."""
    before = world.files()
    capsys.readouterr()
    for command in commands:
        assert workflow_pins.main([command]) == 1, command
        said = capsys.readouterr().err
        assert re.search(why, said), said
        assert world.files() == before, f"`{command}` wrote something"


# --- a trusted release resolves -------------------------------------------------------------


def test_a_trusted_release_resolves_to_its_full_commit_with_the_release_beside_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """Of an annotated tag and of a lightweight one: the commit, never the tag's own object."""
    found = workflow_pins.trusted(world.files())
    assert {c.name: c.repo for c in found} == TRUSTED
    for c in found:
        released = world.released(c)
        assert SHA.fullmatch(released)
        written = (world.root / c.file).read_text().splitlines()
        assert written[c.lines.stop - 3] == f"  default: {released} # {c.tag}"
        assert str(Pin.of(c)) == f"{c.repo}@{released} # {c.tag}"
    capsys.readouterr()
    assert workflow_pins.main(["check"]) == 0
    assert "ok, 3 checked on GitHub" in capsys.readouterr().out


def test_the_updater_changes_only_the_commits(world: World) -> None:
    """And run again it changes nothing."""
    before = world.files()
    core = before[CORE].replace(world.released(world.constant("workflows")), "f" * 40)
    (world.root / CORE).write_text(core)
    assert workflow_pins.main(["update"]) == 0
    assert world.files() == before
    assert workflow_pins.main(["update"]) == 0
    assert world.files() == before


def workflows(top: Path) -> dict[str, str]:
    found = {p.name: p.read_text() for p in (top / ".github" / "workflows").glob("*.yml")}
    assert found
    return found


def used(node: object) -> list[dict[str, object]]:
    """Every job and step that `uses` something, as YAML reads the workflow."""
    inside = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    here = [node] if isinstance(node, dict) and "uses" in node else []
    return here + [each for value in inside for each in used(value)]


REFERENCE = re.compile(r"(?:\buses: |git\+https://github\.com/)([\w.-]+/[\w.-]+)[^\s@]*@(.+)$")
COMMIT = re.compile(r"[0-9a-f]{40} # v[0-9]\S*")
POPULATED: dict[str, object] = {
    "stacks": ["python", "web", "db", "ansible", "deploy"],
    "kind": "library",  # release.yml, and docs.yml with has_docs
    "has_docs": True,
    "publish_github_ansible": True,
    "publish_galaxy_ansible": True,
    "publish_openartifact_ansible": True,
}


@pytest.fixture(scope="module", params=["blank", "populated"])
def generated(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repo of each owner, with no stack or with all of them."""
    top = tmp_path_factory.mktemp(request.param)
    answers = POPULATED if request.param == "populated" else {"stacks": []}
    for owner in ("Richard-Lynch", "code-is-magic"):
        render(top / owner / "demo-proj", answers, repo_owner=owner)
    return top


@pytest.mark.parametrize("owner", ["Richard-Lynch", "code-is-magic"])
def test_every_reference_of_a_generated_repo_is_at_a_full_commit(
    generated: Path, owner: str
) -> None:
    """Standards RULE-0086, in a clean render: another repo's workflow, action or tool is named by
    its commit with the release beside it, and ours by the very pair this repo has proven."""
    pins = [Pin.of(c) for c in workflow_pins.trusted(workflow_pins.question_files())]
    approved = {pin.repo: f"{pin.sha} # {pin.tag}" for pin in pins}
    toolkit = TRUSTED["ansible_devkit"]
    approved[toolkit] = approved[toolkit].replace(" # ", "#subdirectory=ansible-tools # ")
    called: dict[str, set[str]] = {}
    for file, text in workflows(generated / owner / "demo-proj").items():
        found = [m for line in text.splitlines() if (m := REFERENCE.search(line))]
        outside = [u for u in used(yaml.safe_load(text)) if not str(u["uses"]).startswith("./")]
        assert len([m for m in found if "uses: " in m[0]]) == len(outside), f"{file}: all were read"
        for m in found:
            # The release comment follows the package fragment in a Git URL.
            version = m[2].replace("#subdirectory=ansible-tools", "") if m[1] == toolkit else m[2]
            assert COMMIT.fullmatch(version), f"{file}: {m[0]}"
            if m[1].split("/")[0].lower() in {"richard-lynch", "code-is-magic"}:
                assert m[1] in approved, f"{file}: {m[0]}"
                assert m[2] == approved[m[1]], f"{file}: {m[0]}"
                called.setdefault(m[1], set()).add(file)
    python, devkit = called.pop(TRUSTED["workflows"]), called.pop(TRUSTED["ansible_devkit"])
    assert devkit == {"runner-guards.yml"}
    if generated.name.startswith("blank"):
        assert (python, called) == ({"core.yml", "template-drift.yml"}, {})
    else:
        stacks = {"python.yml", "ansible.yml", "deploy.yml"}
        releases = {"release.yml", "docs.yml", "ansible-publish.yml"}
        assert python == {"core.yml", "template-drift.yml"} | stacks | releases
        assert called == {TRUSTED["workflows_web"]: {"web.yml"}}


@pytest.mark.parametrize("owner", ["Richard-Lynch", "code-is-magic"])
def test_every_checkout_leaves_no_credentials(generated: Path, owner: str) -> None:
    """Standards RULE-0102, in the generated workflows and in ours that they call."""
    texts = workflows(generated / owner / "demo-proj")
    texts |= {str(p): p.read_text() for p in (kept_workflows.KEPT / "code-is-magic").rglob("*.yml")}
    steps = [
        (file, step)
        for file, text in texts.items()
        for step in used(yaml.safe_load(text))
        if str(step["uses"]).startswith("actions/checkout@")
    ]
    assert len({file for file, _ in steps}) > len(texts) // 2, "the checkouts were read"
    for file, step in steps:
        options = step.get("with")
        assert isinstance(options, dict), file
        assert options.get("persist-credentials") is False, file


def lint(repo: Path) -> subprocess.CompletedProcess[str]:
    """The command the zizmor hook runs, without a token, so that it asks GitHub nothing."""
    env = {k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}}
    argv = ["zizmor", "--offline", ".github/workflows"]
    return subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True, check=False)


@pytest.mark.parametrize("owner", ["Richard-Lynch", "code-is-magic"])
def test_no_owner_is_exempt_from_the_pin_policy_and_the_callers_pass_it(
    generated: Path, owner: str
) -> None:
    out = generated / owner / "demo-proj"
    policy = load(out / "zizmor.yml")
    assert policy == {"rules": {"unpinned-uses": {"config": {"policies": {"*": "hash-pin"}}}}}
    assert (TEMPLATE / "zizmor.yml").read_text() == (out / "zizmor.yml").read_text(), "ours too"
    passed = lint(out)
    assert passed.returncode == 0, passed.stdout + passed.stderr


@pytest.mark.parametrize("owner", ["Richard-Lynch", "code-is-magic"])
def test_lint_fails_a_call_by_tag_whoever_owns_it(
    generated: Path, owner: str, tmp_path: Path
) -> None:
    """Standards RULE-0086: a caller that passes at its commit fails with only the tag left."""
    out = generated / owner / "demo-proj"
    example = tmp_path / ".github" / "workflows" / "example.yml"
    example.parent.mkdir(parents=True)
    policy = tmp_path / "zizmor.yml"
    shutil.copy(out / "zizmor.yml", policy)
    pinned = (out / ".github" / "workflows" / "template-drift.yml").read_text()

    def by_tag(repo: str) -> str:
        text, count = re.subn(rf"(uses: {repo}\S*@)[0-9a-f]{{40}} # (v\S+)", r"\1\2", pinned)
        assert count == 1, repo
        return text

    example.write_text(pinned)
    assert lint(tmp_path).returncode == 0
    for repo in (TRUSTED["workflows"], "actions/checkout"):
        example.write_text(by_tag(repo))
        failed = lint(tmp_path)
        assert failed.returncode != 0, repo
        assert failed.stdout.count("error[unpinned-uses]") == 1, failed.stdout + failed.stderr
        assert failed.stdout.count("error[") == 1, failed.stdout

    # An exemption for the owner is what would let ours through, and only ours.
    policy.write_text(policy.read_text() + '        "code-is-magic/*": ref-pin\n')
    example.write_text(by_tag(TRUSTED["workflows"]))
    assert lint(tmp_path).returncode == 0
    example.write_text(by_tag("actions/checkout"))
    assert lint(tmp_path).returncode != 0


def test_this_repos_own_workflows_call_a_proven_release() -> None:
    pins = [Pin.of(c) for c in workflow_pins.trusted(workflow_pins.question_files())]
    approved = {pin.repo: f"{pin.sha} # {pin.tag}" for pin in pins}
    # Match by repository name first so changing just one owner cannot hide a stale call.
    names = {repo.split("/")[1] for repo in approved}
    found = [
        m
        for text in workflows(TEMPLATE).values()
        for line in text.splitlines()
        if (m := REFERENCE.search(line)) and m[1].split("/")[1] in names
    ]
    assert found
    assert [m[0] for m in found if m[2] != approved.get(m[1])] == []


# --- a mismatched origin --------------------------------------------------------------------


@pytest.mark.parametrize("origin", [FORK, "richard-lynch/workflows-python", "code-is-magic/x"])
def test_a_release_of_another_repo_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], origin: str
) -> None:
    """The fork has that very tag, so only the name says that it isn't ours."""
    if not (world.github / origin).exists():
        repo(world.github / origin, world.constant("workflows").tag)
    world.edit(CORE, "depName=code-is-magic/workflows-python", f"depName={origin}")
    refused(world, capsys, "not its trusted origin", "update", "check", "check-all")


def test_no_git_config_sends_the_question_elsewhere(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither a config file's nor the environment's `insteadOf`."""
    want = world.files()
    origin = f"{world.github}/{TRUSTED['workflows']}"
    key = f"url.{world.github / FORK}.insteadOf"
    config = tmp_path / "gitconfig"
    git(tmp_path, "config", "--file", str(config), key, origin)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    for name, value in {"COUNT": "1", "KEY_0": key, "VALUE_0": origin}.items():
        monkeypatch.setenv(f"GIT_CONFIG_{name}", value)
    tag = world.constant("workflows").tag
    redirected = git(tmp_path, "ls-remote", origin, f"refs/tags/{tag}^{{}}").split()[0]
    assert redirected != world.released(world.constant("workflows")), "the config does redirect"
    assert workflow_pins.main(["update"]) == 0
    assert world.files() == want


# --- an unverifiable revision ---------------------------------------------------------------


@pytest.mark.parametrize("revision", ["a fork's commit", "the tag's own object", "a later commit"])
def test_a_commit_that_is_not_the_releases_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], revision: str
) -> None:
    """Each is a full commit id with the right comment: only the origin can tell."""
    c = world.constant("workflows")
    where, what = {
        "a fork's commit": (FORK, f"{c.tag}^{{commit}}"),
        "the tag's own object": (c.repo, c.tag),
        "a later commit": (c.repo, "main"),
    }[revision]
    other = git(world.github / where, "rev-parse", what).strip()
    released = world.released(c)
    assert other != released
    world.edit(CORE, released, other)
    refused(world, capsys, f"is not the commit of .* which is {released}", "check", "check-all")


def fake_git(world: World, monkeypatch: pytest.MonkeyPatch, asked: str) -> None:
    """git, but this shell runs first when it asks another repo; `$real` is git itself."""
    fake = world.root.parent / "bin" / "git"
    fake.parent.mkdir()
    real = shutil.which("git")
    fake.write_text(
        f'#!/bin/sh\nreal={real}\ncase "$1" in fetch|ls-remote)\n{asked}\n;; esac\n'
        'exec "$real" "$@"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")


@pytest.mark.parametrize("annotated", [False, True], ids=["lightweight", "annotated"])
@pytest.mark.parametrize("kind", ["tree", "blob"])
def test_a_release_at_something_else_than_a_commit_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], kind: str, *, annotated: bool
) -> None:
    """A tag can be at a tree or a file, whose id looks like a commit's."""
    c = world.constant("workflows")
    origin, released = world.github / c.repo, world.released(c)
    (origin / "file").write_text("no commit\n")
    commit(origin, "a file")
    target = {"tree": "main^{tree}", "blob": "main:file"}[kind]
    git(origin, "tag", "--force", *(["-a", "-m", "x"] if annotated else []), c.tag, target)
    named = git(origin, "rev-parse", f"{c.tag}^{{}}").strip()
    assert git(origin, "cat-file", "-t", named).strip() == kind
    why = rf"cannot verify {c.repo} {c.tag}: .*expected commit type.* {kind}"
    refused(world, capsys, why, "update", "check", "check-all")
    world.edit(CORE, released, named)
    refused(world, capsys, why, "update", "check", "check-all")


def test_a_tag_whose_commit_the_origin_leaves_out_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Half an answer, a list of refs without the annotated tag's commit or the tag's object alone,
    doesn't make the tag's own id a commit."""
    c = world.constant("workflows")
    origin, released = world.github / c.repo, world.released(c)
    own = git(origin, "rev-parse", c.tag).strip()
    assert own != released
    fake_git(
        world,
        monkeypatch,
        f'case "$*" in *"{origin} "*)\n'
        """if [ "$1" = ls-remote ]; then "$real" "$@" | grep -v '{}$'; exit; fi\n"""
        f'"$real" -C "{origin}" cat-file tag {c.tag} | "$real" hash-object -w -t tag --stdin\n'
        f'exec "$real" update-ref refs/tags/{c.tag} {own}\n'
        ";; esac",
    )
    why = rf"cannot verify {c.repo} {c.tag}: "
    refused(world, capsys, why, "update", "check", "check-all")
    world.edit(CORE, released, own)
    refused(world, capsys, why, "update", "check", "check-all")


# --- no provenance --------------------------------------------------------------------------


def no_release(world: World, _: pytest.MonkeyPatch) -> None:
    tag = world.constant("workflows_web").tag
    git(world.github / TRUSTED["workflows_web"], "tag", "-d", tag)


def no_repo(world: World, _: pytest.MonkeyPatch) -> None:
    (world.github / TRUSTED["workflows_web"]).rename(world.github / "gone")


def web_page(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_git(world, monkeypatch, "echo '<html>sign in to this network</html>'; exit 0")


def silence(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow_pins, "TIMEOUT", 1)
    fake_git(world, monkeypatch, "sleep 60")


@pytest.mark.parametrize(
    ("missing", "why"),
    [
        (no_release, r"cannot verify code-is-magic/workflows-web v\S+: .*couldn't find remote ref"),
        (no_repo, r"cannot verify code-is-magic/workflows-web v\S+: git fetch exited"),
        (web_page, r"cannot verify .*: git rev-parse exited"),
        (silence, r"cannot verify .* no answer in 1s"),
    ],
)
def test_without_provenance_no_pin_changes(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: Callable[[World, pytest.MonkeyPatch], None],
    why: str,
) -> None:
    """One release that nobody confirms, the last asked, holds back every other pin's change too."""
    world.edit(CORE, world.released(world.constant("workflows")), "f" * 40)
    missing(world, monkeypatch)
    refused(world, capsys, why, "update")
    world.edit(CORE, "f" * 40, world.released(world.constant("workflows")))
    refused(world, capsys, why, "check", "check-all")


# --- a file that can't be written -----------------------------------------------------------


def full_disk(monkeypatch: pytest.MonkeyPatch, file: str, *, for_good: bool) -> None:
    """Writing ``file`` stops half way: the first time, or each time."""
    write, failed = Path.write_text, []

    def write_text(path: Path, text: str) -> int:
        if path.as_posix().endswith(file) and (for_good or not failed):
            failed.append(path)
            write(path, text[: len(text) // 2])
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        return write(path, text)

    monkeypatch.setattr(Path, "write_text", write_text)


@pytest.mark.parametrize("file", [CORE, WEB])
def test_a_failed_write_puts_every_file_back(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], file: str
) -> None:
    """Both files change, so whichever fails, the other is written before it or never."""
    want = world.files()
    world.edit(CORE, world.released(world.constant("workflows")), "e" * 40)
    world.edit(WEB, world.released(world.constant("workflows_web")), "f" * 40)
    with monkeypatch.context() as patch:
        full_disk(patch, file, for_good=False)
        refused(world, capsys, f"cannot write {file}: No space left.* no pin changed", "update")
    assert workflow_pins.main(["update"]) == 0
    assert world.files() == want


def test_a_file_that_cannot_be_put_back_is_named(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one case that leaves a file changed says so, and still puts the others back."""
    world.edit(CORE, world.released(world.constant("workflows")), "e" * 40)
    world.edit(WEB, world.released(world.constant("workflows_web")), "f" * 40)
    before = world.files()
    full_disk(monkeypatch, WEB, for_good=True)
    capsys.readouterr()
    assert workflow_pins.main(["update"]) == 1
    assert f"restore from git: {WEB}\n" in capsys.readouterr().err
    assert {f for f, text in world.files().items() if text != before[f]} == {WEB}


# --- invalid and omitted pins ---------------------------------------------------------------

SECRET = "not-to-be-shown"  # ruff: ignore[hardcoded-password-string] no secret: what no message may repeat


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        " # {tag}",
        " {sha:.12} # {tag}",
        " {tag} # {tag}",
        " main # {tag}",
        " 1234567 # {tag}",
        ' "{sha}" # {tag}',
        " {sha}0 # {tag}",
        " {upper} # {tag}",
        " {sha}",
        " {sha} # v0.0.1",
        " {sha} # {tag} " + SECRET,
        f" {SECRET} # {{tag}}",
    ],
)
def test_an_invalid_pin_is_refused_and_the_updater_repairs_it(
    world: World, capsys: pytest.CaptureFixture[str], invalid: str
) -> None:
    want, c = world.files(), world.constant("workflows")
    sha = world.released(c)
    bad = invalid.format(sha=sha, tag=c.tag, upper="A" + sha[1:].upper())
    world.edit(CORE, f"  default: {sha} # {c.tag}\n", f"  default:{bad}\n")
    refused(world, capsys, "workflows_sha.*run `make workflow-pins`", "check", "check-all")
    workflow_pins.main(["check"])
    assert SECRET not in "".join(capsys.readouterr())
    assert workflow_pins.main(["update"]) == 0
    assert world.files() == want


@pytest.mark.parametrize(
    "tag", ["main", "v4", "v4.0", "v4.0.1-rc1", "4.0.1", "v\u0664.\u0660.\u0661"]
)
def test_a_floating_or_inexact_release_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], tag: str
) -> None:
    """Each exists in the repo, so only its shape says that it isn't a release."""
    c = world.constant("workflows")
    if tag != "main":
        git(world.github / c.repo, "tag", tag, world.released(c))
    world.edit(CORE, f"  default: {c.tag} #", f"  default: {tag} #")
    refused(world, capsys, "not an exact release", "update", "check", "check-all")


def pair(world: World, name: str) -> tuple[str, str]:
    """The two blocks of a constant, as they are in its file."""
    c = world.constant(name)
    lines = (world.root / c.file).read_text().splitlines(keepends=True)
    block = "".join(lines[c.lines.start - 1 : c.lines.stop - 1])
    ref, sha = block.split(f"{name}_sha:")
    return ref, f"{name}_sha:{sha}"


def test_an_omitted_pin_is_refused(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    ref, sha = pair(world, "workflows")
    commands = ("update", "check", "check-all")
    world.edit(CORE, sha, "")
    refused(world, capsys, r"copier\.core\.yml:\d+: a release with no commit", *commands)
    world.edit(CORE, ref, ref.replace(" # renovate: ", " # "))
    refused(world, capsys, "no release constant and commit for: workflows$", *commands)
    world.edit(CORE, ref.replace(" # renovate: ", " # "), "")
    refused(world, capsys, "no release constant and commit for: workflows$", *commands)


OTHER = "a" * 40
# What copier would read in place of the pair, which stays in the file as it was.
TRICKS = {
    "again": "workflows_sha:\n  type: str\n  default: {other}\n  when: false\n",
    "again, quoted": '"workflows_sha": {{type: str, default: {other}, when: false}}\n',
    "again, escaped": '"workflows\\x5fsha": {{type: str, default: {other}, when: false}}\n',
    "the tag again": "workflows_ref: {{type: str, default: main, when: false}}\n",
    "through an anchor": "x: &x {{type: str, default: {other}, when: false}}\nworkflows_sha: *x\n",
}


@pytest.mark.parametrize("file", [CORE, WEB, "copier.yml"])
@pytest.mark.parametrize("trick", TRICKS)
def test_yaml_cannot_put_another_value_in_place_of_the_pair(
    world: World, capsys: pytest.CaptureFixture[str], trick: str, file: str
) -> None:
    text = (world.root / file).read_text()
    added = TRICKS[trick].format(other=OTHER)
    # copier.yml's own document is its first: before the next one starts.
    text = text.replace("\n---\n", f"\n{added}---\n", 1) if file == "copier.yml" else text + added
    (world.root / file).write_text(text)
    refused(world, capsys, "copier reads another", "update", "check", "check-all")


@pytest.mark.parametrize("field", [f"default: {OTHER}", "when: true", "<<: {default: x}"])
def test_a_field_added_to_the_pair_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], field: str
) -> None:
    """Below the lines the pair is read from, where YAML's last value would win."""
    _, sha = pair(world, "workflows")
    world.edit(CORE, sha, f"{sha}  {field}\n")
    refused(world, capsys, "copier reads another", "update", "check", "check-all")


def test_a_file_that_is_not_yaml_is_refused_without_quoting_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    (world.root / WEB).write_text((world.root / WEB).read_text() + f"{SECRET}: [\n")
    refused(world, capsys, rf"^workflow-pins: {WEB}: not YAML, line \d+$", "update", "check")


PYTHON = "uses: code-is-magic/workflows-python/.github/workflows/python.yml"
SHARED = "uses: {{ shared_owner }}/{{ workflows_repo }}/.github/workflows/python.yml"
DEVKIT = "run: git+https://github.com/code-is-magic/devkit-core"


@pytest.mark.parametrize(
    "call",
    [
        f"{PYTHON}@main",
        PYTHON.replace("code-is-magic", "Richard-Lynch")
        + "@{{ workflows_sha }} # {{ workflows_ref }}",
        'uses: "code-is-magic/workflows-python/.github/workflows/python.yml@v4"',
        f"{PYTHON}@{{{{ workflows_ref }}}}",
        f"{PYTHON}@{{{{ workflows_ref }}}} # {{{{ workflows_ref }}}}",
        f"{PYTHON}@{{{{ workflows_sha }}}}",
        f"{PYTHON}@{{{{ workflows_sha }}}} # v0.0.1",
        f"{PYTHON}@{{{{ workflows_sha }}}} # {{{{ workflows_ref }}}} or so",
        f"{PYTHON}@{{{{ workflows_sha[:12] }}}} # {{{{ workflows_ref }}}}",
        f"{PYTHON}@{{{{ workflows_web_sha }}}} # {{{{ workflows_ref }}}}",
        f"{PYTHON}@{'e' * 40} # {{{{ workflows_ref }}}}",
        f"{PYTHON}@ # {{{{ workflows_ref }}}}",
        PYTHON,
        PYTHON.replace("code-is-magic", "CODE-IS-MAGIC") + "@v0.0.1",
        f"{SHARED}@{{{{ workflows_ref }}}}",
        f"{SHARED}@{{{{ workflows_sha }}}}",
        SHARED.replace("{{ workflows_repo }}", "another")
        + "@{{ workflows_sha }} # {{ workflows_ref }}",
        f"{DEVKIT}@{{{{ ansible_devkit_ref }}}}",
        f"{DEVKIT}@{{{{ ansible_devkit_sha }}}} # {{{{ ansible_devkit_ref }}}}",
        f"{DEVKIT}@{{{{ ansible_devkit_sha }}}}#subdirectory=python # {{{{ ansible_devkit_ref }}}}",
        f"{DEVKIT}@{{{{ ansible_devkit_sha }}}}",
        f"{DEVKIT}@{{{{ workflows_sha }}}} # {{{{ ansible_devkit_ref }}}}",
        DEVKIT,
    ],
)
def test_a_call_at_anything_but_a_pinned_release_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], call: str
) -> None:
    assert workflow_pins.main(["check"]) == 0
    workflow = world.root / "template" / ".github" / "workflows" / "new.yml"
    workflow.write_text(f"jobs:\n  x:\n    {call}\n")
    refused(world, capsys, "at something else than a pinned release", "check", "check-all")


def test_a_call_at_a_proven_commit_is_accepted_however_it_is_written(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """So that the refusals above are of the reference, not of the line."""
    workflow = world.root / "template" / ".github" / "workflows" / "new.yml"
    c = world.constant("workflows")
    quoted = PYTHON.replace("uses: ", 'uses: "') + f'@{world.released(c)}" # {c.tag}'
    lines = [
        f"{PYTHON}@{{{{ workflows_sha }}}} # {{{{ workflows_ref }}}}",
        f"{SHARED}@{{{{ workflows_sha }}}} # {{{{ workflows_ref }}}}",
        DEVKIT + "@{{ ansible_devkit_sha }}#subdirectory=ansible-tools # {{ ansible_devkit_ref }}",
        quoted,
    ]
    workflow.write_text("jobs:\n" + "".join(f"  x{n}:\n    {s}\n" for n, s in enumerate(lines)))
    assert workflow_pins.main(["check"]) == 0, capsys.readouterr().err


def test_a_call_that_follows_a_constant_to_another_owner_is_refused(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """The pins stay as they are; what the template puts before `@` no longer matches them."""
    assert workflow_pins.main(["check"]) == 0
    world.edit(CORE, "  default: code-is-magic", "  default: someone")
    refused(world, capsys, "pinned release: .*someone/workflows-python/", "check", "check-all")


# --- main ------------------------------------------------------------------------------------


def test_a_release_never_moves(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    """Its repo has the tag at another commit than main holds: neither the updater nor a hand edit
    takes it, and a full run says so with nothing changed here."""
    world.merged()
    c = world.constant("workflows")
    recorded = world.released(c)
    git(world.github / c.repo, "tag", "-f", "-a", "-m", "moved", c.tag, "main")
    refused(world, capsys, "a release never moves", "update")
    refused(world, capsys, "is not the commit of", "check-all")
    world.edit(CORE, recorded, world.released(c))
    refused(world, capsys, "a release never moves", "check", "check-all")


def test_only_a_changed_pin_needs_github_but_in_a_full_run(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world.merged()
    c = world.constant("workflows")
    git(world.github / c.repo, "tag", "v99.0.0", "main")
    monkeypatch.setattr(workflow_pins, "GITHUB", str(world.github / "offline"))
    capsys.readouterr()
    assert workflow_pins.main(["check"]) == 0
    assert "ok, 0 checked on GitHub, 3 as on main" in capsys.readouterr().out
    refused(world, capsys, "cannot verify", "check-all")
    text = (world.root / CORE).read_text()
    ref, sha = pair(world, "workflows")
    new = git(world.github / c.repo, "rev-parse", "main").strip()
    bumped = (ref + sha).replace(c.tag, "v99.0.0").replace(world.released(c), new)
    (world.root / CORE).write_text(text.replace(ref + sha, bumped))
    refused(world, capsys, "cannot verify code-is-magic/workflows-python v99.0.0", "check")
    monkeypatch.setattr(workflow_pins, "GITHUB", str(world.github))
    assert workflow_pins.main(["check"]) == 0
    assert f"{c.repo}@{new} # v99.0.0" in capsys.readouterr().out


def test_renovate_moves_a_release_and_its_commit_together(world: World) -> None:
    """renovate.json5's manager finds every pair and nothing else, and its rewrite (in what it
    matched, each value replaced wherever it is) is a pair this tool accepts."""
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    (manager,) = [m for m in config["customManagers"] if "copier constants" in m["description"]]
    (pattern,) = manager["matchStrings"]
    assert "autoReplaceStringTemplate" not in manager
    renovate = re.compile(pattern.replace("(?<", "(?P<"))
    found = {}
    for file, text in world.files().items():
        assert any(re.search(p.strip("/"), file) for p in manager["managerFilePatterns"]), file
        matches, new = list(renovate.finditer(text)), text
        found |= {m["depName"]: (m["currentValue"], m["currentDigest"]) for m in matches}
        for m in matches:
            rewrite = m[0].replace(m["currentValue"], "v99.0.0").replace(m["currentDigest"], OTHER)
            new = new.replace(m[0], rewrite)
        (world.root / file).write_text(new)
    pins = [Pin.of(c) for c in workflow_pins.trusted(world.files())]
    assert {pin.repo: (pin.tag, pin.sha) for pin in pins} == dict.fromkeys(
        TRUSTED.values(), ("v99.0.0", OTHER)
    )
    assert found.keys() == set(TRUSTED.values())


def test_the_gate_checks_the_pins_and_a_full_run_checks_them_all() -> None:
    makefile = (TEMPLATE / "Makefile").read_text()
    assert re.search(r"^check: .*\bworkflow-pins-check ", makefile, re.MULTILINE)
    assert re.search(r"^check-full: .*\bworkflow-pins-check-all ", makefile, re.MULTILINE)


def test_the_tool_says_how_it_is_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert workflow_pins.main([]) == 2
    assert workflow_pins.main(["other"]) == 2
    assert "update|check|check-all" in capsys.readouterr().err
