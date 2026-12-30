# Plan: template-core (#12), the v2 plan (the v3 design is on the `v3` branch: [entities.md](https://github.com/Richard-Lynch/template-core/blob/v3/docs/design/template-core/entities.md))

Built from [spec.md](spec.md) (R1–R12, AC1–AC9), [research.md](research.md) and
[reviews.md](reviews.md): Fable's plan review plus the app-mr-potato-head friction log. **Revision 2**
folds in that review, the friction triage and the owner's decisions Q22–Q27. Status: **approved; revision 3 adds the spike corrections (§0); step 2 (the foundation) built, see §11 progress.** Decisions still open are marked **OD-n** and collected at the end.

## 0. Spike corrections (revision 3, binding; they supersede the sections below where they differ)

All eleven spikes are done and every one is a GO. Details and reference code are in
[spikes.md](spikes.md) and `spikes/`.

**Ownership and copier (S9)**

- An **example is owned while its toggle is on** (not seeded), so a deleted `hello` stays deleted and
  template changes 3-way merge into it.
- **Seeded files are written only on copy or on an explicit reseed:** `_exclude` on
  `_copier_operation == 'update'`, unless the stack is in a hidden `reseed` question (not stored).
  **`make add-stack` is the only way to add a stack** (it passes `-d reseed=[stack]`), pinned by a
  contract test.
- Every `_exclude` and `_skip_if_exists` pattern is **anchored with `/`**. Today's unanchored
  `README.md` matches every README, which is a bug.

**Compose devcontainer (S1, S6)**

- The staleness guard runs in **`dev.py env` (`initializeCommand`)**: when the dev container's
  `config_hash` (over `.devcontainer/**`, `compose.yaml` and `*/services.yaml`) is stale, or its
  `devcontainer.local_folder` label is missing, it runs `docker compose down --remove-orphans`.
  `devcontainer up` then rebuilds, from the CLI, VS Code and CI alike. Adding a stack takes about 12s.
- The dev container is **only ever started by `devcontainer up`**, never `docker compose up` (that
  loses the CLI's labels).
- **Stack compose files are `<stack>/services.yaml`** (not compose.yaml, which compose auto-discovers).
- **The `depends_on` lines are Jinja in the root `compose.yaml`,** next to each include line (an
  included file can't extend `dev`).
- **compose `name: ${COMPOSE_PROJECT_NAME:?…}`.** `DEV_WORKSPACE` equals `${localWorkspaceFolder}`
  exactly (don't resolve symlinks).
- **CI:** devcontainers/ci with `imageName` and `push: filter`, and **no `cacheTo`** (it breaks
  compose). Prebuilding with build-push-action is the fallback. Cold-runner cache hits get piloted.

**Config overlays (S10).** Every Python tool except deptry has an owned base and a project overlay:

| Tool          | Owned base                     | Project overlay                                                                                           |
| ------------- | ------------------------------ | --------------------------------------------------------------------------------------------------------- |
| ruff          | `ruff.base.toml`               | `ruff.toml` (`extend`); a contract test bans `select`, `per-file-ignores` and `banned-api` in the overlay |
| pyrefly       | `pyrefly.base.toml`            | `pyrefly.toml` (`extends`; **pyrefly does support it**)                                                   |
| pytest        | owned `pytest.toml`            | `tests/conftest.py` `pytest_configure`                                                                    |
| coverage      | owned `.coveragerc.toml`       | none                                                                                                      |
| deptry        | none                           | `[tool.deptry]` stays in pyproject, **seeded**                                                            |
| typos         | `typos.base.toml` (`--config`) | seeded `_typos.toml`                                                                                      |
| import-linter | `importlinter.base.ini`        | `.importlinter`                                                                                           |

**Import rules (S11)**

- A **static owned wildcard `importlinter.base.ini`**: layers domain<ports<adapters across
  `modules.*`, a framework-free `*.domain`, and acyclic modules.
- **`dk deps`** handles sync (the only writer of `depends_on`), the stale check, cross-module "via
  ports" and the `common` rule, with file:line and the fix. It takes 0.27s on 1,400 files.
- There are **no per-module generated contracts.**
- **Frontmatter:** `---` YAML restricted to a **flat subset**, with JSON Schema 2020-12 in dk
  (stdlib-validated) and CI cross-checked by check-jsonschema.

**devkit-core (S5, S3)**

- `dk` is pinned by **commit SHA** with a `# vX.Y.Z` comment, so it's fully cached (a tag pin
  re-resolves the remote every run).
- devkit-core uses a wide `uv_build` range (`>=0.9,<1`).
- **Renovate:**
  - template-core adds a github-actions `managerFilePatterns` for `template/.github/workflows/*.jinja`
    and a copier.yml constant manager;
  - the own-repo rule (`minimumReleaseAge:null`, `pinDigests:false`, group "own tools") goes in
    config-renovate `default.json5`;
  - rendered ignorePaths are precise globs (Renovate matches by substring).
- **Release classifier** (`spikes/s3/classify_release.py`): template-owned paths, then pin files,
  then shipped globs. pin-only auto-tags; shipped means a manual release; template-only or none
  refuses.

**The db and worker scaffold (S2):** the patterns in spikes.md S2 are binding:

- `MappedAsDataclass`;
- our own Alembic mako;
- env.py skips `procrastinate_*` and discovers adapters with pkgutil;
- a branch label and `--version-path`;
- Blueprints per module;
- task logic behind ports.

**Tiers (S8)**

- **single** changes one axis at a time;
- **all-but-one** gets the full lint;
- **pairwise** is a **covering array** (about 10 rows) in the fast tier only;
- **all**.

That's about 30 combinations, each **rendered once** (a session fixture), for an estimated **~28s**
fast suite. e2e: four parallel CI jobs (python app, python library, python+db, all-on).

**Machine:** the template and this repo need uv `>=0.13`; the host has it, through ansible-mac.

**Build deviations (step 2, the foundation; evidence first, DECISIONS D69–D81).** Where building
it showed the plan wrong or silent:

- **The dev image is the core's and stack-agnostic** (`.devcontainer/Dockerfile`, built from
  `.devcontainer/`): the interpreter is a `PYTHON_VERSION` build arg rendered into `compose.yaml`
  from the answers, not a COPY of `python/.python-version` (a core-only repo and template-core
  itself have none). The prod image is `python/Dockerfile`, built from `python/` (D73).
- **The core's hook tools live in the dev image** (gitleaks, typos, zizmor, actionlint,
  check-jsonschema at one annotated version each); the core hooks are `language: system` with no
  venv, so they run in a core-only repo too (D73, D74).
- **Make aggregates are `STACK_*`** (`STACK_LINT`, ...): make predefines `LINT`, and `LINT += x`
  made `lint` depend on itself (D75).
- **CI verbs keep plain names** in `python/stack.mk` (`smoke`, `test-on`, `build`, `api-check`,
  `docs-deploy`; `serve`, `module`, `deps`, `deps-sync` as lifecycle verbs): workflows-python calls
  them by name until the per-stack callers. The internal ones are `python-*` (D75).
- **`workflows_ref` is an exact tag** (`v3.1.0` now): v3 keeps v2's inputs and drops `cacheTo`,
  which the compose devcontainer needs (S1c) (D81); v3.1's `devcontainer-run` writes `.env` first
  (D85).
- **import-linter:** `--config` is deprecated (positional files), and the project's `.importlinter`
  must carry its own `[importlinter] root_package` and at least one contract; it seeds "modules never
  import the composition root" (D76).
- **No direct `mcp` dependency:** tool annotations are a dict, and `starlette` is an `mcp`-interface
  dependency (it only serves the `/mcp` route) (D77).
- **The service and its module's own ports:** domain < ports forbade `domain/service.py` importing
  its own `ports/`, so the service moved to a fourth layer, `application/` (Q28, D86): it
  implements `ports/inbound.py` over `ports/outbound.py`, and the db layer's repository port fits.
- **Seeds of an option turned on later** (`interfaces` + cli, `features` + data, `has_docs`) arrive
  only with `-d reseed=[python]`, like a stack's: seeds are written once (D71).
- **Library docs** are `python/zensical.toml` + `python/docs/`; root `docs/` is the project's prose.
- **`remove-stack`** also deletes what copier never rendered in the stack's directory (its lock).
- **compose variables are strict `:?` again** (D85): they had defaults while devcontainers/ci's
  `devcontainer build` read the config before any initializeCommand; workflows-python v3.1's
  `devcontainer-run` runs `python3 tools/dev.py env` first.
- **An example is turned off by `make example-off`** (D84), not a bare `make update -d
python_example=false`, which left the seeded `registry.py` importing hello.
- **An app's `.devcontainer/devcontainer-lock.json` is owned** (D83): `make up` wrote it untracked,
  so a fresh checkout was dirty and the stack commands refused.
- **`stacks: []`** (core only) renders and passes its lint: the mechanism is generic before db/web.

## 1. Shape

There is one template, `template-core`, with one `copier.yml`, one release stream and one answers file
per generated repo. A generated repo is **a core plus stacks**:

- **The core sits at the root:** devcontainer on Compose, make bridge, hooks, CI, rulesets, Renovate,
  Claude config, and `docs/` (committed), `logs/` and `data/` (local-only).
- **Each stack is a plain-named directory** (`python/`, `db/`, later `web/`, `infra/`, `ansible/`),
  switched on or off by a Jinja-rendered `_exclude`.
- **The template's tree mirrors the generated repo,** so a layer is one directory with an owner, and
  its declaration and questions live inside it.
- **Shared files compose natively:**
  - make: a wildcard `*/stack.mk`;
  - Compose: `include:`;
  - prek: workspace mode;
  - CI: one caller workflow and one ruleset per stack.
- **The repo describes itself** in validated frontmatter docs (`REPO.md`, `PURPOSE.md`, `MODULE.md`),
  and those docs drive enforcement: `MODULE.md` `depends_on` is the import contract.
- **Behaviour lives in a stdlib package,** `devkit-core` (`dk`).
- **Every pin has one home.** Every lifecycle has a target, a test, a docs row and a skill, all from
  `lifecycles.toml`.
- **Delivery (Q27):** the quickest path, released once as a **major**, with no intermediate v1.x
  releases.

## 2. Repositories

| Repo                  | Change                                                                                                                                                          |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **template-core**     | rename `template-python-app` (OD-1; keeps history and issues, and old URLs redirect). Released once as **v2.0.0**                                               |
| **devkit-core** (new) | `dk`: stdlib only, git tags only, a `v*` tag ruleset                                                                                                            |
| **workflows-python**  | **v3:** a `target` input instead of the hard-coded `make check`; exact `vX.Y.Z` tags; delete the floating `v1`/`v2`                                             |
| **config-renovate**   | own repos exempt from cooldown and grouped; `pinDigests:false` for own actions; presets manager off; owned files with pins in `ignorePaths` (rendered per repo) |

There is one downstream repo on the template stream (app-mr-potato-head, v1.1.4). It **regenerates** on
v2.0.0, and its project-owned work (`src/` engine, `docs/engine.md`, its skill) moves across by hand
(D67).

## 3. Ownership model (new: Fable 4/5/7, friction #2/#5 and the `[tool.*]` theme)

Every path in a generated repo has exactly one of four owners. A contract test enforces it, and the
owners are written into each `PURPOSE.md`.

| Owner       | Meaning                                                                  | On `copier update`                                                                                                                                      | Examples                                                                                                                                                     |
| ----------- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **owned**   | the template's; never edit                                               | replaced (3-way merge; edits conflict)                                                                                                                  | `make/bridge.mk`, `tools/dev.py`, Makefile, compose.yaml, CI callers, rulesets, base tool config, `.claude/skills/template-*`                                |
| **seeded**  | created by the template, then the project's                              | left alone; a deleted seeded file **does come back** (verified), so seeds are minimal and examples sit behind toggles                                   | README.md, AGENTS.md, REPO.md, `_typos.toml`, `project.mk`                                                                                                   |
| **example** | seeded behind a per-layer toggle (Q22)                                   | while on: as seeded. Turned off with `make example-off` (D84): removed once, never back. Move what you want out first; copier deletes it even if edited | `modules/hello/`, its tests (later `db_example`, `worker_example`)                                                                                           |
| **project** | reserved for the project; the template never writes here (contract test) | untouched                                                                                                                                               | `src/<pkg>/modules/<anything but hello/common>`, `docs/**` (outside `docs/template/`), `.claude/skills/<not template-*>`, `logs/**`, project config overlays |

- **Project config overlays** answer "projects can't tune `[tool.*]`" (friction #6/#7/#9/#12/#14):
  - The template owns the base (`python/ruff.base.toml`, …).
  - The project owns the overlay (`python/ruff.toml` with `extend = "ruff.base.toml"`) for per-file
    ignores, extra rules and so on.
  - The same for import contracts (§6) and typos.
  - Where a tool has no `extend` (pytest, deptry, pyrefly), the project-owned table is documented and
    the base stays in `pyproject.toml`. Spike S10 settles it tool by tool.
- **Skills are namespaced:** the template's are `template-<name>`. Every other skill directory is the
  project's, so there's no collision with the pilot's `game-templates`.

## 4. Layout

### Generated repo (python app + db)

```
REPO.md                      seeded; validated frontmatter + generated index (§5)
AGENTS.md CLAUDE.md README.md seeded; AGENTS.md says to navigate by REPO.md → PURPOSE.md → MODULE.md
.copier-answers.yml          one per repo
Makefile                     owned, no Jinja: include make/bridge.mk; include $(sort $(wildcard */stack.mk))
make/bridge.mk tools/dev.py  owned host bootstrap (the only copied behaviour)
compose.yaml                 owned: dev service (labels incl. CONFIG_HASH) + one include line per stack
.devcontainer/{devcontainer.json,Dockerfile}  owned; dockerComposeFile; initializeCommand: dev.py env
.pre-commit-config.yaml      owned core hooks (language: system); stacks add their own (prek workspace)
.github/workflows/{core.yml, python.yml}  .github/rulesets/{main.json, ci-python.json}  CODEOWNERS
docs/   PURPOSE.md (committed; project-owned except docs/template/)
logs/   PURPOSE.md (the only tracked file; agent session output)
data/   PURPOSE.md (the only tracked file; local datasets, exports, large fixtures)
python/ PURPOSE.md stack.mk pyproject.toml uv.lock .python-version ruff.base.toml ruff.toml .importlinter
        .pre-commit-config.yaml Dockerfile src/<pkg>/ tests/ scaffold/feature/
db/     PURPOSE.md stack.mk compose.yaml
```

### Python package (Q26)

```
src/<pkg>/
  main.py registry.py settings.py observability.py   composition root (fixed paths, documented)
  modules/
    common/  MODULE.md  domain/ ports/ adapters/     importable by every module; imports none
                                                     (Clock port + SystemClock live here)
    hello/   MODULE.md  module.py  domain/ ports/ application/ adapters/   example (python_example)
      domain/      models.py                         framework-free
      ports/       inbound.py (use cases) outbound.py (driven ports)
      application/ service.py (implements inbound over outbound)   framework-free (Q28)
      adapters/ rest.py mcp.py  [db.py tasks.py when db/worker]
  db/ (db stack): base.py engine.py migrations/
tests/modules/<m>/ … mirrors the package                (exists since D64)
```

### Template-core repo

```
copier.yml                 settings, full _exclude (copier's defaults are skipped with _subdirectory),
                           `_exclude: ["{% if 'db' not in stacks %}db{% endif %}", …]`,
                           then explicit `!include` per layer, core first
lifecycles.toml            the lifecycle table (§9)
template/                  mirrors the generated repo, plain dir names
  copier.core.yml
  python/ layer.toml copier.python.yml PURPOSE.md …
  db/     layer.toml copier.db.yml     PURPOSE.md …
tests/kit/  tests/layers/<layer>/  .claude/skills/
```

**`layer.toml`** holds only what can't be derived (Fable 5):

```toml
name = "db"; owner = "@Richard-Lynch"; requires = ["python"]
axes = { db_example = [true, false] }                 # values the tiers combine
shared = ["compose.yaml", ".devcontainer/Dockerfile", ".github/CODEOWNERS",
          "python/src/*/db/**", "python/pyproject.toml", "python/tests/conftest.py"]
root_owned = []                                        # layer-owned root files (ansible: devkit.toml)
```

Owned and seeded files come from a render plus the copier config. Targets come from `make -pn`. Pins
are checked generically: every `@sha256:` or `# renovate:` line must have a manager.

**Target naming:** aggregate and lifecycle verbs are unprefixed at the root (`setup check fix lint test
audit upgrade update module deps clean …`). Stack-internal targets are prefixed (`python-check`,
`db-migrate`).

## 5. Self-describing docs (Q23–Q25)

There are three doc types, each with a JSON Schema in devkit-core and checked by `dk docs check`, which
runs in `make lint` and so in CI.

- **`REPO.md`** (root, seeded):
  - Frontmatter: `name`, `summary`, `owner`, `stacks` (must equal the answers), `entrypoints` (e.g.
    `make`, `main.py`, `cli.py`).
  - Body: the repo's own prose, plus a **generated index** between markers: every directory with its
    `PURPOSE.md` summary, and every module with its `MODULE.md` summary and `depends_on`.
  - `make docs-index` rewrites the index; the check fails if it's stale.
- **`PURPOSE.md`** in every top-level non-dot directory, stack directories included (it doubles as the
  layer's human-readable declaration):
  - Frontmatter: `name`, `purpose`, `owner` (template|project), `committed` (bool), `contents`.
  - The check also verifies that a `committed: false` directory is gitignored except its `PURPOSE.md`.
- **`MODULE.md`** in every module:
  - Frontmatter: `name` (= the directory), `summary`, `owner`, `status` (example|active|deprecated),
    `depends_on` (modules; `common` is implicit), `interfaces` (rest|mcp|cli|worker, checked against
    what the adapters actually serve).
  - Body: the module's design and rules.
- **AGENTS.md** (seeded) explains the three docs, says to navigate REPO.md → PURPOSE.md → MODULE.md
  before reading code, and points to the `template-deps` skill.

## 6. Import rules and an easy `depends_on` (Q26 + the owner's ask)

**Rules.** These are enforced by import-linter in `make lint`, generated from the `MODULE.md` files by
`dk`, with a project-owned `.importlinter` for extra contracts:

1. **Module independence:** module X imports only `common` and its `depends_on`, never another
   module's internals.
2. **Layers within a module** (Q28): `domain < ports < application < adapters`. `domain` imports
   none of the others; `ports` may import `domain`; `application` (the use-case services) may
   import both; `adapters` may import all three.
3. **`common` stays generic:** it imports no other module.
4. **`domain` and `application` stay framework-free:** no FastAPI, FastMCP, SQLAlchemy or
   procrastinate.

Spike S11 decides between generating explicit contracts per module and import-linter's wildcards.
Either way, `MODULE.md` is the one source.

**`depends_on` is derived, never edited** (owner, 2026-11-29). `make deps-sync` is the only way the
value changes: it writes each module's `depends_on` from the code's real imports, so every new
module-to-module dependency shows up as a reviewed diff to `MODULE.md` in the PR.

| Need                    | Command                      | What it does                                                                                                                                                                                                                                                                                    |
| ----------------------- | ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| see the graph           | `make deps`                  | each module's declared and actual imports, and any differences                                                                                                                                                                                                                                  |
| update after any change | `make deps-sync [MODULE=]`   | rewrites `depends_on` from the imports and shows the diff (the only writer)                                                                                                                                                                                                                     |
| stale record            | prek hook + `make lint` (CI) | **fails loudly**: "MODULE.md is stale for `games` (imports `engine`, not declared): run `make deps-sync`"                                                                                                                                                                                       |
| forbidden import        | prek hook + `make lint` (CI) | rules that sync can't fix (a cycle, `common` importing a module, reaching into another module's internals, the domain/ports/application/adapters layering, a framework in `domain` or `application`) fail with the file, the line and the fix ("move it into `common`", "go through its ports") |

- **Docs:** AGENTS.md ("never edit `depends_on`; run `make deps-sync`"), the comment block of the
  `MODULE.md` template, and README row L11.
- **Skill:** `template-deps`, "Use when a commit or lint fails on module dependencies". It runs
  `make deps`, then `make deps-sync`, and explains any forbidden import.
- **Tests (fast suite):** sync is idempotent; the stale check fails with the fix; cycles and forbidden
  imports are caught; the hook runs offline.

## 7. Layers in this lift

- **core:**
  - devcontainer on Compose with a per-checkout `COMPOSE_PROJECT_NAME` written by `dev.py env`
    (`<name>-<sha256(path)[:8]>`). This fixes the reproduced isolation bug.
  - **Staleness guard (Fable 1):** `.env` also carries a `CONFIG_HASH` of `.devcontainer/**` and
    `compose.yaml`, applied as a container label. `dev.py run` rebuilds when the label differs, so
    `make` from the host after an update or an added stack runs in the right image.
  - the bridge's `HOST_TARGETS +=` hook;
  - prek workspace (the shims drop `--config`);
  - gitleaks (#18), typos, actionlint, zizmor, hadolint, check-jsonschema;
  - CODEOWNERS (#19);
  - `docs/` (committed), `logs/` and `data/` (gitignored except `PURPOSE.md`);
  - `REPO.md`/`PURPOSE.md` and `dk docs check`;
  - `make clean` = `compose down -v --rmi local` plus the label sweep;
  - `dev.py mcp` (absorbs `mcp_stdio.py`);
  - failures in `make` print the tool's summary (friction #18).
- **python:**
  - **Questions:** `kind: app|library`; app `interfaces` = `rest`, `mcp` (on by default), `cli`,
    `worker`; `python_example` (default true). The old `features` question is replaced:
    http → an httpx client helper in `common/adapters` (always with apps), cli → the interface,
    data → an optional feature kept.
  - **Package:** the hex layout and the docs of §5/§6, async use-case ports (OD-4), and `make module`
    scaffolding the new shape with a `MODULE.md`.
  - **Config:** the owned base plus project overlays (§3).
  - **Friction fixes:**
    - drop `model_validator` from `classmethod-decorators` (#7);
    - seed `_typos.toml` with pydantic-core identifiers (#13);
    - Hypothesis profiles plus `--hypothesis-profile` docs (#14);
    - document the TYPE_CHECKING, `Field(default=…)`, static-generics and pyrefly-limit patterns
      (#8/#9/#11/#16) in `docs/template/python.md`.
- **db (#15):**
  - Postgres 18 trixie by digest (majors held), SQLAlchemy 2.1 async + psycopg 3 + Alembic.
  - Migrations in `src/<pkg>/db/migrations`.
  - Targets: `db-migrate`, `db-revision MSG=`, `db-downgrade`, `db-reset`, and `db-check` (part of
    `check`).
  - Per-worker template databases with savepoint rollback per test.
  - The scaffold gets a `db` option (repository port, `adapters/db.py`, an in-memory fake);
    `db_example`.
- **workers (#16):** procrastinate. `worker` requires `db` (a validator, OD-5). `worker.py`,
  per-module `adapters/tasks.py`, a `<pkg>-worker` script, `make worker`, a smoke ping job,
  `worker_example`.

- **web (#34):** React + TypeScript + Vite in `web/` (D133–D137; design: [web.md](web.md)): pnpm and
  node in the core dev image, Vite as compose's `web` service proxying `/api` and `/mcp` to the python
  app, owned tsconfig/ESLint/Vite bases with seeded overlays, hex modules (domain < ports < adapters,
  ui on the ports) from `web/scaffold/feature/` that `make module` renders beside python's half, an
  owned `src/common/`, CI through `workflows-web`. web-next (#39) is deferred.

### 7b. Ansible as a layer (AC9; design only, not built)

```
ansible/ PURPOSE.md layer.toml copier.ansible.yml stack.mk .pre-commit-config.yaml roles/ playbooks/
devkit.toml                  root, layer-owned (layer.toml root_owned)
.devcontainer/Dockerfile     + block: uv tool install ansible-devkit@<tag> (renovate-annotated)
.github/workflows/ansible.yml → workflows-ansible@vX.Y.Z   .github/rulesets/ci-ansible.json
CODEOWNERS                   + ansible/ line
```

There's no Compose service and no edit to the core: the contract tests are proof that this works. It
also needs a `workflows-ansible` (or ansible-devkit's callers) when it's built.

## 8. Behaviour and pins

- **devkit-core (`dk`, #25):**
  - Stdlib only. Subcommands: `help`, `repo check|apply`, `docs check|index`,
    `module new|deps|depend|sync`, `python smoke|api-check|release`, `lifecycle`.
  - It orchestrates the project venv where it needs one (`uv run --directory python …` for griffe and
    copier).
  - Installed in the dev image through a Renovate-annotated ARG. It reads `.copier-answers.yml`.
  - The schemas ship inside it.
  - `repo apply` runs on the host through `uvx --from git+…devkit-core@<pin> dk repo apply`, so the
    admin token never enters the container (OD-9).
  - Its CI renders template-core's matrix, because it reads the answers schema.
- **One home per pin:**

| Pin                                 | Home in template-core                              | Repos receive via                |
| ----------------------------------- | -------------------------------------------------- | -------------------------------- |
| devkit-core                         | dev Dockerfile ARG + `# renovate:`                 | copier PR                        |
| workflows-*                         | constants (tag and commit, D223) + custom manager    | copier PR                        |
| config-renovate                     | `renovate_ref` constant; preset `#vX.Y.Z`          | copier PR                        |
| images, tool ARGs, devcontainer CLI | Dockerfile / dev.py + managers                     | copier PR                        |
| template version                    | `_commit`                                          | Renovate copier manager (proven) |
| app deps                            | `uv.lock`                                          | Renovate (7-day cooldown)        |

- **The chain:**
  1. A tool tags `vX.Y.Z`.
  2. template-core's Renovate opens a grouped PR.
  3. The single, pairwise and all tiers run.
  4. It automerges on green.
  5. template-core is tagged: manually at first. Auto-release only when the diff since the last tag is
     pin lines only, and only once steps 1–4 are proven.
  6. Every repo gets a copier PR, and its own CI gates it.

- **The release-trigger rule: no update cycles** (OD-10). Once tool repos are generated from
  template-core, a loop is possible: template-core releases → devkit-core takes the copier PR and
  releases → template-core bumps the pin and releases → and round again. The rule: **a repo releases
  only when what its consumers receive changes.**
  - Tool repos release on changes to their shipped surface only (package source, workflow files).
    Merging a template update changes only their own dev setup, so it never triggers a release.
  - template-core auto-releases only on tool-pin bumps.

  Template updates flow into tool repos and stop there; tool releases flow into template-core and then
  out to the repos. The graph is acyclic by construction. Each release job classifies the diff since
  its last tag and refuses to tag a template-update-only change (tested).

## 9. Lifecycles: `lifecycles.toml` (one source; the README rows and skills are cross-checked)

| L   | What                                     | Target (new *)                                                                                | Verifies at the end                                                                 | Skill                                                 |
| --- | ---------------------------------------- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- | ----------------------------------------------------- |
| L1  | create a repo                            | `uvx copier copy gh:…/template-core` (the one accepted raw command, OD-8) + `make bootstrap`* | repo-check clean, first CI green                                                    | `new-repo` (cc-marketplace)                           |
| L2  | add a module                             | `make module NAME= [DESCRIPTION=] [DB=]`                                                      | MODULE.md valid, registered, check green                                            | `template-module`                                     |
| L3  | add a stack                              | `make add-stack STACK=`* (refuses a dirty tree) → the next host `make` rebuilds (guard)       | new dir; others byte-identical except shared and `.copier-answers.yml`; check green | `template-stack`                                      |
| L4  | take a template release                  | Renovate copier PR / `make update` / `make drift`                                             | `_commit` = the tag; no conflicts; check green                                      | `template-update`                                     |
| L5  | release a tool → downstream              | `make release VERSION=`* in each tool repo                                                    | PRs in core then the pilot, green                                                   | `release` (in each tool repo)                         |
| L6  | add or change a layer                    | layer dir + `layer.toml` (scaffold deferred until web)                                        | contract tests pass                                                                 | `layer` (core)                                        |
| L7  | change the module template               | `make dogfood`                                                                                | hello = the rendered scaffold                                                       | `module-template` (core)                              |
| L8  | release template-core                    | `make release VERSION=`* (main, clean, green; a removed owned file means a major)             | the tag; pilot PRs                                                                  | `release` (core)                                      |
| L9  | remove a module / stack / example; clean | `make module-remove NAME=`_, `make remove-stack STACK=`_, `make example-off`, `make clean`    | check green; `assert_cleaned`                                                       | `template-module`, `template-stack`, `template-clean` |
| L10 | retire template-python-app               | the rename + a checklist (one downstream repo)                                                | the pilot regenerated                                                               | —                                                     |
| L11 | maintain module dependencies             | `make deps-sync` (the only writer), `make deps` (§6)                                          | the graph matches the code; lint green                                              | `template-deps`                                       |
| L12 | keep the docs valid                      | `make docs-index`; `dk docs check` in lint                                                    | schemas valid, index fresh                                                          | `template-docs`                                       |

**Skills** wrap targets and never re-implement them (the marketplace frontmatter; allowed-tools
`Bash(make <t>:*)`). **`tests/test_lifecycles.py`** cross-checks the table with `make help`, the test
ids, the README rows (generated by `make dogfood`) and the skill files, in both directions.

## 10. Testing (single → all-but-one → pairwise → all; layer-owned tests; a shared kit)

**Tiers.** These are generated from each `layer.toml` (`requires` and `axes`), so a new layer joins
automatically:

| Tier        | What                                                                 | Fast (render, lint_jinja, contract) | Full project lint | e2e (gate, audit, smoke, clean) |
| ----------- | -------------------------------------------------------------------- | ----------------------------------- | ----------------- | ------------------------------- |
| single      | each layer alone (+ requires) × its axes                             | all                                 | all               | python app; python library      |
| all-but-one | everything except one layer or flag (catches today's `*-bare` class) | all                                 | —                 | —                               |
| pairwise    | every pair of layers and flags in all four states                    | all                                 | —                 | python + db                     |
| all         | everything on                                                        | yes                                 | yes               | yes, its own CI job             |

Spike S8 measures the fast-tier cost; pairwise skips the full project lint.

**Layer contract tests** run for every layer automatically:

- ownership (§3): each owned or seeded file exists if and only if its layer is on; the template never
  writes to a project path;
- no path outside the layer's directory or its `shared` list changes;
- targets resolve (`make -n check`);
- there's a CODEOWNERS line and a valid PURPOSE.md;
- every pin has a manager;
- skills name real targets;
- **add and remove:** render without the layer, commit, `make add-stack` through the host bridge, and
  assert the diff and that the rebuild happened; then `remove-stack` and assert it's gone.

**Layer-owned tests** live in `tests/layers/<layer>/` (db: migrations round-trip and `db-check` fails
on drift; worker: a job round-trips; python: the module rules of §6).

**The test kit** (`tests/kit/`, with its own near-miss tests):

- **Render:** `render`, `update`, `commit`.
- **Files:** `assert_exists`/`absent`, `assert_text`, `assert_line`, `assert_toml|yaml|json`,
  `assert_changed_only`.
- **Gate:** `make`, `assert_targets`, `assert_lint_clean`, `assert_format_clean`, `assert_no_diff`,
  `assert_warning_free`, `assert_git_clean`.
- **Copier:** `assert_answers`, `assert_one_answers_file`, `assert_no_conflicts`.
- **Docs:** `assert_frontmatter(path, schema)`.
- **Docker:** `assert_cleaned`, `devcontainer`.
- **Regression tests from the friction log:** quoted `ARGS` through the bridge (#17); an example turned
  off never returns (#2).

## 11. Delivery: quickest path, one major (Q27)

No intermediate releases. Work happens on the renamed repo's `main` behind a `v2` branch and lands as
**v2.0.0**. The order is chosen so each step unblocks the next and the riskiest unknowns go first.

1. **Spikes**, run in parallel (throwaway):
   - **S1:** Compose devcontainer: devcontainers/ci image cache, VS Code with the `.env` project name,
     the CONFIG_HASH rebuild.
   - **S2:** pyrefly strict with SQLAlchemy `Mapped` and procrastinate.
   - **S3:** Renovate: `.yml.jinja` matching, `minimumReleaseAge:null` in packageRules, the copier.yml
     manager, the app installed on template-core.
   - **S5:** `dk repo apply` through uvx on the host.
   - **S6:** add-stack through the host with the guard.
   - **S8:** fast-tier timing.
   - **S9:** an example toggle turned off stays off across later releases.
   - **S10:** config overlays tool by tool.
   - **S11:** import-linter generated from MODULE.md vs wildcards.
2. **The foundation, in one branch:**
   - the rename; the test kit (refactor the existing tests onto it);
   - the layout move (plain dirs, `_exclude`, `layer.toml`, `!include`);
   - the ownership model plus its contract tests;
   - Compose devcontainer + guard + clean;
   - prek workspace, CODEOWNERS, gitleaks, `docs/`, `logs/` and `data/`;
   - hex layout + `common` + async ports;
   - REPO/PURPOSE/MODULE docs + `dk docs`;
   - import rules + the `depends_on` tooling;
   - the friction fixes;
   - the tiers.
3. **devkit-core:** start it in parallel with step 2, since the step-2 tools land in it rather than
   in `tools/`. Plus workflows-python v3 and the config-renovate changes.
4. **db + workers** layers.
5. **web layer** (React + TypeScript + Vite, `workflows-web`), needed for app-generic-mcp (OD-2).
6. **Lifecycles and skills complete,** plus `new-repo` in cc-marketplace (#24).
7. **Release v2.0.0.** Regenerate the pilot and run L1–L12 live, including AC8's tool-release chain.
   Owner sign-off makes it **stable** (OD-2).

### Progress (2026-11-29)

> Current status (2026-12-13): v2 is shipped at v2.0.5. This is the v2 plan; the v3 design is [entities.md](https://github.com/Richard-Lynch/template-core/blob/v3/docs/design/template-core/entities.md) on the `v3` branch. The notes below are the step-2 record.

- **Step 2, the foundation: built** on `feat/v2-foundation` (PR #31): the rename; layers, `_exclude`,
  `layer.toml`, `!include`; the ownership model and its contracts; compose devcontainer + guard +
  clean; prek workspace, CODEOWNERS, gitleaks, `docs/`, `logs/`, `data/`; hex + `common` + async
  ports; REPO/PURPOSE/MODULE docs (schemas in `tests/kit/schemas/`); import rules + `make deps` /
  `deps-sync` (`tools/deps.py`); the friction fixes; the test kit and the generated tiers.
- **TODO, later steps** (deliberately not in step 2):
  - **done in this PR (step 13):** dk v0.1.0 wired in (D82): help, docs check/index, deps, module,
    smoke, api-check, release facts, and repo check/apply on the host at the dev image's pin;
  - **done (#25, D94):** `dk stack add|remove` (dk v0.3.0), so `tools/stack.py` left the template;
  - **done (PR #31 review, D85):** dk v0.1.1 passes the app's `interfaces` (`python/scaffold/app.yml`
    is gone), reads `python/CHANGELOG.md` (the changelog is back in the stack), and accepts answers
    without `package_name` (asked only with the python stack);
  - **done:** dk v0.2.0's `dk module remove`, behind `make example-off` (D84) and `make module-remove` (L9a);
  - **done (#24, D95, D96):** `lifecycles.toml`, `tests/test_lifecycles.py`, the `template-*` skills, `make bootstrap`, `make release` (§9);
  - the db and worker layers (step 4), web (step 5);
  - **done (#35, D92):** per-stack CI callers and rulesets (`core.yml` + `main.json`,
    `python.yml` + `ci-python.json`) on workflows-python v3.2's `target`, `audit` and `image`;
  - **done: workflows-python v3.1.0** (`workflows_ref`, and template-core's own CI): `devcontainer-run`
    writes `.env` before devcontainers/ci, so compose's guards are strict again (D85);
  - config-renovate's `project.json5` `ignorePaths` are root-anchored (`[D]ockerfile`,
    `.devcontainer/**`, `.github/workflows/**`, `[.]pre-commit-config.yaml`): with the v2 layout the
    owned files also include `python/Dockerfile`, `python/.pre-commit-config.yaml`, `compose.yaml`
    and the `*.base.*` configs (never `python/pyproject.toml` or `uv.lock`, which Renovate owns),
    and an app's `.devcontainer/devcontainer-lock.json` (template-core's Renovate bumps it, D83),
    so render each repo's `ignorePaths` from its owned files (the contract tests' ownership list)
    instead of a fixed preset list (S3); **done (#35, D93)**;
  - **done (#35, D92):** a history scan for gitleaks in CI (`make check-core`; the hook scans what
    is being committed);
  - the `new-repo` plugin (cc-marketplace, #24).

### Remaining work, by issue, highest priority first (2026-11-30)

The issues were triaged on 2026-11-30, and epic #12 tracks this list as a checklist.

1. **#33 hook bridge bug:** worktree commits skip every hook, and `commit -a` fails on index.lock.
   It is a silent local-gate failure that a downstream repo (app-any-deck) is hitting, so it is
   fixed on the v1 line as **v1.2.3**, the one exception to Q27, then merged into v2.
2. **PR #31, the foundation:** includes Q28's `application/` layer. It closes #18 (gitleaks hooks)
   and #19 (CODEOWNERS).
3. **#15 db layer,** with #23's pytest markers merged into it.
4. **#16 workers.**
5. **#25 `dk stack`:** done (D94): `tools/stack.py` moved into devkit-core v0.3.0.
6. **#35 per-stack CI callers, rulesets and Renovate `ignorePaths`.**
7. **#34 web layer** (`web/` + workflows-web).
8. **#24 lifecycles L1–L12:** `lifecycles.toml`, a skill each, and `new-repo`.
9. **#27 history scan:** gitleaks over the full history. The `disclose` scan stays backlog.
10. **#36 release v2.0.0:** regenerate the pilot and run L1–L12 live (AC8).
11. **#37 adopt app-generic-mcp:** then stable (OD-2).
12. **workflows-python#13:** delete the floating tags once every caller pins an exact tag.

- **After stable:** #20 (SECURITY.md and a license), #22 (a decision log).
- **Backlog:** #26 (`conform`, reassess against `dk repo check`), #21 (release automation, reassess
  against `dk release`), #17 (GHCR images), #2 (ty, watch).
- **Closed in triage:** #28 (tracked in ansible-mac#77), #23 (merged into #15).

## 12. Risks

- **Compose project-name discipline:** every entry point runs `initializeCommand`, so python3 is needed
  on the host and runner (S1).
- **Compose plus an image cache in CI** (S1).
- **Removing a stack or turning off an example deletes edited files:** a dirty-tree guard plus docs.
- **Fleet-wide PRs on every tool patch:** grouped, automerged, CI-gated.
- **Matrix growth:** generated tiers; e2e only on the representative combinations plus "all" (S8).
- **Async ports and strict typing** (S2).
- **One big branch (Q27):** mitigated by the spikes first and keeping the full gate green throughout.

## Open decisions for the owner

- **OD-1: decided, yes.** Rename `template-python-app` → `template-core`.
- **OD-2: decided.** Stable = everything in this plan is done, **app-generic-mcp is adopted** onto
  template-core, and **app-mr-potato-head is fully updated and in sync**. Consequence: the **web
  stack** (app-generic-mcp's React `web/`) is in scope before stable, built as a layer (`web/` +
  workflows-web) after db/workers.
- **OD-3: decided, yes.** Compose devcontainer in every repo: consistency is the point.
- **OD-4: decided, yes.** Async use-case ports for every app.
- **OD-5: decided, yes, documented.** `worker` requires `db` because the queue (procrastinate) is
  Postgres-backed. Enforced by a validator, explained in the python layer's PURPOSE.md and AGENTS.md.
- **OD-6: decided, yes.** Exact tags plus Renovate PRs; no floating majors. Since D223 a caller names
  that tag's commit, with the tag as its comment.
- **OD-7: decided, yes.** `devkit-core` / `dk` (confirm `dk` is free on PATH in the build).
- **OD-8: decided, yes.** `uvx copier copy` is the one raw command in L1, inside the `new-repo` skill.
- **OD-9: decided, yes.** `repo apply` stays on the host.
- **OD-10: decided, yes.** Tool repos are hand-rolled for now but copy template-core's structure (bridge,
  hooks, rulesets, docs conventions), so adopting the template later is a regenerate. Adopt once
  template-core is stable. Update cycles are prevented by the release-trigger rule (§8).
- **OD-11: decided, yes.** `features` is replaced by `interfaces`, plus the httpx helper in `common`;
  `data` (DuckDB/Polars) stays an optional feature. Also added: a gitignored `data/` directory in the
  core.
