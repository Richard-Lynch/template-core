"""Layer contracts: every layer, every combination, automatically (plan §3, §10).

- ownership: each rendered path is owned, seeded or example; seeds are written once and carry the
  seeded header, owned config carries the managed header, and the template never writes a project
  path;
- a layer changes only its own directory and its declared `shared` paths;
- each layer has its CODEOWNERS line; every top-level directory a valid PURPOSE.md; every module a
  valid MODULE.md; REPO.md matches the answers;
- every pin has a Renovate manager; the config overlays never replace the base's lists.
"""

import ast
import fnmatch
import glob
import importlib.util
import json
import re
import shutil
import subprocess
import tarfile
import tomllib
from collections import Counter
from pathlib import Path, PurePosixPath

import pathspec
import pytest
import yaml
from jinja2 import Environment

from tests.conftest import Project, params
from tests.kit.answers import answers
from tests.kit.docs import assert_docs_check, assert_frontmatter
from tests.kit.files import load
from tests.kit.ignores import assert_ignore_rules, ignored
from tests.kit.render import TEMPLATE, TemplateRepo, commit, git, render
from tests.kit.tiers import layers, questions

ALL = params()
HEADER_LINES = 5  # where devkit-core's `dk template-why` looks for a header
HEADERS = {"managed by template-core": "owned", "seeded by template-core": "seeded"}
# A row of a layer doc's table of the files that can't carry a header: (`globs` | owner | why).
HEADERLESS = re.compile(r"^\| (`[^|]+`) \| (owned|seeded|example) \| [^|]+ \|$", re.MULTILINE)


class CopierLoader(yaml.SafeLoader):
    """Reads copier.yml, whose later documents are `!include` lines."""


CopierLoader.add_constructor("!include", lambda loader, node: None)


def copier_settings() -> dict[str, object]:
    (settings, *_) = yaml.load_all((TEMPLATE / "copier.yml").read_text(), Loader=CopierLoader)
    assert isinstance(settings, dict)
    return settings


def rendered_patterns(key: str, package: str, *, ansible_project: bool) -> list[str]:
    patterns = copier_settings()[key]
    assert isinstance(patterns, list)
    seeds = "automation" if ansible_project else ".no-ansible-project"  # the default root
    names = {"package_name": package}
    names |= {"ansible_project_seeds": seeds, "ansible_project_top": seeds}
    text = [str(p) for p in patterns]
    for name, value in names.items():
        written = re.compile(rf"\{{\{{ {name}(?: \| default\([^)]*\))? \}}\}}")
        text = [written.sub(value, p) for p in text]
    return text


def files(out: Path) -> list[str]:
    """What the render wrote: the index as it was staged after rendering, else the tree."""
    if (out / ".git").exists():
        return sorted(git(out, "ls-files").splitlines())
    return sorted(
        str(p.relative_to(out))
        for p in out.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(out).parts
    )


def test_seeds_are_written_once() -> None:
    """S9: each `_skip_if_exists` seed is also excluded on update unless its layer is reseeded."""
    settings = copier_settings()
    seeds = settings["_skip_if_exists"]
    excludes = settings["_exclude"]
    assert isinstance(seeds, list)
    assert isinstance(excludes, list)
    reseed = re.compile(
        r"\{% if _copier_operation == 'update' and '([\w-]+)' not in reseed %\}(.+)\{% endif %\}"
    )
    guarded = {m[2]: m[1] for e in excludes if (m := reseed.fullmatch(str(e)))}
    assert set(seeds) == set(guarded), "keep _skip_if_exists and the reseed excludes in step"
    root_owned: dict[str, str] = {}
    for name, declared in layers().items():
        paths = declared.get("root_owned", [])
        assert isinstance(paths, list)
        root_owned |= {f"/{path}": name for path in paths}
    for seed, layer in guarded.items():
        if seed.startswith(
            "/{{ ansible_project_"
        ):  # where its answer says, not in its own directory
            assert layer == "ansible-project", seed
            continue
        owner = seed.split("/")[1] if seed.count("/") > 1 else root_owned.get(seed, "core")
        assert layer == owner, seed
    # A layer's seed inside another layer's seeded directory (db's in python's `common`) is
    # re-included when its own layer is reseeded, and the layer declares the path `shared`.
    reinclude = re.compile(
        r"\{% if _copier_operation == 'update' and '(\w+)' in reseed %\}!(.+)\{% endif %\}"
    )
    for layer, path in (m.groups() for e in excludes if (m := reinclude.fullmatch(str(e)))):
        assert any(path.startswith(f"{seed}/") for seed in guarded), f"{path}: not in a seed"
        shared = layers()[layer]["shared"]
        assert isinstance(shared, list)
        assert any(fnmatch.fnmatch(path.lstrip("/"), str(g)) for g in shared), path


@pytest.mark.parametrize("operation", ["copy", "update"])
def test_no_pattern_excludes_everything_for_want_of_an_answer(operation: str) -> None:
    """An update renders `_exclude` with a repo's old answers and `_skip_if_exists` with none: a
    name that is not there leaves `/`, which is every file, and copier says nothing."""
    settings = copier_settings()
    old = {"stacks": [], "reseed": [], "features": [], "_copier_operation": operation}
    for key in ("_exclude", "_skip_if_exists"):
        patterns = settings[key]
        assert isinstance(patterns, list)
        for pattern in patterns:
            rendered = Environment(autoescape=True).from_string(str(pattern)).render(old)
            assert not re.fullmatch(r"!?/+(PURPOSE\.md)?", rendered), pattern


def stack_choices(core: str) -> set[str]:
    """The stacks that a copier.core.yml offers."""
    (choices,) = [document["stacks"]["choices"] for document in yaml.safe_load_all(core)]
    return set(choices.values())


def rendered(template: Path, out: Path, answers: dict[str, object]) -> dict[str, tuple[str, int]]:
    """Each file's text and mode, but for the line that says which template it came from."""
    render(out, answers, template=template)
    found = {}
    for name in files(out):
        text = (out / name).read_bytes().decode(errors="replace")
        kept = [line for line in text.splitlines(keepends=True) if "_src_path: " not in line]
        found[name] = ("".join(kept), (out / name).stat().st_mode & 0o777)
    return found


def test_a_new_stack_changes_nothing_for_a_repo_without_it(tmp_path: Path) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/497 A3, for every stack still to come:
    a change that adds one renders what its base does for the answers that a repo has already."""
    base = git(TEMPLATE, "merge-base", "refs/remotes/origin/main", "HEAD").strip()
    core = "template/copier.core.yml"
    before = stack_choices(git(TEMPLATE, "show", f"{base}:{core}"))
    added = stack_choices((TEMPLATE / core).read_text()) - before
    if not added:
        return  # nothing to compare; a skip would be a lost test (tests/kit/combinations.py)
    old, new = tmp_path / "old", tmp_path / "new"
    archive = tmp_path / "base.tar"
    git(TEMPLATE, "archive", f"--output={archive}", base, "copier.yml", "template")
    with tarfile.open(archive) as packed:
        packed.extractall(old, filter="data")
    shutil.copytree(TEMPLATE / "template", new / "template", ignore=shutil.ignore_patterns("*.pyc"))
    shutil.copy2(TEMPLATE / "copier.yml", new / "copier.yml")
    collection = {"publish_github_ansible": True, "publish_galaxy_ansible": True}
    for number, given in enumerate(
        [
            {"stacks": []},
            {"stacks": ["ansible"]},
            {"stacks": ["ansible"], **collection},
            {"stacks": ["deploy"]},
            {"stacks": ["python"], "kind": "library"},
            {"stacks": sorted(before), **collection},
        ]
    ):
        was = rendered(old, tmp_path / f"old-{number}", dict(given))
        now = rendered(new, tmp_path / f"new-{number}", dict(given))
        assert sorted(was) == sorted(now), given
        assert [name for name in was if was[name] != now[name]] == [], (added, given)


def test_every_pattern_is_anchored() -> None:
    """An unanchored pattern matches at any depth (`README.md` would hit every README)."""
    settings = copier_settings()
    for key in ("_exclude", "_skip_if_exists"):
        patterns = settings[key]
        assert isinstance(patterns, list)
        for pattern in patterns:
            bare = re.sub(r"\{%.*?%\}", "", str(pattern)).removeprefix("!")  # `!`: re-included
            assert not bare or bare.startswith("/"), f"{key}: {pattern}"


def test_every_stack_has_a_stack_mk_and_the_lists_keep_their_names() -> None:
    """D204: a repo's `project.mk` appends to the STACK_* lists, and make says nothing about a list
    nobody reads. So a v2 release keeps those names, and `<stack>/stack.mk`."""
    source = TEMPLATE / "template"
    # db's verbs live in python's
    for layer in (name for name in layers() if name != "db"):
        assert any((source / layer / name).is_file() for name in ("stack.mk", "stack.mk.jinja"))
    renamed = [
        str(path.relative_to(source))
        for path in source.rglob("*")
        if path.is_file() and re.search(r"LAYER_[A-Z]|layer\.mk", path.read_text(errors="ignore"))
    ]
    assert not renamed


def headerless(out: Path) -> dict[str, str]:
    """The files the docs list as having no header, as globs, and the owner they give each."""
    return {
        pattern: row[2]
        for doc in sorted((out / "docs" / "template").glob("*.md"))
        for row in HEADERLESS.finditer(
            doc.read_text().partition("\n## Files without an ownership header\n")[2]
        )
        for pattern in re.findall(r"`([^`]+)`", row[1])
    }


def label(out: Path, path: str, listed: dict[str, str]) -> str | None:
    """Whose ``path`` says it is: its header (the earliest, in its first lines), else the docs."""
    head = "\n".join((out / path).read_text().splitlines()[:HEADER_LINES]).lower()
    said = [(head.index(words), owner) for words, owner in HEADERS.items() if words in head]
    if said:
        return min(said)[1]
    return next((o for g, o in listed.items() if PurePosixPath(path).full_match(g)), None)


def true_owner(path: str, package: str, seeded: pathspec.PathSpec) -> str:
    """What an update does to ``path``, from copier.yml. The python example's code is `example`."""
    if path.startswith((f"python/src/{package}/modules/hello/", "python/tests/modules/hello/")):
        return "example"
    return "seeded" if seeded.match_file(path) else "owned"


def project_path_problems(project: Project, path: str) -> list[str]:
    """The template never writes a project path (plan §3)."""
    module = re.match(rf"python/src/{re.escape(project.package)}/modules/([^/]+)/", path)
    found = (
        [f"writes a project module: {path}"]
        if module and module[1] not in {"hello", "common"}
        else []
    )
    if path.startswith(("logs/", "data/")) and not path.endswith("/PURPOSE.md"):
        found.append(f"writes local-only data: {path}")
    if (
        path.startswith("docs/")
        and path != "docs/PURPOSE.md"
        and not path.startswith("docs/template/")
    ):
        found.append(f"writes the project's docs: {path}")
    if path.startswith(".claude/skills/") and not path.startswith(".claude/skills/template-"):
        found.append(f"writes a project skill: {path}")
    return found


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_ownership(project: Project) -> None:
    """Every path is owned, seeded or example, and says which; no project path is written."""
    patterns = rendered_patterns(
        "_skip_if_exists", project.package, ansible_project=project.ansible_project
    )
    seeded = pathspec.GitIgnoreSpec.from_lines(patterns)
    listed = headerless(project.path)
    wrong = [
        f"{path}: it is {owner}, and says {said or 'nothing'}"
        for path in files(project.path)
        if (owner := true_owner(path, project.package, seeded))
        != (said := label(project.path, path, listed))
    ]
    wrong += [p for path in files(project.path) for p in project_path_problems(project, path)]
    assert not wrong, "\n".join(wrong)
    examples = [path for path in files(project.path) if "/modules/hello/" in path]
    assert not [path for path in examples if seeded.match_file(path)], "never seeded (S9)"


POPULATED: dict[str, object] = {
    "stacks": list(layers()),
    "interfaces": ["rest", "mcp", "cli", "worker"],
    "has_docs": True,
}


@pytest.mark.parametrize("given", [{"stacks": []}, POPULATED], ids=["blank", "populated"])
def test_labels_agree_with_template_why(
    released: TemplateRepo, tmp_path: Path, given: dict[str, object]
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/515: `make template-why` gives each
    file the owner that its label gives and that an update acts on. The labels break no file."""
    out = render(tmp_path / "demo-proj", given, template=released.path, vcs_ref="v1.0.0")
    commit(out)
    paths, listed = files(out), headerless(out)
    patterns = rendered_patterns("_skip_if_exists", "demo_proj", ansible_project=given is POPULATED)
    seeded = pathspec.GitIgnoreSpec.from_lines(patterns)
    why = subprocess.run(
        ["dk", "template-why", *paths], cwd=out, capture_output=True, text=True, check=True
    ).stdout
    assert "render skipped" not in why
    resolved = dict(re.findall(r"^(\S.*)\n  owner: (\w+) ", why, re.MULTILINE))
    assert resolved == {path: true_owner(path, "demo_proj", seeded) for path in paths}
    assert resolved == {path: label(out, path, listed) for path in paths}
    for path in paths:
        text = (out / path).read_text()
        if path.endswith(".py"):
            ast.parse(text)
        elif path.endswith((".json", ".json5", ".toml", ".yml", ".yaml")):
            load(out / path)
        assert "#!" not in "\n".join(text.splitlines()[1:3]), f"{path}: its shebang isn't first"
    if given is POPULATED:
        unused = [g for g in listed if not any(PurePosixPath(p).full_match(g) for p in paths)]
        assert not unused, f"listed without a header, and not there: {unused}"


def answer_sets() -> list[pytest.ParameterSet]:
    return [pytest.param(name, id=name) for name in layers()]


@pytest.mark.parametrize("layer", answer_sets())
def test_a_layer_touches_only_its_directory_and_shared(tmp_path: Path, layer: str) -> None:
    declared = layers()[layer]
    shared = declared["shared"]
    assert isinstance(shared, list)
    every = list(layers())
    with_layer = render(tmp_path / "on" / "demo-proj", stacks=every)
    without = render(tmp_path / "off" / "demo-proj", stacks=[s for s in every if s != layer])
    on, off = set(files(with_layer)), set(files(without))
    differing = {p for p in on | off if p not in on or p not in off}
    differing |= {
        p for p in on & off if (with_layer / p).read_bytes() != (without / p).read_bytes()
    }
    allowed = [f"{layer}/*", ".copier-answers.yml", *map(str, shared)]
    stray = sorted(p for p in differing if not any(fnmatch.fnmatch(p, g) for g in allowed))
    assert not stray, f"{layer} changes paths it doesn't declare in layer.toml `shared`: {stray}"
    # A root file the layer owns is declared shared too (it is outside the layer's directory).
    root_owned = declared.get("root_owned", [])
    assert isinstance(root_owned, list)
    assert set(map(str, root_owned)) <= set(map(str, shared))


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_codeowners_has_a_line_per_layer(project: Project) -> None:
    lines = (project.path / ".github" / "CODEOWNERS").read_text().splitlines()
    assert "* @Richard-Lynch" in lines  # the default `codeowners`
    stacks = answers(project.path)["stacks"]
    assert isinstance(stacks, list)
    for name in layers():
        assert (f"/{name}/ @Richard-Lynch" in lines) is (name in stacks), name


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_self_describing_docs(project: Project) -> None:
    """REPO.md, a PURPOSE.md in every top-level directory and a MODULE.md in every module."""
    out = project.path
    assert_docs_check(out)  # devkit-core's own check, as `make lint` runs it
    repo = assert_frontmatter(out / "REPO.md", "repo")
    assert repo["stacks"] == answers(out)["stacks"]
    assert_text_markers(out / "REPO.md")
    for directory in sorted(p for p in out.iterdir() if p.is_dir() and not p.name.startswith(".")):
        purpose = assert_frontmatter(directory / "PURPOSE.md", "purpose")
        assert purpose["name"] == directory.name
        if purpose["committed"] is False:
            assert ignored(out, f"{directory.name}/anything"), directory.name
            assert not ignored(out, f"{directory.name}/PURPOSE.md"), directory.name
    for module in sorted(out.glob("python/src/*/modules/*/")):
        meta = assert_frontmatter(module / "MODULE.md", "module")
        assert meta["name"] == module.name
        served = {p.stem for p in (module / "adapters").glob("*.py")} & {"rest", "mcp", "cli"}
        interfaces = meta["interfaces"]
        assert isinstance(interfaces, list)
        assert set(interfaces) == served, module.name


def assert_text_markers(path: Path) -> None:
    text = path.read_text()
    start, end = text.index("<!-- dk:index:start -->"), text.index("<!-- dk:index:end -->")
    assert start < end


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_ignore_files_hide_what_is_local_and_nothing_else(project: Project) -> None:
    assert_ignore_rules(project.path)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_config_overlays_extend_the_base(project: Project) -> None:
    """S10: the seeded overlays extend the owned bases and never replace their lists."""
    if not project.python:
        pytest.skip("no python stack")
    python = project.path / "python"
    ruff = tomllib.loads((python / "ruff.toml").read_text())
    assert ruff["extend"] == "ruff.base.toml"
    lint = ruff.get("lint", {})
    banned = {"select", "per-file-ignores"} & (set(ruff) | set(lint))
    banned |= {"banned-api"} & set(lint.get("flake8-tidy-imports", {}))
    assert not banned, (
        f"ruff.toml replaces the base's {banned}: use extend-select, extend-per-file-ignores"
    )
    assert tomllib.loads((python / "pyrefly.toml").read_text())["extends"] == "pyrefly.base.toml"
    deptry = tomllib.loads((python / "pyproject.toml").read_text())["tool"]["deptry"]
    assert deptry["known_first_party"] == [project.package]
    base = tomllib.loads((python / "ruff.base.toml").read_text())
    decorators = base["lint"]["pep8-naming"]["classmethod-decorators"]
    assert "pydantic.model_validator" not in decorators  # friction #7


# Files Renovate's managers read (the default ones and config-renovate's custom ones), by path.
# Python files count only with a `# renovate:` pin (config-renovate's custom manager needs one).
RENOVATE_FILES = re.compile(
    r"(^|/)Dockerfile$"  # dockerfile, and config-renovate's ARG manager
    r"|(^|/)(docker-)?compose[^/]*\.ya?ml$"  # docker-compose
    r"|^\.github/workflows/[^/]+\.ya?ml$"  # github-actions
    r"|(^|/)\.pre-commit-config\.ya?ml$"  # pre-commit
    r"|^\.devcontainer/devcontainer(-lock)?\.json$"  # devcontainer (the lock: template-core's)
    r"|(^|/)\.python-version$"  # pyenv
    r"|(^|/)pyproject\.toml$"  # pep621
    r"|(^|/)(package\.json|pnpm-workspace\.yaml)$"  # npm
    r"|(^|/)\.copier-answers\.ya?ml$"  # copier
    r"|(^|/)renovate\.json5?$"  # renovate-config
)
# Files Renovate itself keeps current in a project: the template update, the app's dependencies,
# its own config (whose presets project.json5 turns off).
RENOVATE_OWNS = {
    "ansible/pyproject.toml",
    "ansible-project/pyproject.toml",
    "deploy/pyproject.toml",
    ".copier-answers.yml",
    "python/pyproject.toml",
    "renovate.json5",
    "web/package.json",
}
# What a package manager installs, ignored at any depth (D220). Renovate's own default list has
# them, but a config's `ignorePaths` replaces that list.
DEPENDENCY_FOLDERS = ("bower_components", "node_modules", "vendor")


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_renovate_ignores_exactly_the_owned_files_it_could_update(project: Project) -> None:
    """#35: ignorePaths lists every owned file a Renovate manager reads (it changes only through
    the copier PR), and nothing else but the dependency folders: not seeds, examples or the
    project's files, which Renovate keeps current. Each owned file's entry is precise: a
    character-class first letter is never a substring."""
    patterns = rendered_patterns(
        "_skip_if_exists", project.package, ansible_project=project.ansible_project
    )
    seeded = pathspec.GitIgnoreSpec.from_lines(patterns)
    example = (
        f"python/src/{project.package}/modules/hello/",
        "python/tests/modules/hello/",
        "web/src/modules/hello/",
    )
    pinned = {rel for rel, _, _ in pinned_lines(project.path, files(project.path))}
    owned = [
        path
        for path in files(project.path)
        if not seeded.match_file(path) and not path.startswith(example)
    ]
    want = sorted(
        path
        for path in owned
        if path not in RENOVATE_OWNS and (RENOVATE_FILES.search(path) or path in pinned)
    )
    folders = {f"**/{folder}/**" for folder in DEPENDENCY_FOLDERS}
    entries = ignore_paths(project.path)
    assert folders <= set(entries)
    globs = [entry for entry in entries if entry not in folders]
    precise = re.compile(r"\[(.)\](.+)")
    have = [f"{m[1]}{m[2]}" for g in globs if (m := precise.fullmatch(g))]
    assert len(have) == len(globs), f"not precise (first letter in a class): {globs}"
    assert sorted(have) == want


def ignore_paths(out: Path) -> list[str]:
    config = load(out / "renovate.json5")
    assert isinstance(config, dict)
    entries = config["ignorePaths"]
    assert isinstance(entries, list)
    return [str(entry) for entry in entries]


def renovate_ignores(path: str, entries: list[str]) -> bool:
    """Renovate's rule: an entry ignores a path that contains it, or that it matches as a glob."""
    return any(
        entry in path
        or re.match(glob.translate(entry, recursive=True, include_hidden=True, seps="/"), path)
        for entry in entries
    )


@pytest.mark.parametrize(
    "stacks", [[], *([name] for name in layers())], ids=lambda stacks: "".join(stacks) or "none"
)
def test_renovate_ignores_dependency_folders_and_no_file_of_the_projects(
    tmp_path: Path, stacks: list[str]
) -> None:
    """D220: files committed under a dependency folder are ignored at any depth, with no stack and
    with each; the project's own are not, those under `tests` and `examples` included."""
    entries = ignore_paths(render(tmp_path / "demo-proj", stacks=stacks))
    installed = [
        f"{parent}{folder}/{file}"
        for folder in DEPENDENCY_FOLDERS
        for parent in ("", "services/", "services/api/.cache/")
        for file in ("Dockerfile", "some-package/package.json")
    ]
    assert [path for path in installed if not renovate_ignores(path, entries)] == []
    own = [
        f"{parent}{file}"
        for parent in ("", "services/api/", "tests/", "services/api/tests/e2e/", "examples/app/")
        for file in ("Dockerfile", "package.json")
    ]
    own += [f"{near}/Dockerfile" for near in ("vendors", "my-vendor", "node_modules_cache")]
    assert [path for path in own if renovate_ignores(path, entries)] == []


def pinned_lines(root: Path, paths: list[str]) -> list[tuple[str, int, str]]:
    found = []
    for rel in paths:
        path = root / rel
        # Lock files and Renovate's own config only name pins; docs only describe them.
        if (
            not path.is_file()
            or path.suffix in {".lock", ".md"}
            or path.name.endswith("-lock.json")
        ):
            continue
        if path.name == "renovate.json5":
            continue
        lines = path.read_text(errors="replace").splitlines()
        for number, line in enumerate(lines):
            if "@sha256:" in line or re.search(r"@[0-9a-f]{40}\b", line) or "# renovate:" in line:
                following = lines[number + 1] if number + 1 < len(lines) else ""
                found.append((rel, number + 1, line + "\n" + following))
    return found


# config-renovate's manager for a pin in a Python file (its default.json5): the marker, then a line
# whose first string literal is the version, or an image with its tag and digest.
PYTHON_PIN = re.compile(
    r"# renovate: datasource=(?P<datasource>\S+) depName=(?P<depName>\S+)\s*\n"
    r"[^\n]*?[\"'](?:[^\"'\s:@]+:)?(?P<currentValue>[^\"'\s@]+)"
    r"(?:@(?P<currentDigest>sha256:[a-f0-9]{64}))?[\"']"
)


def manager(rel: str, lines: str) -> str | None:
    """Which Renovate manager keeps this pin current, or None."""
    line, following = lines.split("\n", 1)
    name = Path(rel).name
    docker, renovate = name.startswith("Dockerfile"), "# renovate:" in line
    managers = {
        "dockerfile": docker and "@sha256:" in line and line.startswith("FROM "),
        "github-actions": "workflows" in rel and re.search(r"uses: \S+@[0-9a-f]{40}", line),
        "pep621 (a git dependency, locked in uv.lock)": name.startswith("pyproject.toml")
        and re.search(r"@ git\+https://\S+@[0-9a-f]{40}", line),
        "config-renovate ARG manager": docker
        and renovate
        and re.match(r"ARG \w+_VERSION=", following),
        "config-renovate Python manager": name.endswith(".py") and PYTHON_PIN.search(lines),
        "config-renovate git-tags digest": docker
        and renovate
        and "datasource=git-tags" in line
        and re.match(r"ARG \w+_REF=[0-9a-f]{40}$", following),
        "docker-compose (renovate.json5)": name.startswith("services.yaml")
        and re.match(r"\s*image: \S+@sha256:[0-9a-f]{64}$", line),
        "copier constant of ansible-devkit (renovate.json5), through a template update": name
        == "runner-guards.yml"
        and f"/devkit-core@{questions()['ansible_devkit_sha']['default']}" in line
        and "#subdirectory=ansible-tools #" in line,
        "copier constant (renovate.json5)": renovate
        and "default:" in line
        and re.match(r"copier(\.[\w-]+)?\.ya?ml$", name),
    }
    return next((found for found, matches in managers.items() if matches), None)


def test_every_pin_has_a_renovate_manager(tmp_path: Path) -> None:
    """Every digest, SHA or `# renovate:` pin in this repo and in an all-on render has a manager."""
    tracked = [
        p
        for p in git(TEMPLATE, "ls-files").split("\n")
        if p and not p.startswith(("docs/design/", "tests/"))  # tests only describe pins
    ]
    out = render(
        tmp_path / "demo-proj",
        interfaces=["rest", "mcp", "cli"],
        has_docs=True,
        stacks=list(layers()),
    )
    pins = [*pinned_lines(TEMPLATE, tracked), *pinned_lines(out, files(out))]
    assert pins
    unmanaged = [f"{rel}:{number}" for rel, number, lines in pins if manager(rel, lines) is None]
    assert not unmanaged, f"pins no Renovate manager updates: {unmanaged}"
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    patterns = config["github-actions"]["managerFilePatterns"]
    workflow = "template/.github/workflows/{% if x %}docs.yml{% endif %}.jinja"
    assert any(re.search(p.strip("/"), workflow) for p in patterns)
    managed = {p for m in config["customManagers"] for p in m["managerFilePatterns"]}
    compose = config["docker-compose"]["managerFilePatterns"]
    assert any(re.search(p.strip("/"), "template/db/services.yaml") for p in compose)
    for path in ("template/python/copier.python.yml", "template/copier.core.yml"):
        assert any(re.search(p.strip("/"), path) for p in managed), path
    # The preset owns the Dockerfile git-tags extractor. Never send the same pin twice.
    assert "github>code-is-magic/config-renovate:default.json5" in config["extends"]
    for path in (".devcontainer/Dockerfile", "template/.devcontainer/Dockerfile"):
        assert not any(re.search(p.strip("/"), path) for p in managed), path
        assert any(
            rel == path and manager(rel, lines) == "config-renovate git-tags digest"
            for rel, _, lines in pins
        ), path


def test_renovate_moves_the_devcontainer_cli_pin_here_and_never_in_a_project(
    tmp_path: Path,
) -> None:
    """https://github.com/Richard-Lynch/template-core/issues/553: the preset this repo extends reads
    the pin in both copies of dev.py. A generated project ignores its copy, which is the template's,
    so no project is offered the update; its own files in `tools/` are still read."""
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    assert "github>code-is-magic/config-renovate:default.json5" in config["extends"]
    for path in ("tools/dev.py", "template/tools/dev.py"):
        assert not renovate_ignores(path, config.get("ignorePaths", []))
        text = (TEMPLATE / path).read_text()
        (used,) = re.findall(r'^DEVCONTAINER_CLI_VERSION = "(.+)"$', text, re.MULTILINE)
        (pin,) = PYTHON_PIN.finditer(text)
        assert pin.groupdict() == {
            "datasource": "npm",
            "depName": "@devcontainers/cli",
            "currentValue": used,
            "currentDigest": None,
        }, path
    entries = ignore_paths(render(tmp_path / "demo-proj", stacks=[]))
    assert renovate_ignores("tools/dev.py", entries)
    own = ("tools/mine.py", "tools/dev.py.d/mine.py", "services/tools/dev.py")
    assert [path for path in own if renovate_ignores(path, entries)] == []


def test_own_tool_pins_skip_the_cooldown() -> None:
    """AC8: a devkit-core release reaches template-core at once. Its git-tags pin names the git URL
    as packageName; config-renovate's own-tools rule (config-renovate#14) matches that URL and lifts
    the 7-day minimumReleaseAge, so template-core extends the preset and keeps no copy of it."""
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    assert "github>code-is-magic/config-renovate:default.json5" in config["extends"]
    annotation = re.compile(r"# renovate: datasource=git-tags depName=\S+ packageName=(\S+)")
    found = annotation.search((TEMPLATE / "template/.devcontainer/Dockerfile").read_text())
    assert found is not None
    assert found.group(1) == "https://github.com/code-is-magic/devkit-core"
    assert not [rule for rule in config["packageRules"] if rule.get("groupName") == "own tools"], (
        "the own-tools rule lives in config-renovate's preset, not here"
    )


def test_dev_py_checks_the_devkit_pin_renovate_moves_and_the_image_installs() -> None:
    """The release tag and commit tools/dev.py proves are the pair Renovate bumps together, and the
    image installs that commit from the repo dev.py asked, so no build runs an unproven one.

    https://github.com/Richard-Lynch/template-core/issues/203
    """
    spec = importlib.util.spec_from_file_location("dev", TEMPLATE / "template" / "tools" / "dev.py")
    assert spec is not None
    assert spec.loader is not None
    dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev)
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    assert "github>code-is-magic/config-renovate:default.json5" in config["extends"]
    # The shared preset's Dockerfile manager (config-renovate#6), like PYTHON_PIN above.
    renovate = re.compile(
        r"# renovate: datasource=(?P<datasource>git-tags) depName=(?P<depName>\S+)"
        r"(?: packageName=(?P<packageName>\S+))? version=(?P<currentValue>\S+)\s+"
        r"ARG [^\s=]+_REF=(?P<currentDigest>[0-9a-f]{40})(?:\s|$)"
    )
    for path in (".devcontainer/Dockerfile", "template/.devcontainer/Dockerfile"):
        text = (TEMPLATE / path).read_text()
        (moved,) = renovate.finditer(text)
        assert moved["depName"] == "code-is-magic/devkit-core"
        assert moved["packageName"] == dev.DEVKIT_CORE
        (proven,) = dev.DEVKIT_PIN.findall(text)
        assert proven == (moved["currentValue"], moved["currentDigest"])
        assert proven == (
            questions()["ansible_devkit_ref"]["default"],
            questions()["ansible_devkit_sha"]["default"],
        )
        source = f'"git+{dev.DEVKIT_CORE}@${{DEVKIT_CORE_REF}}#subdirectory=python"'
        instructions = [line for line in text.splitlines() if not line.startswith("#")]
        assert [line for line in instructions if "/devkit-core" in line] == [
            f"RUN uv tool install {source} \\"
        ]
    for path in ("compose.yaml", "template/compose.yaml.jinja"):  # a build arg would replace it
        assert "DEVKIT_CORE_REF" not in (TEMPLATE / path).read_text()


def test_the_devcontainer_lock_has_a_renovate_manager() -> None:
    """The committed feature lock (D83) is matched whole: Renovate rewrites version, digest and
    integrity together, and with nothing new its rewrite is the file's own text."""
    config = load(TEMPLATE / "renovate.json5")
    assert isinstance(config, dict)
    lock_manager = next(m for m in config["customManagers"] if "lock" in m["description"])
    pattern = re.compile(lock_manager["matchStrings"][0].replace("(?<", "(?P<"))
    locks = (
        ".devcontainer/devcontainer-lock.json",
        "template/.devcontainer/devcontainer-lock.json",
    )
    for rel in locks:
        assert any(re.search(p.strip("/"), rel) for p in lock_manager["managerFilePatterns"]), rel
        text = (TEMPLATE / rel).read_text()
        found = list(pattern.finditer(text))
        assert len(found) == len(json.loads(text)["features"]), rel
        for match in found:
            pin = match.groupdict()
            rewrite = (
                lock_manager["autoReplaceStringTemplate"]
                .replace("{{{newValue}}}", pin["currentValue"])
                .replace("{{{depName}}}", pin["depName"])
                .replace("{{{newDigest}}}", pin["currentDigest"])
            )
            assert rewrite == match.group(0), rel


def starts_on_push_to_main(on: object, files: list[str]) -> bool:
    """PyYAML's reading of whether a workflow surely starts for a push of ``files`` to main."""
    if isinstance(on, str | list):
        return "push" in ([on] if isinstance(on, str) else on)
    if not isinstance(on, dict) or "push" not in on:
        return False
    push = on["push"] or {}
    # Rendered path filters are names and `<directory>/**`, which fnmatch reads as GitHub does.
    # dev.py's own glob is tested in test_tools.
    assert "paths-ignore" not in push, "a path filter: compare it with GitHub's glob"
    if "paths" in push:
        assert all(re.fullmatch(r"[\w./-]+(/\*\*)?", path) for path in push["paths"])
        if not any(fnmatch.fnmatchcase(file, path) for file in files for path in push["paths"]):
            return False
    if "branches" in push:  # in order: the last pattern that matches main decides
        verdicts = [
            not b.startswith("!")
            for b in push["branches"]
            if fnmatch.fnmatchcase("main", b.removeprefix("!"))
        ]
        return bool(verdicts) and verdicts[-1]
    if "branches-ignore" in push:
        return not any(fnmatch.fnmatchcase("main", b) for b in push["branches-ignore"])
    return not {"tags", "tags-ignore"} & set(push)


@pytest.mark.parametrize("project", ALL, indirect=True)
def test_bootstrap_waits_for_every_workflow_a_push_starts(project: Project) -> None:
    """dev.py's stdlib reading of the workflows names exactly those a push to main runs.

    https://github.com/Richard-Lynch/template-core/issues/222
    """
    spec = importlib.util.spec_from_file_location("rendered_dev", project.path / "tools" / "dev.py")
    assert spec is not None
    assert spec.loader is not None
    dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev)
    files = [
        str(p.relative_to(project.path))
        for p in project.path.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(project.path).parts
    ]
    want = Counter[str]()
    for path in (project.path / ".github" / "workflows").glob("*.y*ml"):
        workflow = yaml.safe_load(path.read_text())
        on = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` as true
        if starts_on_push_to_main(on, files):
            want[workflow.get("name", f".github/workflows/{path.name}")] += 1
    assert dev.push_workflows(files) == want
    assert "core" in want


def test_every_engine_hides_the_statements_values() -> None:
    """SQLAlchemy's errors quote a statement's values unless its engine is told not to."""
    call = re.compile(r"\bcreate_(?:async_)?engine\((?:[^()]|\([^()]*\))*\)")
    sources = [p for p in (TEMPLATE / "template").rglob("*") if p.is_file()]
    calls = [
        (path.relative_to(TEMPLATE).as_posix(), found)
        for path in sources
        if path.suffix in {".py", ".jinja", ".tmpl"}
        for found in call.findall(path.read_text())
    ]
    assert calls, "the template makes no engine: has the call changed?"
    assert [c for c in calls if "hide_parameters=True" not in c[1]] == []
