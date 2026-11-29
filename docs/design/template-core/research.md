# Research notes for #12 (condensed from the subagent reports)

## Testing strategy (owner, 2026-11-29)

- Three tiers: single (each stack, kind and interface alone), then pairwise (every pair), then all (everything on).
- Fast suite: render plus lint for single and pairwise.
- e2e: a representative single, one pair, and "all", with gate and smoke. "all" also gets its own CI job.
- The matrix is generated from the list of stacks, so a new layer joins all three tiers automatically.

## Copier mechanics (experiments, copier 9.19.1)

- **Adding a stack:** `copier update --defaults -d 'stacks=[python, db]'` brings in the new stack's directory, its seeded files included (`_skip_if_exists` applies only to existing files). Other answers are kept. It works together with a version bump; locally edited owned files get inline conflict markers.
- **Removing a stack:** copier DELETES every file it rendered for that stack, local edits and seeded files included. Files the template never made survive. So `make update` must refuse a dirty tree, and the docs must warn.
- **Multiselect:** `-d 'stacks=[a, b]'` (YAML) or the JSON form both work. `--defaults` is required when there is no TTY.
- **`!include` in copier.yml works:** separate YAML documents (`---`), paths relative to the copier.yml directory and not rendered. `_exclude`, `_skip_if_exists`, `_secret_questions` and `_jinja_extensions` are concatenated; other keys, the later file wins. Question order follows document order. List the files explicitly (glob order is unsorted).
- **Per-layer question files:** they can sit in each layer directory if `_exclude` has `copier.*.yml`.
- **Stack-only questions:** use `when: "{{ 'db' in stacks }}"`. The answer is dropped when the stack is removed; re-adding gives the default back. Every one needs a default.
- **Directories named from answers:** they move or delete files when the answer changes, and a `for` loop can't fan out directories. So stacks get fixed directory names (`python/`, `db/`, `web/`, `infra/`, `ansible/`), and several services within a stack are modules.
- **GOTCHA:** with `_subdirectory` set, copier's DEFAULT_EXCLUDE is NOT applied (`_template.py:344`). template-core must list copier.yml, ~*, *.py[co], **pycache**, .git, .DS_Store and .svn. This also affects template-python-app today (why the nested copier.yml ships; my D64 comment is wrong): fix it.
- **Relative `_src_path`:** a later update fails, so always copy from gh: or an absolute path.
- **Conflict mode:** keep inline (Renovate flags conflicted status).
- **Renovate's copier manager:** `copier update --skip-answered --defaults --answers-file --vcs-ref`. It commits added and deleted files, can't change answers (adding a stack is always a manual `make update`), and reports conflicts as artifact errors.

## db and workers (#15, #16)

- **Postgres 18 on trixie,** pinned by digest (`postgres:18.6-trixie@sha256:e3d24f69…`). Hold off 19 until 19.2. The volume path is /var/lib/postgresql from 18. Renovate bumps the digest within a major only; majors are manual (pg_upgrade).
- **Dev:** the devcontainer moves to Compose (`dockerComposeFile`) for EVERY repo. The root compose.yaml has the dev service; `db/compose.yaml` is `include:`d conditionally. Named volumes are per Compose project. The db isn't published by default (optional 127.0.0.1::5432 shown in `make urls`). `depends_on: service_healthy`.
- **Collision:** the devcontainer CLI's project name is `<basename>_devcontainer`, so dev.py must export `COMPOSE_PROJECT_NAME=<basename>-<sha1(path)[:8]>` (VS Code won't; document it). `make clean` does `docker compose -p <proj> down --volumes --rmi local` plus the label sweep.
- **Tests:** the same Compose db, no testcontainers. A conftest builds a `test_template` database (alembic upgrade heads behind a file lock), a per-xdist-worker `CREATE DATABASE test_<worker> TEMPLATE`, and per-test savepoint rollback.
- **CI:** devcontainers/ci `up` starts the Compose project, then `make ci`. No `services:` needed.
- **Stack:** SQLAlchemy 2.1 async + psycopg 3.3 (one driver, sync or async, ships its own types) + Alembic 1.20. Rejected: SQLModel, advanced-alchemy, asyncpg (a second driver, stubs needed).
- **Layout:**
  - `db/`: `compose.yaml`, `db.mk`, README, CODEOWNERS.
  - Python side: `src/<pkg>/db/` (`base.py` with a naming convention, `engine.py`, `migrations/` inside the package so prod can migrate, `__main__.py`).
  - Per module: an async `<Name>Repository` port, `adapters/db.py` (ORM row plus `Sql<Name>Repository`, `model_validate(from_attributes=True)`), and an in-memory fake.
  - The module scaffold gets a `db` bool (default: the db stack is on).
  - Use-case ports become async: a D64 contract change.
- **Targets:** db-migrate, db-revision MSG=, db-downgrade, db-reset, and db-check (a scratch database: upgrade heads, `alembic check`, down to base, up again; part of `check`), plus an optional db-shell.
- **Smoke:** the prod container on `<proj>_default`, a scratch db, `python -m <pkg>.db upgrade`, and a readiness probe that touches the db.
- **Gates:** Alembic post_write_hooks run Ruff; ignore `migrations/versions/*`; omit migrations from coverage; deptry DEP002 for psycopg; spike pyrefly strict on `Mapped`.
- **Workers:** procrastinate 3.12 (Postgres-only, async, psycopg 3, typed, an in-memory testing connector, ships Alembic revisions under `procrastinate.contrib.alembic:versions`). Runner-up pgqueuer (churn). arq is in maintenance mode (Redis); no to saq, taskiq, dramatiq and celery.
  - `src/<pkg>/worker.py` holds the App(PsycopgConnector). Tasks live per module in `adapters/tasks.py`. A `<pkg>-worker` console script runs from the same prod image; `make worker` runs it in dev.
  - `worker` REQUIRES `db` (a validator or auto-enable).
  - Observability: structlog's ProcessorFormatter plus logfire's instrument_psycopg and a per-task span.
- **Risks:** Compose touches the core for every repo (D53 ports, D68 clean); async ports; pyrefly strict with SQLAlchemy and procrastinate needs a spike; zero-downtime migrations belong to #17.

## Lifecycles and skills

- **Single source:** `lifecycles.toml` at template-core's root (stdlib tomllib). `make dogfood` renders the README "Where things run" lifecycle rows between markers from it. `tests/test_lifecycles.py` cross-checks: targets are in `make help` (of core, or of a render with the layers on), test node ids exist, the README matches, SKILL.md exists and its `allowed-tools` name the targets. In reverse: no orphan skill, no target missing from the table, no L1–L10 id missing.
- **Skills:**
  - Generated-repo skills (module, stack, update, clean) are owned template files at `template/.claude/skills/<name>/SKILL.md`, with conditional names per stack.
  - Template-author skills (layer, module-template, release, release-tool, retire-tpa) sit in core's `.claude/skills`.
  - `new-repo` is a cc-marketplace plugin, because it must exist before any repo does.
  - Format follows the marketplace: frontmatter name/description/user-invocable/disable-model-invocation/argument-hint/allowed-tools [Bash(make <t>:*)]. The body runs the make target, reads its failures, checks what it verifies, and stops on red. No logic and no raw commands.
  - Skill tests: frontmatter schema; allowed-tools targets exist; every backticked make X exists; a denylist of raw uv/copier/docker/gh; a skill exists if and only if its layer is on.
- **Lifecycle table:**
  - L1: `uvx copier copy` (the one raw step), then a new `make bootstrap` (host: git init, commit, up, lock commit, gh repo create, repo-apply, watch the first CI; idempotent).
  - L2: make module (exists).
  - L3: a new `make add-stack STACK=` (appends to stacks, copier update, setup, check).
  - L4: make update and drift.
  - L5: `make release` in each tool repo; drift also reports pins that are behind.
  - L6: check/e2e/dogfood, plus an optional `make layer NAME=` scaffold and a layer-contract test.
  - L7: dogfood.
  - L8: a new `make release VERSION=` in core (host: main, clean tree, green CI; semver enforced: removing an owned file means a major; push the tag).
  - L9a: `make module-remove NAME=`.
  - L9b: `make remove-stack STACK=` (destructive, needs a clean tree).
  - L9c: make clean (and the db volume).
  - L10: a final tpa release whose drift says "regenerate from template-core", then archive. A parity test checks core's targets ⊇ tpa's.
- **Gaps today:**
  - No skills at all.
  - L1 is six raw commands with no test.
  - L4: no e2e of `make update` and no recorded pilot.
  - L5: no target or row, and a pin-ownership conflict: `workflows_ref` is a `when:false` constant, so a Renovate bump in a generated repo gets reverted by the next update. One owner per pin is needed.
  - L8 is a manual tag.
  - bridge.mk hard-sets HOST_TARGETS, so it needs a `+=` hook for repo host targets.
  - A-row IDs are positional; let the TOML own the IDs.

## Versioned behaviour and pins (R9, L5, L8)

**Package**
- Names: `devkit-core` (repo and distribution), `devkit_core` (import), `dk` (CLI). It follows D31 and doesn't clash with ansible-devkit's `devkit`/`argspec` CLIs.
  - One package with subcommand groups per stack: `dk repo|help|python module|smoke|api-check|release`. One version, one pin.
  - Check `dk` doesn't clash with another CLI on PATH.
- Distribution: git tags only, no PyPI (as ansible-devkit). Protect `v*` tags with a no-bypass ruleset.
  - Keep it STDLIB-ONLY: a uv git install is neither hash-locked nor covered by the cooldown.
- Installed in the core dev image like prek and copier:
  - `# renovate: datasource=github-tags depName=Richard-Lynch/devkit-core`
  - `ARG DEVKIT_CORE_VERSION`, then `uv tool install git+…@ver`
  - Not a pyproject dependency (non-Python stacks; pyproject is owned).
- Config: no `devkit.toml`; it would clash with ansible-devkit's root devkit.toml. `dk` reads `.copier-answers.yml`; an optional seeded `devkit-core.toml` only if needed.
- What moves where:
  - Into the package: make_help, module, smoke, api_check, release, AND repo.py. repo.py is triplicated today: tpa/tools, tpa/template/tools, workflows-python/tools. For it, dev.py passes the host's `gh auth token` as GH_TOKEN into the container for that one command; the fallback is to keep repo.py copied.
  - mcp_stdio.py folds into `dev.py mcp`.
  - Stays copied: bridge.mk, dev.py.

**Pin rule: every pin has one home.**
- A pin in a template-owned file is bumped only in template-core and reaches repos through the copier PR.
- Renovate in a generated repo never edits owned files.
- Repo-owned pins (uv.lock, `_commit`) are bumped in the repo.

**Pin table**

| Thing | Pin lives in | Bumped by / cooldown |
|---|---|---|
| devkit-core | Dockerfile ARG + renovate comment | Renovate in core; no cooldown; automerge on green e2e |
| workflows-* | copier.yml constant `workflows_ref: v2.1.0` (EXACT tag; `# renovate:` comment on the default line) | Renovate in core |
| config-renovate | a new `renovate_ref` constant; the preset pinned `…:project.json5#vX.Y.Z` | Renovate in core |
| Base images, ARGs | Dockerfile.jinja | Renovate in core; 7 days |
| devcontainer CLI version in dev.py | npm custom manager | Renovate in core |
| `_commit` | the generated repo | copier manager in the repo (works: the pilot got PR #7 for v1.2.2 from Renovate) |
| uv.lock | the generated repo | Renovate in the repo; 7 days |

**L8 hands-free chain**
- Tool release → core Renovate PR → automerge on green → AUTO patch release of core → copier PRs in the repos.
- Core's CI validates each tool release against every combination first.

**Renovate changes**
- config-renovate `default.json5`:
  - a `Richard-Lynch/**` rule: `minimumReleaseAge null`, any time, grouped;
  - `pinDigests false` for our own actions (zizmor ref-pin).
- config-renovate `project.json5`:
  - disable the renovate-config-presets manager;
  - extend ignorePaths to every owned file carrying a pin, ideally rendered per repo from the per-layer owned-file list, with a test.
- template-core's own renovate config:
  - a copier.yml custom manager (`default: x # renovate: datasource= depName=`);
  - a github-actions fileMatch for `.yml.jinja`. Unverified: the built-in pattern may miss it; tpa has had no Renovate PRs at all, so check the app is installed.
  - automerge own patch and minor bumps; majors via the dashboard.

**Stop floating major tags**
- workflows-python v2 = 6c9765c, an untagged `feat!` after v2.0.0. Callers run unpinnable code, and moving the tag needed a force-push.
- Use exact vX.Y.Z tags plus Renovate PRs (that's the CI verification L5 asks for).
- Migration: tag current main as v3.0.0, switch the constant, delete v1/v2, and re-pin the internal devcontainer-run action.

**From ansible-devkit**
- Copy: exact-tag validators, a tag-pinned preset, grouped own releases with pinDigests false, `job.workflow_sha` with `uvx --from git+…@sha` inside reusable workflows, majors via the dashboard.
- Avoid: a version as a QUESTION (sticky answers, D22); no answers file; the same version in two files.

**Risks**
- Every tool patch means fleet-wide PRs (group them and automerge).
- A bad tool release reaches everyone (each repo's CI gates it).
- A token passed into the container for repo-apply.
- Unverified: whether `minimumReleaseAge null` in packageRules overrides the top level.

## Owner request (2026-11-29): per-layer tests and shared helpers

- Each layer defines its own tests and what they look for.
- Common helpers for the checks templates need all the time:
  - a file exists or is absent;
  - contents, a line in a file;
  - TOML/YAML/JSON keys;
  - lint, format, and no-diff (formatter/fix rewrites nothing);
  - make targets present;
  - warning-free output;
  - git status clean;
  - answers stored.
- This goes in the plan's testing section next to single → pairwise → all.

## Native composition (verified: Docker 29.7, Compose v5.3, devcontainer CLI 0.91, prek 0.5.12, make 3.81/4.4)

**Layout (python-app + db)**
- Root:
  - `Makefile` (no Jinja): `include make/bridge.mk` plus `include $(sort $(wildcard */stack.mk))` inside the IN_DEVCONTAINER block.
  - `compose.yaml.jinja`: the dev service plus one `include:` line per stack.
  - `.devcontainer/devcontainer.json`: `dockerComposeFile`, service `dev`, `initializeCommand`.
  - `.devcontainer/Dockerfile.jinja`: the dev image; core tools plus one block per stack toolchain.
  - `.pre-commit-config.yaml`: core hooks only, as `language: system` tools baked into the image.
  - CI: `.github/workflows/core.yml` plus one conditional `<stack>.yml` caller per stack.
  - Rulesets: `.github/rulesets/main.json` (no Jinja) plus a conditional `ci-<stack>.json` per stack.
  - Also: CODEOWNERS.jinja, `.gitignore` (core), `renovate.json5`, README/AGENTS (per-stack sections), `tools/dev.py`.
- `python/`: `stack.mk`, a standalone `pyproject.toml` + `uv.lock` (not a uv workspace), `.python-version`, `.pre-commit-config.yaml`, `.gitignore`, the prod Dockerfile, `src/`, `tests/`.
- `db/`: `stack.mk`, `compose.yaml`, `migrations/`, `.pre-commit-config.yaml` (sqlfluff later).

**make**
- Fragments add prerequisites to the aggregate targets (`check: python-check`, `setup: python-setup`). Make merges prerequisite-only rules on both 3.81 and 4.4.
- Stack targets are named `<dir>-<verb>`, written literally (not `$(STACK)`) so `make_help` lists them.
- Recipes run from the root (`uv run --directory python`).
- The bridge is unchanged: the host falls through to FORWARD for every stack target.

**Devcontainer on Compose: verified**
- The include brings up `db` and `dev`; the `db` hostname resolves; `127.0.0.1::8000` still gets a Docker-assigned port.
- The `devcontainer.local_folder` label is still set; `--mount` for the worktree `.git` works; build with `--cache-from` works.
- **ISOLATION BUG (reproduced):** the Compose project name defaults to the folder basename, so a second checkout with the same basename reused the first one's container, mounted on the wrong folder.
  - Fix (verified): `initializeCommand: python3 tools/dev.py env` writes a gitignored `.env` with `COMPOSE_PROJECT_NAME=<name>-<sha256(path)[:8]>`. That gives distinct projects and volumes.
- **Volumes:** declare the venv volume in compose.yaml (volumes from devcontainer `mounts` survive `down -v`). The shared uv cache uses a fixed `name: uv-cache`.
- **Clean:** `docker compose -p $NAME down -v --rmi local` plus the smoke-image label sweep.
- Rejected: Postgres inside the dev image (diverges from prod); features per stack (nothing gained now).

**Compose `include:`**
- Needs Compose ≥ 2.20. A relative build context resolves to the included file's directory.
- A missing include is an error, so there's one conditional include line per stack.

**Hooks: prek workspace mode (verified)**
- Nested `python/.pre-commit-config.yaml` hooks run with cwd `python/` and relative paths; root hooks see every file; `prek run python/` selects one project.
- `-c/--config` DISABLES discovery, so the `.githooks` shims must drop `--config`.

**CI**
- `core.yml` runs make lint + drift. `python.yml` calls workflows-python, which needs a new `target`/`stack` input instead of the hard-coded `make check` (a breaking change, v3).
- Compose brings Postgres up in CI through devcontainer-run.
- Required checks: one ruleset per stack (GitHub aggregates all active rulesets), so main.json has no Jinja.
- NO `paths:` filters on workflows that carry required checks (skipped means pending forever).

**Python**
- Standalone `python/pyproject.toml` + `uv.lock`. ruff, pyrefly, pytest, deptry and ast-grep config live in `python/`; typos stays at the root.
- `python-check` = `prek run python/ --all-files`, then pyrefly, then pytest, all with `--directory python`.
- `UV_PROJECT_ENVIRONMENT=/opt/venv` works for one Python stack; a second Python service needs a per-stack venv (decide later).

**Remaining Jinja**
- compose.yaml: includes.
- dev Dockerfile: per-stack blocks.
- devcontainer.json: name plus editor extras.
- CODEOWNERS, README/AGENTS: per-stack lines.
- None in: Makefile, main.json, the root prek config, .gitignore.

**Risks**
- `initializeCommand` must run in every entry point (editor, CLI and devcontainers/ci all do), so the host and runner need python3.
- devcontainers/ci with Compose plus an image cache is unproven (devcontainers/ci#302): pilot it.
- `repo.py` with several rulesets.
- The D38 dogfooded Dockerfile moves to `.devcontainer/`.
- `make help` order follows the directory sort.
