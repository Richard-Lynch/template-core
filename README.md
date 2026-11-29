# template-python-app

The [copier](https://copier.readthedocs.io) template every Richard-Lynch Python repo is generated
from, and kept in sync with. It owns the tooling (make, uv, Ruff, Pyrefly, pytest, prek, Renovate,
the devcontainer, CI callers, repository settings); each repo owns its code. A new template tag
reaches every repo as a Renovate PR, and that repo's CI decides whether it merges.

| ID  | Read                         | For                                                      |
| --- | ---------------------------- | -------------------------------------------------------- |
| R1  | This file                    | Using and changing the template; where every action runs |
| R2  | [DECISIONS.md](DECISIONS.md) | Every decision, with why                                 |
| R3  | [AGENTS.md](AGENTS.md)       | Rules for agents working in this repo                    |
| R4  | [docs/design/](docs/design/) | The design this implements (stack, config sync)          |

Related repos: [`workflows-python`](https://github.com/Richard-Lynch/workflows-python) (reusable
workflows and the `devcontainer-run` action, called `@v2`) and
[`config-renovate`](https://github.com/Richard-Lynch/config-renovate) (Renovate presets).

## Create a repo

Host needs: docker, python3 ≥ 3.12, node (the devcontainer CLI runs through npx), `gh`, uv (`uvx`).

```bash
uvx copier copy gh:Richard-Lynch/template-python-app my-service
cd my-service && git init -b main && git add -A && git commit -m "chore: copier copy" --no-verify
make up                                   # this checkout's devcontainer; postCreate runs `make setup`
git add uv.lock && git commit -m "chore: lock"   # hooks run in the devcontainer from here on
gh repo create Richard-Lynch/my-service --private --source . --push
make repo-apply                           # rulesets, merge settings, environments, Pages (you, as admin)
```

`--no-verify` on the very first commit only: the hooks don't exist until `make setup` has run.
From then on every change lands through a PR (the `main` ruleset requires it).

Questions (asked once, stored in `.copier-answers.yml`):

| ID  | Question         | Default                   | Effect                                                                                                                                  |
| --- | ---------------- | ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Q1  | `project_name`   | (required)                | kebab-case distribution name                                                                                                            |
| Q2  | `package_name`   | `project_name` snake_case | import name, `src/<package_name>/`                                                                                                      |
| Q3  | `description`    | `project_name`            | `[project] description`, package docstring                                                                                              |
| Q4  | `kind`           | `app`                     | `app`: FastAPI + FastMCP service, one pinned Python, prod image, smoke test, MCP bridge. `library`: SPEC 0 window, matrix, PyPI release |
| Q5  | `python_version` | `3.14`                    | apps only                                                                                                                               |
| Q6  | `features`       | `http`, `cli`, `data`     | `http`: httpx2 client factory. `cli`: Typer app + console script. `data`: Polars + DuckDB (+ pyarrow). Each with seed code and tests    |
| Q7  | `has_docs`       | `true` for libraries      | Zensical site, strict build in the gate, mike-versioned deploy to GitHub Pages                                                          |

Fleet-wide constants (`when: false`: never stored, so a change reaches every repo on its next
update, D22): `cooldown_days` (7), `library_pythons` (3.13–3.15), `library_dev_python` (3.14),
`coverage_floor` (95), `github_owner`, `workflows_repo` + `workflows_ref` (`workflows-python@v2`),
`renovate_repo` (`config-renovate`).

## What a generated repo gets

| ID  | File(s)                                                                           | Kind        | What                                                                                                                |
| --- | --------------------------------------------------------------------------------- | ----------- | ------------------------------------------------------------------------------------------------------------------- |
| G1  | `Dockerfile` `dev` stage, `.devcontainer/`, `.hadolint.yaml`                      | owned       | uv-managed Python from `.python-version`; uv, make, prek, copier, hadolint, git. Digest-pinned base images    |
| G2  | `Dockerfile` `prod` stage, `tools/smoke.py`                                       | owned, apps | Non-root service image; the smoke test probes it with `docker exec`                                                 |
| G3  | `Makefile`, `make/bridge.mk`, `tools/dev.py`, `tools/make_help.py`, `project.mk` (seeded) | owned | **The one entrypoint** (D63): `make` lists targets, `make check` is the gate; on the host every target runs in this checkout's devcontainer. The project's own targets go in `project.mk` |
| G5  | `.githooks/`, `.pre-commit-config.yaml`, `sgconfig.yml`, `astgrep/`, `zizmor.yml` | owned       | Hooks run prek in the devcontainer: Ruff, ast-grep, typos, actionlint, zizmor, hadolint, check-jsonschema           |
| G6  | `pyproject.toml`                                                                  | mixed       | `[project]` is the repo's; `[tool.*]`, `[build-system]` and the dev/docs groups are the template's                  |
| G7  | `.github/workflows/`                                                              | owned       | Callers of `workflows-python@v2`: `ci`, `drift`; `docs` (has_docs); `release` (libraries)                           |
| G8  | `.github/rulesets/`, `.github/repo-settings.json`, `tools/repo.py`                | owned       | Rulesets, merge settings, environments and Pages as code: `make repo-check` / `make repo-apply`                     |
| G9  | `renovate.json5`                                                                  | owned       | Extends `config-renovate:project`, sets the cooldown                                                                |
| G10 | `.claude/settings.json`; apps: `.mcp.json`, `tools/mcp_stdio.py`                  | owned       | Claude Code: allow `make`/`uv`/read-only git, deny `.env`; the app's MCP server as a git-rooted stdio bridge |
| G11 | `src/<pkg>/`, `tests/`, `README.md`, `AGENTS.md`, `docs/index.md`, `CHANGELOG.md` | seeded      | The quickstart (below), then the project's own                                                                      |
| G12 | `src/<pkg>/observability.py`                                                      | owned, apps | structlog + Logfire setup (D19, D33)                                                                                |

**Owned** files carry a `managed by template-python-app` header: change them here, never in a
project. **Seeded** files (`_skip_if_exists`) belong to the project from the first commit.

The seed is a quickstart: every piece of the stack has a working, tested example.

| ID  | Piece                           | Example in a generated app                                                                             |
| --- | ------------------------------- | ------------------------------------------------------------------------------------------------------ |
| S1  | Pydantic v2                     | `modules/hello/domain/models.py`: closed models, bounded fields, aware datetimes; JSON round trips     |
| S2  | pydantic-settings               | `settings.py`: one prefixed Settings model, the only reader of the environment                         |
| S3  | Ports and adapters              | `modules/hello/domain/ports.py`: a driving port (use cases) and a driven port (`Clock`)                |
| S4  | FastAPI, FastMCP                | `modules/hello/adapters/`: REST and MCP over one use-case port; `main.py` composes every module        |
| S5  | structlog + Logfire             | `observability.py`; the service logs an event; tests read it with `capture_logs`                       |
| S6  | httpx2                          | `http.py`: the only client factory (timeout, User-Agent)                                               |
| S7  | Typer                           | `cli.py`: `version`, and `serve` for apps                                                              |
| S8  | Polars + DuckDB                 | `data.py`: SQL over Polars frames, back to Polars via Arrow                                            |
| S9  | hypothesis                      | properties over names, timestamps, model round trips, DuckDB against Polars                            |
| S10 | inline-snapshot, dirty-equals   | the module's `test_rest.py`: OpenAPI contract snapshot; `IsDatetime`, `IsPartialDict` in `test_app.py` |
| S11 | time-machine                    | `test_clock.py`: the real clock frozen and shifted                                                     |
| S12 | anyio, FastMCP Client           | the module's `test_mcp.py`: its tools through an in-memory client and through `/mcp`                   |
| S13 | httpx2 MockTransport, CliRunner | `test_http.py`, `test_cli.py` (D10: no respx)                                                          |
| S14 | Modules (copier)                | `make module NAME=notes`: `scaffold/module/` rendered, registered in `registry.py`; `hello` is one     |

## Where things run

`make <target>` is the only command anyone types or documents (D63): on the host it runs the
target in this checkout's devcontainer, inside it runs directly, and CI runs the same targets.
Every action has one place it runs and one entrypoint, so a person, Claude Code and CI do the same
thing the same way. The checkout's devcontainer is the environment; the host holds only the
credentials (git push, `gh`) and the docker daemon.

| ID  | Action                     | Who                                   | Runs in                              | Entrypoint                                             | Why there                                                                             |
| --- | -------------------------- | ------------------------------------- | ------------------------------------ | ------------------------------------------------------ | ------------------------------------------------------------------------------------- |
| A1  | Create a repo              | person                                | host                                 | `uvx copier copy`, `gh repo create`, `make repo-apply` | Needs your GitHub credentials                                                         |
| A2  | Start the environment      | person, editor                        | host → devcontainer                  | `make up`, or the editor's "Reopen in Container"       | One container per checkout, worktrees included                                        |
| A3  | Run any target             | person, Claude Code                   | devcontainer                         | `make <target>`, the same on the host and inside       | The tools and versions CI uses (RULE-0077)                                            |
| A4  | Edit code                  | person, Claude Code                   | host files, bind-mounted             | editor                                                 | Files live on the host; the container sees them live                                  |
| A5  | Commit                     | person, Claude Code                   | host or devcontainer                 | `git commit`                                           | `.githooks/pre-commit` runs prek in the devcontainer either way                       |
| A6  | Push, open a PR            | person, Claude Code                   | host                                 | `git push`, `gh pr create`                             | Credentials stay on the host; `.githooks/pre-push` (Pyrefly) runs in the devcontainer |
| A7  | Merge                      | person, or Renovate automerge         | GitHub                               | squash merge                                           | `main` ruleset: PR + required checks, linear history, no bypass                       |
| A8  | Gate, matrix, smoke, audit | GitHub Actions                        | runner → devcontainer                | `ci.yml` → `workflows-python/python.yml@v2`            | Read-only tokens: PR code never holds a write token (STD-021)                         |
| A9  | Devcontainer image cache   | GitHub Actions, main only             | runner                               | the `image` job                                        | The only job with `packages: write`; runs merged code only                            |
| A10 | Docs                       | GitHub Actions, main and releases     | devcontainer builds, runner pushes   | `docs.yml` → `workflows-python/docs.yml@v2`            | The write token never enters the container                                            |
| A11 | Release (libraries)        | person merges a version bump; Actions | devcontainer builds, runners publish | `release.yml`                                          | The build holds no secret; TestPyPI → PyPI by OIDC; tag and release last              |
| A12 | Dependency updates         | Renovate                              | GitHub                               | `renovate.json5` → `config-renovate`                   | Automatic on every repo; minor/patch dev deps automerge on green CI                   |
| A13 | Template updates           | Renovate (copier manager)             | GitHub                               | `.copier-answers.yml`                                  | A PR per template tag; CI decides                                                     |
| A14 | Drift check                | GitHub Actions, weekly                | devcontainer                         | `drift.yml` → `make drift`                             | Catches a closed or missing template PR                                               |
| A15 | Repository settings        | person (admin)                        | host                                 | `make repo-check`, `make repo-apply`                   | Needs admin `gh`; CI's token can't read or write rulesets                             |
| A16 | MCP for Claude Code        | Claude Code                           | host → devcontainer                  | `.mcp.json` → `tools/mcp_stdio.py`                     | Starts this checkout's server if needed; stdio only, no host port                     |
| A17 | Dev server URLs            | person                                | host                                 | `make urls`                                            | Ports are Docker-assigned on loopback, so checkouts never collide                     |
| A18 | Prod image smoke           | person, CI                            | devcontainer, host daemon            | `make smoke`                                           | docker-outside-of-docker; the image is tagged per checkout                            |
| A19 | Change the template        | person, Claude Code                   | this repo's devcontainer             | `make check`, `make e2e`, `make dogfood`               | The same shape as a generated repo (D38)                                              |
| A20 | Machine setup              | ansible-mac                           | host                                 | the plays                                              | docker, node, uv (O9), global hooks dispatcher (O17)                                  |
| A21 | Add a module (apps)        | person, Claude Code                   | devcontainer                         | `make module NAME=notes [DESCRIPTION=...]`             | copier renders `scaffold/module/` (D64); registered and passing `make check` as made  |
| A22 | Clean up                   | person, the template's e2e            | host                                 | `make clean`                                           | Container, its venv volume, its images (smoke too); `make down` keeps the volume      |

## Change the template

1. Branch, then `make up` (this repo's devcontainer). Edit `template/` or `copier.yml`.
2. `make check`: prek hooks, the Jinja linter, ast-grep rule tests, Pyrefly and the fast tests. They
   render every answer combination (and hypothesis-generated ones) and run each project's own
   `make lint`, so they check exactly what the project checks (D43); plus structure, ruleset and
   update tests, and unit tests of the template-owned tools.
3. `make e2e`: renders an app and a library, builds each devcontainer on the host daemon and runs
   its full gate as CI does (failing on any warning line); then the app's smoke test, MCP bridge,
   `make` bridge and a worktree, and the library's matrix, build, versioned docs and API-break check.
4. `make dogfood` after changing a file this repo shares (`tests/test_repo.py` names them).
5. PR (CI runs gate + e2e), squash merge. Tag `vX.Y.Z`: Renovate opens the copier PR everywhere.

| ID  | Change                                  | Do                                                                                            |
| --- | --------------------------------------- | --------------------------------------------------------------------------------------------- |
| H1  | A tool setting for every repo           | Edit the owned file / `[tool.*]` in `template/`; tag a minor                                  |
| H2  | A fleet value (cooldown, Python window) | Change the constant in `copier.yml`; tag a minor                                              |
| H3  | A new per-repo choice                   | New question with a default, so `copier update --defaults` keeps working                      |
| H4  | A dependency floor                      | At least `cooldown_days` old (D35)                                                            |
| H5  | Remove/rename an owned file             | Copier deletes files the template drops; tag a major and say so in the tag message            |
| H6  | CI logic                                | Change `workflows-python`, move its `v1`; a breaking change is `v2` + bump `workflows_ref`    |
| H7  | Required checks                         | Job names in `workflows-python` and `template/.github/rulesets/main.json.jinja` move together |

Keep the template free of `_tasks`, `_migrations` and Jinja extensions (D23).

## Releasing a library to PyPI

Merge a PR that bumps `[project].version` and adds its `## [x.y.z]` section to `CHANGELOG.md`.
`release.yml` then builds in the devcontainer, publishes to TestPyPI, then PyPI, then tags `vx.y.z`
and creates the GitHub release with that section as its notes, and deploys the versioned docs.
One-time setup per package: on [PyPI](https://pypi.org/manage/account/publishing/) and
[TestPyPI](https://test.pypi.org/manage/account/publishing/) add a pending trusted publisher (owner
`Richard-Lynch`, the repository, workflow `release.yml`, environment `pypi` / `testpypi`).
`make repo-apply` creates both environments, deployable from `main` only.

## Layout

```text
copier.yml     questions + fleet constants
template/      the project as Jinja sources (`*.jinja` rendered; other files copied verbatim)
tests/         test_template.py (render + lint every combination, hypothesis over answers, update),
               test_tools.py (template-owned tools), test_lint_jinja.py, test_repo.py (dogfood),
               test_e2e.py (full gates in nested devcontainers)
tools/         dev.py + repo.py (shared with generated repos), render.py, lint_jinja.py, dogfood.py
docs/design/   the design handover this implements
```

## Open items

| ID  | Item                                                                                                                                                                              |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| O1  | Handover items still open: Pyrefly in PyCharm, Mend Renovate + `--trust`, Renovate on git-tag deps; ty 1.0 is [#2](https://github.com/Richard-Lynch/template-python-app/issues/2) |
| O9  | Host uv is 0.12.3: [ansible-mac#76](https://github.com/Richard-Lynch/ansible-mac/issues/76) (deferred; only host-side `uv` needs it)                                              |
| O17 | Hooks on a fresh clone before `make setup`: [ansible-mac#77](https://github.com/Richard-Lynch/ansible-mac/issues/77)                                                              |
| O18 | `make repo-apply` enables Pages only once the first docs deploy has created `gh-pages`                                                                                            |
