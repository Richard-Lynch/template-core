# template-python-app

The [copier](https://copier.readthedocs.io) template every Richard-Lynch Python repo is generated from,
and kept in sync with. It owns the tooling (uv, Ruff, Pyrefly, pytest, prek, just, Renovate, the
devcontainer and CI callers); each repo owns its code. A new template tag reaches every repo as a
Renovate PR, and that repo's CI decides whether it merges.

| ID  | Read                         | For                                                                                      |
| --- | ---------------------------- | ---------------------------------------------------------------------------------------- |
| R1  | This file                    | Using and changing the template                                                          |
| R2  | [DECISIONS.md](DECISIONS.md) | Every decision, with why; open items at the end of this file                    |
| R3  | [AGENTS.md](AGENTS.md)       | Rules for agents working in this repo                                                    |
| R4  | [docs/design/](docs/design/) | The design this implements: the stack, and config sync (copier + Renovate + reusable CI) |

Related repos: [`ci`](https://github.com/Richard-Lynch/ci) (reusable workflows, called `@v1`) and
[`renovate-config`](https://github.com/Richard-Lynch/renovate-config) (shared Renovate presets).

## Create a repo

```bash
uvx copier copy gh:Richard-Lynch/template-python-app my-service
cd my-service && git init && git add -A && git commit -m "chore: copier copy"
# open in the devcontainer: postCreate runs `just setup`, which creates uv.lock
git add uv.lock && git commit -m "chore: lock"      # from inside the devcontainer (the hooks live there)
```

Questions (asked once, stored in `.copier-answers.yml`):

| ID  | Question         | Default                      | Effect                                                                                                                                            |
| --- | ---------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Q1  | `project_name`   | (required)                   | kebab-case distribution name                                                                                                                      |
| Q2  | `package_name`   | `project_name` in snake_case | import name, `src/<package_name>/`                                                                                                                |
| Q3  | `description`    | `project_name`               | `[project] description`, package docstring                                                                                                        |
| Q4  | `kind`           | `app`                        | `app`: FastAPI + FastMCP service, one pinned Python, prod image + smoke test. `library`: SPEC 0 window, interpreter matrix, PyPI release workflow |
| Q5  | `python_version` | `3.14`                       | apps only: `.python-version` and `requires-python`                                                                                                |
| Q6  | `has_docs`       | `true` for libraries         | Zensical site + `just docs` / `docs-build`                                                                                                        |

Fleet-wide constants (`when: false` in `copier.yml`: never stored, so changing one reaches every repo
on its next update, D22):

| ID  | Constant                 | Now               | Rendered into                                                   |
| --- | ------------------------ | ----------------- | --------------------------------------------------------------- |
| K1  | `cooldown_days`          | 7                 | `[tool.uv] exclude-newer`, `renovate.json5` `minimumReleaseAge` |
| K2  | `library_pythons`        | 3.13, 3.14, 3.15  | libraries' `requires-python` floor, classifiers, CI matrix      |
| K3  | `library_dev_python`     | 3.14              | libraries' `.python-version` (the devcontainer interpreter)     |
| K4  | `coverage_floor`         | 95                | `[tool.coverage.report] fail_under`                             |
| K5  | `github_owner`, `ci_ref` | Richard-Lynch, v1 | workflow callers, Renovate preset                               |

## What a generated repo gets

| ID  | File(s)                                                              | Kind                         | What                                                                                                                     |
| --- | -------------------------------------------------------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| G1  | `Dockerfile` (`dev` stage), `.devcontainer/`                         | owned                        | The dev environment: uv-managed Python from `.python-version`, uv, just, make, prek, copier, git. CI runs the gate in it |
| G2  | `Dockerfile` (`prod` stage), `scripts/smoke.py`                      | owned, apps                  | Non-root service image + host smoke test (`/healthz`, MCP initialize)                                                    |
| G3  | `justfile`, `just/*.just`, `Makefile`                                | owned                        | `just check` is the gate; `make <x>` forwards to `just <x>`. Local recipes go below the justfile marker                  |
| G4  | `.pre-commit-config.yaml`, `sgconfig.yml`, `astgrep/`, `zizmor.yml`, `_typos.toml` | owned (`_typos.toml` seeded) | prek hooks (incl. actionlint, zizmor), ast-grep rules + their tests, typos |
| G5  | `pyproject.toml`                                                     | mixed                        | `[project]` is the repo's; `[tool.*]`, `[build-system]` and the dev/docs groups are the template's                       |
| G6  | `.github/workflows/`                                                 | owned                        | `ci.yml` and `drift.yml` call `ci@v1`; libraries also get `release.yml` (Trusted Publishing)                             |
| G7  | `renovate.json5`                                                     | owned                        | Extends `renovate-config:project`, sets the cooldown                                                                     |
| G8  | `src/<pkg>/`, `tests/`, `README.md`, `AGENTS.md`, `docs/index.md`    | seeded                       | Created once, never overwritten. Apps: the hexagonal FastAPI + FastMCP skeleton (D29)                                    |
| G9  | `src/<pkg>/observability.py`                                         | owned, apps                  | structlog + Logfire setup (D19, D33)                                                                                     |
| G10 | `.claude/settings.json`, `.mcp.json` (apps) | owned | Claude Code: allow the just/uv/git workflow, deny `.env`; apps register their dev MCP server (`localhost:8000/mcp`) and pre-approve it (D39). Personal overrides: `.claude/settings.local.json` (gitignored) |

**Owned** files carry a `managed by template-python-app` header: change them here, never in a project.
**Seeded** files (`_skip_if_exists`) belong to the project from the first commit.

## How CI uses the devcontainer

Every job runs inside the repo's own `.devcontainer/devcontainer.json`, built by
[`devcontainers/ci`](https://github.com/devcontainers/ci) exactly as an editor builds it (postCreate
`just setup` included), with `UV_LOCKED=1` so a stale lock fails (D26, D27, D41):

| ID | Repo | Job | Runs |
| --- | --- | --- | --- |
| J1 | generated | `ci@v1` gate | `just check` |
| J2 | library | `ci@v1` matrix | `just test-on <python>` per `library_pythons` |
| J3 | app | `ci@v1` smoke | `just smoke`: builds the prod image on the runner's daemon (docker-outside-of-docker) and probes it with `docker exec` |
| J4 | library | `ci@v1` build (release) | `just build`; the publish job only downloads the artifact |
| J5 | generated | `ci@v1` drift | `just drift` |
| J6 | this repo | gate (`ci@v1`) | `just check` |
| J7 | this repo | e2e | `just e2e`: renders an app and a library and runs J1–J4's commands in their devcontainers, nested on the runner's daemon |

## Change the template

1. Open this repo in its devcontainer (same image as the generated repos, D38). Edit `template/` or
   `copier.yml`.
2. `just check`: prek hooks, the Jinja linter, ast-grep rule tests, Pyrefly, and the fast tests, which
   render every answer combination and run each one's own `just lint` (so they check exactly what the
   project checks, D43), plus structure tests and a `copier update` test (D36).
3. `just e2e` (in the devcontainer too): renders an app and a library, builds each one's devcontainer
   on the host daemon, and runs its full gate as CI does (failing on any warning line), then the app
   smoke test and the library matrix, build and docs. CI runs both.
4. Conventional commit, PR, merge. Tag `vX.Y.Z`: Renovate's copier manager opens
   "Update template-python-app to vX.Y.Z" in every repo.

`just render kind=library has_docs=false` renders a sample into `.render/sample/` to look at.

| ID  | Change                                  | Do                                                                                       |
| --- | --------------------------------------- | ---------------------------------------------------------------------------------------- |
| H1  | A tool setting for every repo           | Edit the owned file / `[tool.*]` in `template/`; tag a minor                             |
| H2  | A fleet value (cooldown, Python window) | Change the constant in `copier.yml`; tag a minor                                         |
| H3  | A new per-repo choice                   | New question in `copier.yml` with a default, so `copier update --defaults` keeps working |
| H4  | A dependency floor                      | Keep it at least `cooldown_days` old (D35)                                               |
| H5  | Remove/rename an owned file             | Copier deletes files the template drops; tag a major and say so in the tag message       |
| H6  | CI logic                                | Change `ci` and move its `v1` tag; a breaking change is `v2` + bump `ci_ref` here        |

Keep the template free of `_tasks`, `_migrations` and Jinja extensions (D23): the hosted Renovate app
then runs `copier update` without `--trust`.

## Layout

```text
copier.yml            questions + fleet constants
template/             the project as Jinja sources (`*.jinja` rendered; other files copied verbatim)
tests/                test_template.py (fast: render + lint every combination, copier update),
                      test_lint_jinja.py, test_repo.py (dogfood parity), test_e2e.py (full gate in devcontainers)
tools/                render.py (`just render`), lint_jinja.py (Jinja source linter)
docs/design/          the design handover this implements
Dockerfile, .devcontainer/, justfile, Makefile, .pre-commit-config.yaml, renovate.json5, .github/
                      this repo's own tooling: the same as a generated repo's
```

## Host requirements

Docker and a devcontainer client (VS Code, or `npx @devcontainers/cli`). Everything else, `just e2e`
included, runs in the devcontainer.

## Open items

| ID    | Item                                                                                                                                                                              |
| ----- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| O1–O8 | From the design handover: Pyrefly in PyCharm, respx vs httpx2, Mend Renovate + `--trust`, `uv audit` flag, Zensical strict build, Renovate on git-tag deps, ty 1.0. (O4, action majors, is resolved: all pinned to current releases by SHA, D40) |
| O9    | Host uv is 0.12.3: [ansible-mac#76](https://github.com/Richard-Lynch/ansible-mac/issues/76). Then set `required-version = ">=0.13"` here |
| O10   | Not yet run on GitHub: create the three repos, set `ci`'s Actions access to "repositories owned by the user", tag `ci@v1` and `template-python-app@v1.0.0`                        |
| O12   | No devcontainer image cache in CI yet (`devcontainers/ci` `cacheFrom` needs a registry push, which needs a write token outside PR jobs)                                           |
| O13   | `drift.yml` needs read access to this repo if it stays private                                                                                                                    |
| O14   | Apply `<type>-<slug>` to `ci` and `renovate-config`? (e.g. `workflows-python`, `config-renovate`)                                                                                 |
| O15   | Claude Code runs on the host, where just/prek/uv 0.13 are missing: run it in the devcontainer (Claude Code devcontainer feature) or wrap commands in `devcontainer exec` |
| O16   | Fixed dev ports (8000, 8001) collide across worktrees on the host: per-checkout derived port (proposal P1) |
