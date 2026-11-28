# Repo Template & Config Sync

Nov 28, 2026 · @Richard Lynch

## At a glance

Every shared file, workflow, policy and helper module has exactly one source repo. Nothing is copied by hand: Renovate turns each new template tag or package release into a PR in every project repo, and CI decides whether it merges.

<img src="images/media/image1.png" style="width:6in;height:3.375in" alt="config sync architecture · 4 sources, 1 bot, every repo" />

config sync architecture · 4 sources, 1 bot, every repo

The template repo (highlighted) is the hub. The CI workflows are called live by tag rather than copied, and the policy and the shared package arrive as ordinary dependency bumps.

## Why config drifts, and the rules that stop it

Config drifts because copying is a one-time act and nobody owns the copy. Repo 1 gets a Ruff rule, repo 2 never hears about it, and six months later every repo has a slightly different .gitignore, CI file and cooldown. The fix is structural, not discipline.

| ID  | Principle                             | What it means in practice                                                                                                            |
|-----|---------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| P1  | One owner per file                    | Every shared file has exactly one source repo. A project repo never hand-edits a template-owned file; it changes the template        |
| P2  | One variable per value                | A value used in several places (cooldown days, Python version) is one copier answer rendered into every file that needs it           |
| P3  | Changes arrive as PRs                 | Nobody runs "sync" from memory. A new template tag or package release becomes a Renovate PR in every repo                            |
| P4  | CI is the gate                        | The PR merges only if just check passes, so a template change that breaks a repo is caught there, not in production                  |
| P5  | Reference, don't copy, where possible | CI logic is *called* (reusable workflows by tag); policy is *extended* (Renovate preset). Only what can't be referenced is templated |
| P6  | Drift is detected                     | A scheduled job flags any repo that's behind the template or has local edits to owned files                                          |
| P7  | Local differences are declared        | Per-repo variation lives in copier answers (app vs library, package name), never in ad-hoc edits                                     |

## Copier explained, with real output

Copier generates a project from a template **and can update it later**. That second part is what separates it from cookiecutter. The template is a git repo of Jinja files plus a copier.yml of questions, and each generated project records its answers and template version in .copier-answers.yml. Everything below was run with copier 9.19.1 against a demo template.

### 1. The template

\# copier.yml (template repo root)  
\_min_copier_version: "9.4"  
\_subdirectory: template \# template files live in template/, metadata stays out  
project_name:  
type: str  
help: Project name (kebab-case)  
validator: "{% if not (project_name \| regex_search('^\[a-z\]\[a-z0-9-\]+\$')) %}lowercase kebab-case only{% endif %}"  
package_name:  
type: str  
default: "{{ project_name \| replace('-', '\_') }}"  
kind:  
type: str  
choices: \[app, library\]  
default: app  
python_version:  
type: str  
default: "3.14"  
cooldown_days:  
type: int  
default: 7

\# template/pyproject.toml.jinja  
\[project\]  
name = "{{ project_name }}"  
{% if kind == 'app' -%}  
requires-python = "=={{ python_version }}.\*"  
{%- else -%}  
requires-python = "\>=3.13"  
{%- endif %}  
  
\[tool.uv\]  
exclude-newer = "{{ cooldown_days }} days"

The template's git tags (v1.0.0, v1.1.0) are its versions.

### 2. Generate a project

\$ copier copy gh:\<you\>/template-python-app trades-api  
create renovate.json5  
create pyproject.toml  
create .copier-answers.yml

\# trades-api/.copier-answers.yml (written by copier: never edit by hand)  
\_commit: v1.0.0  
\_src_path: gh:\<you\>/template-python-app  
cooldown_days: 7  
kind: app  
package_name: trades_api  
project_name: trades-api  
python_version: '3.14'

### 3. Update after the template changes (your local edits survive)

In the demo, the project added its own dependencies, and the template then released v1.1.0 adding strict Ruff + Pyrefly sections.

\$ copier check-update  
New template version available.  
Current version is 1.0.0, latest version is 1.1.0.  
\$ copier update --defaults  
Updating to template version 1.1.0

-\_commit: v1.0.0  
+\_commit: v1.1.0  
\[tool.ruff\]  
line-length = 100  
+  
+\[tool.ruff.lint\]  
+select = \["ALL"\]  
+ignore = \["COM812", "ISC001", "D1"\]  
+  
+\[tool.pyrefly\]  
+project-includes = \["src", "tests"\]

The project's own dependencies = \["httpx2\>=2.16", "pydantic\>=2.14"\] line was untouched. Copier regenerates a fresh project from the current template version, diffs it against your project to capture your local changes, applies the new template version, then re-applies that diff.

### 4. When both sides changed the same line

The project set line-length = 120 locally; template v1.2.0 changed it to 110:

\[tool.ruff\]  
\<\<\<\<\<\<\< before updating  
line-length = 120  
=======  
line-length = 110  
\>\>\>\>\>\>\> after updating

The default conflict mode updates the file with conflict markers, like git merge; --conflict rej writes a separate .rej file per conflict instead. Either way, the Renovate PR shows the conflict and CI fails on the markers (prek's check-merge-conflict), so nothing merges by accident.

### 5. Change one answer, everywhere it's used

\$ copier update --defaults --data cooldown_days=10  
Keeping template version 1.1.0

-cooldown_days: 7  
+cooldown_days: 10  
-exclude-newer = "7 days" \# pyproject.toml  
+exclude-newer = "10 days"  
- minimumReleaseAge: "7 days", \# renovate.json5  
+ minimumReleaseAge: "10 days",

One answer re-renders both the uv cooldown and the Renovate cooldown, so they can't disagree.

### Commands you'll actually use

| ID  | Command                                           | Use                                                                                                                                    |
|-----|---------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| C1  | uvx copier copy gh:\<you\>/template-python-app myproj | New repo                                                                                                                               |
| C2  | copier update --defaults                          | Pull the latest template tag, keep answers (what Renovate runs)                                                                        |
| C3  | copier update --defaults --data key=value         | Change one answer                                                                                                                      |
| C4  | copier update --vcs-ref=:current:                 | Re-answer questions without changing template version                                                                                  |
| C5  | copier check-update --quiet                       | Exit code 2 when behind: the drift check                                                                                               |
| C6  | copier recopy                                     | Escape hatch for a broken update. Applies the template as if new, keeps answers, overwrites local changes (recover them with git diff) |

### copier.yml features worth knowing

- **when:** skips a question conditionally, e.g. ask for pypi_name only when: "{{ kind == 'library' }}".

- **\_skip_if_exists** creates files once and never overwrites them on update (e.g. README.md, src/ starter code). If they're deleted, they're recreated.

- **\_tasks** are commands run after copying or updating (e.g. uv lock, prek install).

- **\_migrations** run only during updates, gated by version. Use them for breaking template changes ("v2.0.0: delete old .flake8").

- **\_exclude** lists paths never copied.

- **\_message_after_copy** prints next steps for the person who just generated the repo.

- **Trust:** Jinja extensions, migrations and tasks can run arbitrary code, so they're off by default; pass --trust for your own template. Renovate's copier manager also needs it for such templates.

## Alternatives compared

Copier wins because it is the only mainstream option that combines all three: templating with per-repo answers, updates that keep local edits, and a Renovate integration that automates the rollout.

| ID  | Tool                    | Model                                                                                                | Updates existing repos?                 | Keeps local edits?                                   | Automation                             | Fit for you                                                                                                                    |
|-----|-------------------------|------------------------------------------------------------------------------------------------------|-----------------------------------------|------------------------------------------------------|----------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| A1  | **copier**              | Jinja template + questions + answers file                                                            | Yes, copier update                      | Yes: replays your diff; conflicts as markers         | Renovate copier manager                | **Chosen**                                                                                                                     |
| A2  | cookiecutter            | Jinja template + questions                                                                           | No: generate once                       | n/a                                                  | None                                   | Only for throwaway scaffolds                                                                                                   |
| A3  | cruft                   | Adds update/check on top of cookiecutter templates                                                   | Yes, cruft update                       | Yes (patch-based)                                    | cruft check in CI; no Renovate manager | Only if you already have cookiecutter templates                                                                                |
| A4  | Projen                  | Project config is code (TypeScript-first); files are *synthesised* and marked read-only on every run | Yes, regenerated each run               | No: generated files are not edited by hand by design | Run projen in CI                       | Philosophically closest to "derived artifacts from declarative config", but Node-based and opinionated about the whole project |
| A5  | repo-file-sync-action   | A central repo pushes listed files to N repos as PRs                                                 | Yes                                     | No: overwrites                                       | GitHub Action                          | Fine for byte-identical files (LICENSE, CODEOWNERS); can't template                                                            |
| A6  | PyScaffold              | Python project generator with extensions                                                             | Partial (putup --update)                | Partial                                              | None                                   | Older, setuptools-centric                                                                                                      |
| A7  | git subtree / submodule | Vendored config repo                                                                                 | Manual pull                             | Merge-based                                          | None                                   | Tools expect config at repo root; awkward                                                                                      |
| A8  | Org .github repo        | GitHub-native defaults for community files (issue templates, CONTRIBUTING, SECURITY)                 | Live: applies when a repo lacks its own | n/a                                                  | Native                                 | **Use alongside** copier for community files                                                                                   |

Copier also works well with the other two "reference" mechanisms (reusable workflows, Renovate presets), so the template stays small.

## The template repo

One repo, template-python-app, owns every file that should look the same everywhere. Project-specific content (source code, README prose, dependencies) is created once and then left alone.

template-python-app/  
├── copier.yml \# questions + \_tasks/\_migrations  
├── README.md \# how to use the template (not copied)  
├── tests/ \# renders sample projects and runs \`just check\` on them  
├── .github/workflows/test.yml \# CI for the template itself  
└── template/  
├── pyproject.toml.jinja \# \[tool.\*\] sections owned; \[project\] seeded once  
├── .python-version.jinja  
├── .gitignore  
├── .gitattributes  
├── .editorconfig  
├── .pre-commit-config.yaml.jinja \# prek hooks (incl. suppression-reason, typos, ast-grep)  
├── \_typos.toml  
├── sgconfig.yml  
├── astgrep/rules/… + rule-tests/…  
├── justfile.jinja \# 3 lines: \`import "just/shared.just"\` + local recipes  
├── just/shared.just \# owned: setup, fix, check, test, audit, docs  
├── Makefile \# 2-line shim forwarding to just  
├── renovate.json5.jinja \# extends the shared preset + cooldown answer  
├── zensical.toml.jinja  
├── docs/index.md.jinja \# seeded once (\_skip_if_exists)  
├── .github/workflows/  
│ ├── ci.yml \# 10-line caller of the reusable workflow  
│ ├── docs.yml  
│ └── {% if kind == 'library' %}release.yml{% endif %}.jinja \# libraries only  
├── src/{{ package_name }}/\_\_init\_\_.py.jinja \# seeded once  
├── src/{{ package_name }}/observability.py.jinja \# owned (until the shared package exists)  
├── tests/conftest.py.jinja \# hypothesis profiles; seeded once  
└── {{\_copier_conf.answers_file}}.jinja

### Owned vs seeded

| ID  | Kind                          | Examples                                                                                                                                                                             | On copier update                                            | Rule                                                                    |
|-----|-------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------|-------------------------------------------------------------------------|
| F1  | **Owned**                     | .gitignore, just/shared.just, prek config, \[tool.ruff\], workflow callers, \_typos.toml, ast-grep rules                                                                             | Updated from the template; local edits merged or conflicted | Never edit in the project. Header comment \# managed by template-python-app |
| F2  | **Seeded** (\_skip_if_exists) | README.md, src/\<pkg\>/\_\_init\_\_.py, docs/index.md, tests/conftest.py                                                                                                             | Created once, never overwritten                             | Fully project-owned after creation                                      |
| F3  | **Mixed**                     | pyproject.toml: \[project\] deps are the project's, \[tool.\*\] is the template's                                                                                                    | Merged; local dep edits survive (see the real demo above)   | Only touch \[project\]; tooling changes go to the template              |
| F4  | **Conditional**               | release.yml only when kind == 'library' (Jinja in the file name; an empty name means "don't create")                                                                                 | Appears/disappears if the answer changes                    | Variation comes from answers, never manual deletes                      |
| F5  | **Extension points**          | justfile (imports shared + adds local recipes), local lines appended under a \# --- project-specific --- marker in .gitignore (copier replays them on update), Ruff per-file-ignores | Local part untouched                                        | Give every owned file a sanctioned place for local additions            |

F5 is what makes "never edit owned files" livable. Every owned file needs a sanctioned way to add project-specific bits, or people will edit it anyway.

## Automation: nothing relies on memory

Four mechanisms cover every kind of shared thing. Once set up, the only manual act is reviewing and merging PRs.

| ID  | What changes                                                | Mechanism                                      | Arrives in each repo as                                                             |
|-----|-------------------------------------------------------------|------------------------------------------------|-------------------------------------------------------------------------------------|
| AU1 | Template files (configs, hooks, justfile, workflow callers) | Renovate copier manager watching template tags | PR "Update template-python-app to v1.5.0"                                               |
| AU2 | CI logic                                                    | Reusable workflows called by tag (@v1)         | Nothing: new runs use the new version immediately; a major bump (@v2) comes via AU1 |
| AU3 | Update policy (cooldown, schedule, grouping)                | Shared Renovate preset                         | Nothing: Renovate reads the preset live on its next run                             |
| AU4 | Shared runtime code                                         | myorg-common package release                   | Normal Renovate dependency PR                                                       |
| AU5 | Drift                                                       | Scheduled checks (below)                       | A failing check / issue                                                             |

### AU1 Renovate copier manager

Renovate finds every .copier-answers\*.yml, looks up the template's git tags (PEP 440 versioning), and when a newer tag exists opens a PR that runs copier update and commits the result. Private templates work: it converts SSH \_src_path URLs to HTTPS for lookups and uses your GitHub token.

**The one decision:** if a template needs unsafe features, Copier must run with --trust. Self-hosted Renovate must allow that via allowScripts, and the repo config must set ignoreScripts: false. Two ways to handle it:

1.  **Recommended:** keep the template free of \_tasks, \_migrations and Jinja extensions. Post-generation steps (uv lock, prek install) live in just setup instead. The Mend-hosted Renovate app then works with zero config.

2.  If you need migrations later: run Renovate self-hosted from a scheduled GitHub Action (renovatebot/github-action) with allowScripts: true, and set ignoreScripts: false in the preset.

### AU2 Reusable workflow

\# \<you\>/ci/.github/workflows/python.yml (the logic, once)  
name: python  
on:  
workflow_call:  
inputs:  
python-versions:  
type: string  
default: '\["3.14"\]'  
jobs:  
check:  
runs-on: ubuntu-latest  
permissions: { contents: read }  
steps:  
- uses: actions/checkout@v5  
with: { persist-credentials: false }  
- uses: astral-sh/setup-uv@v9  
with: { enable-cache: true }  
- uses: extractions/setup-just@v3  
- run: uv sync --locked  
- run: just check  
test:  
runs-on: ubuntu-latest  
strategy:  
matrix:  
python: \${{ fromJSON(inputs.python-versions) }}  
steps:  
- uses: actions/checkout@v5  
with: { persist-credentials: false }  
- uses: astral-sh/setup-uv@v9  
with: { enable-cache: true, python-version: "\${{ matrix.python }}" }  
- uses: extractions/setup-just@v3  
- run: uv sync --locked  
- run: just test

\# project/.github/workflows/ci.yml (template-owned caller, ~10 lines)  
name: ci  
on: \[pull_request, push\]  
permissions: { contents: read }  
jobs:  
python:  
uses: \<you\>/ci/.github/workflows/python.yml@v1  
with:  
python-versions: '\["3.13", "3.14", "3.15"\]' \# rendered from the kind answer

Version the CI repo like a library: move the v1 tag for compatible changes (all repos pick them up instantly), and cut v2 for breaking ones (rolled out via AU1).

### AU3 Shared Renovate preset

// \<you\>/renovate-config/default.json5  
{  
extends: \["config:recommended", ":semanticCommits", "helpers:pinGitHubActionDigests"\],  
// minimumReleaseAge is rendered per repo from the template constant (see next section)  
schedule: \["before 6am on monday"\],  
lockFileMaintenance: { enabled: true, schedule: \["before 6am on monday"\] },  
packageRules: \[  
{ matchManagers: \["copier"\], groupName: "template-python-app", schedule: \["at any time"\] },  
{ matchPackageNames: \["ruff", "pyrefly", "ty"\], groupName: "python tooling" },  
{ matchUpdateTypes: \["patch", "minor"\], matchDepTypes: \["dependency-groups"\], automerge: true },  
\],  
}

// project/renovate.json5 (template-owned)  
{ extends: \["github\>\<you\>/renovate-config"\] }

### AU5 Drift detection

Two checks, both in the template's scheduled workflow:

1.  **Behind the template?** uvx copier check-update --quiet exits 2 when a newer template version exists. Catches repos where the Renovate PR was closed or never opened.

2.  **Hand-edited an owned file?** In CI, run copier recopy --defaults --overwrite (re-applies the template ignoring local edits) and then git diff --exit-code on the **fully owned** files only. Tested in the demo: a hand-edit to renovate.json5 shows up as exactly that one line in the diff. Restrict the check to F1 files, because mixed files like pyproject.toml legitimately differ.

The Renovate Dependency Dashboard issue in each repo is the human-facing list of anything pending.

## Keeping shared values consistent

Every value that appears in more than one file is defined once in copier.yml and rendered everywhere it's used. **Fleet-wide policy values must be template constants (when: false), not questions**, because copier remembers answers.

### The trap (found while testing)

Copier stores each answer in .copier-answers.yml and reuses it on every update. So if cooldown_days is a normal question and you later change its default from 7 to 10 in the template, **existing repos keep 7 forever**; only new repos get 10. That's silent drift, exactly what the template is meant to prevent.

### The fix: constants vs questions

\# copier.yml  
\# --- fleet-wide constants: not asked, not stored, change with the template ---  
cooldown_days:  
type: int  
default: 10  
when: false  
ruff_version_floor:  
type: str  
default: "0.16"  
when: false  
  
\# --- per-repo choices: asked once, remembered ---  
kind:  
type: str  
choices: \[app, library\]  
python_version: \# apps only; libraries get the SPEC 0 window  
type: str  
default: "3.14"  
when: "{{ kind == 'app' }}"

Tested: with when: false, the value disappears from .copier-answers.yml. Bumping it from 7 to 10 in template v1.3.0 produced this in the project on copier update, with no human input:

-\_commit: v1.2.0  
+\_commit: v1.3.0  
-exclude-newer = "7 days" \# pyproject.toml  
+exclude-newer = "10 days"  
- minimumReleaseAge: "7 days", \# renovate.json5  
+ minimumReleaseAge: "10 days",

Renovate's copier manager turns that into a PR in every repo automatically.

### Which values go where

| ID  | Value                                            | Type                                                  | Rendered into                                               |
|-----|--------------------------------------------------|-------------------------------------------------------|-------------------------------------------------------------|
| V1  | Cooldown days                                    | Constant                                              | \[tool.uv\] exclude-newer, renovate.json5 minimumReleaseAge |
| V2  | Supported Python window (libraries)              | Constant (bumped each October per the version policy) | requires-python, CI matrix input, classifiers               |
| V3  | App Python version                               | Question (per app)                                    | .python-version, requires-python, Dockerfile base image     |
| V4  | Ruff rule set + ignores                          | Constant (lives in the template file itself)          | \[tool.ruff.lint\]                                          |
| V5  | Tool versions (uv required-version, Ruff floor)  | Constant                                              | \[tool.uv\], dev group floors                               |
| V6  | CI workflow major (@v1)                          | Constant                                              | Every workflow caller                                       |
| V7  | Package name, project kind, has-docs, has-docker | Question                                              | File names, conditional files                               |
| V8  | Line length, docstring convention                | Constant                                              | Ruff, formatter, mkdocstrings options                       |

**Rule of thumb:** if you'd ever want to change it for all repos at once, it's a constant. If it legitimately differs per repo, it's a question.

## Shared runtime code: template file or internal package

Start with observability.py (structlog + Logfire setup) as a **template-owned file**, because copier already keeps it in sync. Move it into an internal package (myorg-common) once it grows logic worth testing and versioning on its own.

| ID  |                               | Template-owned file                            | Internal package                                                                 |
|-----|-------------------------------|------------------------------------------------|----------------------------------------------------------------------------------|
| R1  | How updates arrive            | Template tag, via the copier PR                | Version bump, via a normal Renovate dependency PR                                |
| R2  | Tests                         | Tested by rendering the template (indirect)    | Own test suite, own CI                                                           |
| R3  | Local tweaks                  | Possible (merged on update), but they're drift | Impossible: config via parameters only                                           |
| R4  | Use outside template projects | No                                             | Yes: any repo, notebooks, scripts (PEP 723 \# dependencies = \["myorg-common"\]) |
| R5  | Cost                          | Zero infra                                     | A repo + somewhere to install it from                                            |
| R6  | Best for                      | \< ~100 lines, pure configuration              | Shared settings base classes, logging, HTTP client factory, DuckDB helpers       |

### Switch to a package when any of these is true

- [ ] It has logic you'd want unit-tested in isolation (not just config calls).

- [ ] Two repos have tweaked their copy (that's drift the template can't prevent).

- [ ] You want it in scripts, notebooks or repos not built from the template.

- [ ] It grows past roughly 100 lines or needs its own dependencies.

### What goes in myorg-common

| ID  | Module        | Contents                                                                                                  |
|-----|---------------|-----------------------------------------------------------------------------------------------------------|
| MC1 | observability | configure(service=...): structlog chain + Logfire, conventions baked in                                   |
| MC2 | settings      | BaseAppSettings(BaseSettings) with env_prefix, .env loading, SecretStr defaults                           |
| MC3 | http          | make_client(base_url, \*, timeout): httpx2 client with required timeout, retries, Logfire instrumentation |
| MC4 | cli           | Typer app factory with the settings callback and logging init                                             |
| MC5 | testing       | Shared pytest fixtures, hypothesis profiles, CliRunner helpers                                            |

### Where to install it from

1.  **Git tag (simplest, no infra):** uv add "myorg-common @ git+https://github.com/\<you\>/myorg-common@v1.2.0". uv locks the exact commit; Renovate can track the tag.

2.  **uv workspace** if the consumers live in one monorepo: \[tool.uv.workspace\] members = \["packages/\*"\], no publishing at all.

3.  **Private index** once several people consume it: whatever artifact store you already run (internally at work, Artifactory or similar). uv supports it via \[\[tool.uv.index\]\] plus credentials in env vars.

The package is versioned with SemVer and follows the API deprecation procedure from the stack doc (@warnings.deprecated, two minors, griffe check in its CI).

## Testing the template before tagging

A template change reaches every repo, so the template gets its own CI. It renders sample projects for each answer combination, checks they're valid, and proves that updating from the previous tag merges cleanly. These five tests run in 2 seconds and are the template's just test.

\# template-python-app/tests/test_template.py  
import subprocess  
import tomllib  
from pathlib import Path  
  
import pytest  
from copier import run_copy, run_update  
  
TEMPLATE = str(Path(\_\_file\_\_).parents\[1\])  
  
  
def render(dst: Path, ref: str = "HEAD", \*\*answers: str) -\> Path:  
run_copy(TEMPLATE, dst, data={"project_name": "demo-proj", \*\*answers},  
vcs_ref=ref, defaults=True, unsafe=True, quiet=True)  
return dst  
  
  
@pytest.mark.parametrize("kind", \["app", "library"\])  
def test_renders_valid_pyproject(tmp_path: Path, kind: str) -\> None:  
out = render(tmp_path / kind, kind=kind)  
cfg = tomllib.loads((out / "pyproject.toml").read_text())  
assert cfg\["project"\]\["name"\] == "demo-proj"  
rp = cfg\["project"\]\["requires-python"\]  
assert rp.startswith("==3.") if kind == "app" else rp.startswith("\>=")  
  
  
def test_cooldown_values_agree(tmp_path: Path) -\> None:  
out = render(tmp_path / "p")  
uv_days = tomllib.loads((out / "pyproject.toml").read_text())\["tool"\]\["uv"\]\["exclude-newer"\]  
assert uv_days in (out / "renovate.json5").read_text()  
  
  
def test_update_from_previous_tag_is_clean(tmp_path: Path) -\> None:  
dst = render(tmp_path / "p", ref="v1.0.0")  
for cmd in (\["git", "init", "-q"\], \["git", "add", "-A"\], \["git", "commit", "-qm", "init"\]):  
subprocess.run(cmd, cwd=dst, check=True)  
run_update(dst, defaults=True, overwrite=True, unsafe=True, quiet=True)  
text = (dst / "pyproject.toml").read_text()  
assert "\<\<\<\<\<\<\<" not in text  
assert "\[tool.pyrefly\]" in text  
  
  
def test_rendered_project_passes_ruff(tmp_path: Path) -\> None:  
out = render(tmp_path / "p")  
(out / "src").mkdir()  
(out / "src" / "ok.py").write_text('"""Module."""\n')  
subprocess.run(\["ruff", "check", str(out)\], check=True)

**It earned its keep on the first run.** test_rendered_project_passes_ruff failed with CPY001 Missing copyright notice at top of file: the demo template's select = \["ALL"\] had forgotten to ignore CPY. Every generated repo would have failed lint on day one. Fixed in the template, then 5 passed in 1.91s.

### What the template's CI runs before any tag

1.  The tests above, across kind x (has_docs, has_docker) combinations.

2.  A full smoke test on one rendered app: uv sync && just check && just docs-build. This proves the generated repo works end to end, not just that it renders.

3.  An update test from **every** tag still in use (from copier check-update reports), not just the previous one.

4.  Lint of the template's own Jinja: uv run ruff check on the rendered output and check-jsonschema on rendered renovate.json5 and workflows.

5.  Release: tag vX.Y.Z only from green main; Renovate fans it out.

## Rollout: from today's repos to the template

Build the template from your best existing repo, pilot it on two repos, then adopt the rest one PR at a time. Adoption is just copier copy into an existing repo plus a careful diff review. After that, every future change is automatic.

### Phase 1: build the sources (one-off)

- [ ] Create template-python-app from your most up-to-date repo's config, following this doc's file list (owned vs seeded).

- [ ] Create \<you\>/ci with the reusable python.yml, and tag v1.

- [ ] Create \<you\>/renovate-config with default.json5.

- [ ] Add the template tests + CI; tag v1.0.0.

- [ ] Install the Renovate GitHub App on all repos.

- [ ] Machine setup: uv tool install copier prek rust-just and the prek init.templateDir.

### Phase 2: pilot (two repos: one app, one library)

1.  git switch -c adopt-template

2.  uvx copier copy --vcs-ref v1.0.0 gh:\<you\>/template-python-app . Copier asks before overwriting each existing file; answer yes to template-owned files.

3.  git diff: put back what is genuinely project-specific (dependencies in \[project\], README content, extra recipes into the local justfile section). Anything else that differs is drift you're deleting, which is the point.

4.  uv lock && just setup && just check and fix what the stricter standard finds. Commit the fixes in separate commits from the template adoption.

5.  Open the PR. The new .copier-answers.yml is what enrols the repo in automatic updates.

6.  Prove the loop: make a trivial template change, tag v1.0.1, and confirm Renovate opens the update PR in both pilots.

### Phase 3: the rest

- [ ] One repo per PR, same steps; most of the effort is fixing what strict Ruff and Pyrefly find, not the template itself.

- [ ] For large legacy repos, adopt the template first and baseline the new lint findings (ruff check --add-ignore, Pyrefly suppressions with reasons), then burn them down separately.

- [ ] Archive or exclude repos you won't maintain rather than leaving them half-adopted.

### Phase 4: steady state

| ID  | Cadence                       | What happens                                             | Your effort     |
|-----|-------------------------------|----------------------------------------------------------|-----------------|
| SS1 | When you improve the standard | Edit the template, tests pass, tag                       | Minutes         |
| SS2 | Right after a tag             | Renovate opens a PR in every repo; CI runs               | Review + merge  |
| SS3 | Weekly (Monday)               | Grouped dependency PRs, lock maintenance                 | Review + merge  |
| SS4 | Weekly                        | Drift check flags anything behind or hand-edited         | Usually nothing |
| SS5 | October                       | Python version policy bump: one constant in the template | One template PR |

## Sources

- [Copier: updating a project](https://copier.readthedocs.io/en/latest/updating/)

- [Copier: configuring a template](https://copier.readthedocs.io/en/latest/configuring/)

- [Copier: creating a template](https://copier.readthedocs.io/en/latest/creating/)

- [Renovate copier manager](https://docs.renovatebot.com/modules/manager/copier/)

- [GitLab infra: Renovate-driven copier updates](https://gitlab.com/gitlab-com/gl-infra/common-ci-tasks/-/merge_requests/146)

- Companion: [Python Standard Stack (2026)](https://claude.ai/artifact/43VQjsBQk5sMDJeyL4aaJc)

All command output in this doc comes from a local run with copier 9.19.1, ruff 0.16.9 and Python 3.13 against a demo template built for this write-up.
