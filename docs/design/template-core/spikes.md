# Spike results

Each spike proved or disproved its question by experiment. Reference code from a spike is kept under
`spikes/<id>/`. It is evidence, not production code: excluded from lint and never shipped.

## S2: pyrefly strict with SQLAlchemy, psycopg, Alembic, procrastinate. **GO**

**Result.** The template's strict gate passes with **no suppressions and no changes to the ruff,
pyrefly or pytest config**:
- `ruff check`, `ruff format --check`;
- pyrefly: 0 errors;
- pytest with `filterwarnings=error`, against a real Postgres 18.

The full `db-check` flow also passes: upgrade heads, `alembic check` clean, down to base, up again. A
real `<pkg>-worker` ran a deferred job to `succeeded`. Versions (cooldown 2026-11-22): sqlalchemy 2.1.9,
psycopg 3.3.9, alembic 1.20.1, procrastinate 3.12.0, pyrefly 1.5.0, ruff 0.17.6.

**pyrefly typing.**
- Precise for `Mapped` attributes, `select()` results, `session.get`, and procrastinate task arguments
  (wrong or missing arguments to `defer_async` are errors).
- A plain `DeclarativeBase` misses constructor errors (its `__init__` takes `**kw: Any`).
  **`MappedAsDataclass` catches them**, so the scaffold uses it.

**Scaffold patterns (must follow):**
- **Base:** `class Base(MappedAsDataclass, DeclarativeBase)` with `metadata: ClassVar[MetaData]` (naming
  convention) and `type_annotation_map: ClassVar[...] = {datetime: DateTime(timezone=True)}`
  (otherwise timestamps lose their time zone). `init=False` on the primary key and on server-default
  columns.
- **Async context managers:** return `AsyncGenerator[T]`, not `AsyncIterator` (pyrefly flags it as
  deprecated).
- **Alembic:**
  - `[tool.alembic]` in pyproject, so there's no alembic.ini. `version_locations` = ours plus
    `procrastinate.contrib.alembic:versions`.
  - post_write_hooks run ruff **format, then check --fix**.
  - Ship our own `script.py.mako` (PEP 604, `collections.abc`, a docstring ending with a period). The
    generated revisions are then lint-clean, so no ignore for `versions/` is needed.
  - `env.py` discovers `<pkg>.modules.*.adapters.db` with `pkgutil`, so there are no side-effect
    imports and no suppressions.
  - `env.py` `include_name` **must skip `procrastinate_*`**. Otherwise the first autogenerate drops the
    queue's tables.
  - `__init__.py` in `migrations/` and `versions/` (INP001).
  - The first revision gets `--head base --branch-label <pkg>`. `db-revision` always passes
    `--version-path` (required with two version locations).
- **Mapping to the domain:** `Model.model_validate(row, from_attributes=True)`, with frozen pydantic
  models. Async `Protocol` ports go in `ports/outbound.py`. The SQL repository takes an
  `async_sessionmaker` plus a `transaction()` helper.
- **Workers:**
  - Tasks go on a per-module `procrastinate.Blueprint()` in `adapters/tasks.py`.
  - `worker.py` calls `app.add_tasks_from(bp, namespace="<module>")`.
  - Task logic is a plain function that takes the port, so it can be tested with a fake.
  - The queue is a port (`…Queue`), with an adapter that calls `defer_async`.
  - Settings derive the libpq URL for `PsycopgConnector` (`os.environ` is banned).
- **Tests:** `@pytest.mark.anyio` (no pytest-asyncio). Unit tests run tasks with procrastinate's
  `InMemoryConnector`.

**Still open (cover in the build):**
- One engine for the worker's whole life: a lifespan or a lazy singleton. The spike built one per job.
- xdist with per-worker template databases and savepoint rollback per test (the spike used drop and
  create per test).
- coverage and deptry (DEP002 for psycopg).
- A scaffold test that pins the `ClassVar` workaround for pyrefly's `dataclass_transform`.

Reference: `spikes/s2/` (pyproject, db/base, engine, migrations env and mako, a notes module, worker,
settings, tests).

## S3: Renovate behaviours. **GO** (Renovate 44.257.5, local lookup runs)

1. **Workflow pins in template sources:** NO-GO by default (nothing under `template/.github/workflows/`
   is extracted). **GO with one line** in template-core's renovate config:
   `"github-actions": { managerFilePatterns: ["/(^|/)template/\\.github/workflows/[^/]+\\.jinja$/"] }`.
   Match `.jinja$`, not `.yml.jinja`, because conditional names end in `{% endif %}.jinja`. Templated
   `uses:` lines produce a harmless junk dependency.
2. **`minimumReleaseAge: null` in packageRules overrides the top-level 7 days:** verified. The pending
   state clears.
3. **Copier.yml constant manager:** GO.
   - Shape: `default: "v3.0.0" # renovate: datasource=github-tags depName=Richard-Lynch/workflows-python`.
   - Manager: regex, `managerFilePatterns: ["/(^|/)copier\\.ya?ml$/"]`, matchString
     `default: "?(?<currentValue>[^"\s]+)"?\s+# renovate: datasource=(?<datasource>\S+) depName=(?<depName>\S+)`.
4. **Dockerfile ARG for devkit-core:** GO with the existing config-renovate ARG manager.
   - The own-repo rule `{ matchPackageNames: ["/^Richard-Lynch\\//"], minimumReleaseAge: null,
     pinDigests: false, groupName: "own tools", schedule: ["at any time"] }` groups the bumps. Majors
     split into `major-own-tools`.
   - Put the rule in config-renovate `default.json5`.
5. **The app on the template repo** is installed and working. There were zero PRs because of the
   preset-name bug (fixed in #5), then the Monday schedule and the cooldown. The workflows-python
   digest-pin update may be held indefinitely (no timestamp); `pinDigests:false` for own repos removes
   it.
6. **Release-trigger classifier:** GO. `spikes/s3/classify_release.py` (stdlib) plus rules JSON.
   - Order: template-owned path → pin file whose every changed line matches the pin regex → shipped
     glob → other.
   - Verdicts: pin-bump-only (auto-tag), shipped-surface (manual release), template-update-only or
     none (refuse).
   - 8 toy cases, all correct.
   - Generate the rules from the per-layer owned-file list. Template-owned paths are checked before
     shipped globs: a tool repo's own `ci.yml` is template-owned, while `.github/workflows/**` is
     workflows-python's shipped surface.

**Gotcha:** Renovate's `ignorePaths` matches by **substring** (`Dockerfile` also hits
`sub/Dockerfile`), so the rendered ignorePaths must be precise globs.

## S5: `dk` from a git tag via uvx on the host. **GO**

- **Works with no transitive installs:** 0.74s cold, about 0.2s warm.
- **Build-backend range:** give devkit-core a wide `uv_build` range (`>=0.9,<1`). Otherwise a host uv
  outside the range downloads `uv_build` from PyPI.
- **Host uv was behind:** the host had uv 0.12.3, but the template requires `>=0.13`. Resolved: the
  host now meets it (https://github.com/Richard-Lynch/template-core/issues/132).
- **A tag pin re-resolves the remote on every run** (it sees force-moved tags; it fails offline unless
  `--offline`). **A SHA pin is fully cached.** So pin `dk` as `@<sha>  # vX.Y.Z` and let Renovate's
  git-refs digest management bump it.
- Pass `--python 3.14` for determinism.
- **Public repo:** no credentials needed. A private repo would put a git credential on the host.

## S10: config overlays per tool. **GO** (the plan's assumptions corrected)

| Tool | Owned base | Project overlay | Notes |
|---|---|---|---|
| ruff | `python/ruff.base.toml` | `python/ruff.toml` (`extend = "ruff.base.toml"`) | Verified. An overlay `select`, `per-file-ignores` or nested `banned-api` **replaces** the base's, so a contract test bans those keys in the overlay (use `extend-per-file-ignores` / `extend-select`). A `ruff.toml` beats `[tool.ruff]` in the same directory. |
| pyrefly | `python/pyrefly.base.toml` | `python/pyrefly.toml` (`extends = …`) | Verified: **`extends` exists.** `[errors]` merges key by key; top-level lists are replaced; `[[sub-config]]` for per-path tuning. |
| pytest | `python/pytest.toml` (addopts, strict, filterwarnings=error) | `tests/conftest.py` `pytest_configure` (markers, filterwarnings via `addinivalue_line`) | Verified. `pytest.toml` beats pyproject. Template fixtures go in an owned `python/conftest.py` or plugin. |
| coverage | `python/.coveragerc.toml` | none; the floor is the `coverage_floor` answer | first file found wins |
| deptry | none | `[tool.deptry]` in pyproject, **seeded** (deptry reads deps from the same file) | a contract test checks `known_first_party` |
| typos | `typos.base.toml` (passed with `--config` in the hook) | `_typos.toml` (seeded) | Verified merge. A nested `_typos.toml` replaces its parent for that subtree. |
| import-linter | `python/importlinter.base.ini` | `python/.importlinter` | Verified: `lint-imports base.ini .importlinter` runs both |

So pyproject `[tool.*]` shrinks to `uv`, `uv.build-backend`, `inline-snapshot` and the seeded
`deptry`.

## S11: import rules from MODULE.md. **GO, as a hybrid**

- **import-linter wildcards work for:**
  - `layers` with `containers = pkg.modules.*` (domain < ports < adapters);
  - `forbidden` frameworks in `pkg.modules.*.domain`;
  - `acyclic_siblings` across modules;
  - `broken_contract_guidance` text.
- **They can't express:** module independence that excludes `common` and allows `depends_on` edges,
  and "only via ports". Those would need per-module generated contracts.
- **Decision:** a **static owned `importlinter.base.ini`** for the layers, framework-free domain and
  acyclic modules, plus **`dk deps`** for:
  - sync (the only writer of `depends_on`, idempotent, preserves the body and other keys);
  - the stale check;
  - cross-module "via ports";
  - the `common` rule.

  Both report file:line and the fix. There are no generated contracts.
- **Speed (1,396 files, 41 modules):** `dk deps --check` 0.27s; `lint-imports` 0.28s cold and 0.12s
  warm. Fine for a prek hook.
- **Frontmatter:** `---` YAML restricted to a **flat subset** (`key: scalar` or `key: [a, b]`, one per
  line). dk parses it in about 30 stdlib lines; JSON Schema 2020-12 ships in dk (names
  `^[a-z][a-z0-9_]*$` to avoid YAML coercion); CI cross-checks with check-jsonschema. Chosen over TOML
  `+++` frontmatter, which GitHub doesn't render.

Reference code:
- `spikes/s11/deps.py` (the deps-sync/check prototype);
- `spikes/s11/module.schema.json`;
- `spikes/s11/importlinter.base.ini`;
- `spikes/s10/*` (the overlay samples).

## S1 + S6: Compose devcontainer, isolation, rebuild guard, CI, VS Code. **GO** (with corrections)

**S1a, isolation: GO.** Two checkouts with the same basename got separate projects
(`spkapp-cbb97827` and `spkapp-f4c2d61a`), each with its own containers, venv and pgdata volumes,
network and image. `db` resolves and is reachable after `service_healthy`, and `127.0.0.1::8000`
gets a random host port. First up took 22s, a second checkout 4s, dev-only 2s.

```yaml
# compose.yaml (root, owned)
name: ${COMPOSE_PROJECT_NAME:?run python3 tools/dev.py env}
include: [db/services.yaml]               # one Jinja line per stack
services:
  dev:
    build: {context: ., dockerfile: .devcontainer/Dockerfile}
    command: ["sleep", "infinity"]
    labels: {config_hash: "${CONFIG_HASH:?run python3 tools/dev.py env}"}
    volumes: ["${DEV_WORKSPACE:?…}:${DEV_WORKSPACE}", "venv:/opt/venv"]
    depends_on: {db: {condition: service_healthy}}   # Jinja per stack, HERE (not in the stack file)
    ports: ["127.0.0.1::8000"]
volumes: {venv: {}}
```

devcontainer.json:

```json
{"dockerComposeFile": ["../compose.yaml"], "service": "dev", "workspaceFolder": "${localWorkspaceFolder}",
 "initializeCommand": "python3 tools/dev.py env", "shutdownAction": "stopCompose"}
```

**Corrections to the plan:**
- **`depends_on` can't live in a stack's file.** An included file can't extend `dev`, so it's Jinja in
  the root compose next to the include line.
- **Stack compose files must not be named `compose.yaml`:** compose auto-discovers them when run from
  inside the stack directory. Use `<stack>/services.yaml`.
- **`DEV_WORKSPACE` must equal `${localWorkspaceFolder}` byte for byte:** macOS `/tmp` is a symlink to
  `/private/tmp`, so don't resolve symlinks.
- **`CONFIG_HASH` must also cover `*/services.yaml`,** or a Postgres digest bump isn't detected as
  stale.

**S1b, staleness guard: GO, moved.**
- Plain `devcontainer up` silently reuses a stale container.
- `docker compose up -d --build` loses the CLI's labels, so `devcontainer exec` breaks, and only
  `--remove-existing-container` fixes it. **Dev is only ever started through `devcontainer up`.**
- The verified design: the guard runs in **`dev.py env` (`initializeCommand`)**. When the running
  container's `config_hash` differs from a fresh hash, or the `devcontainer.local_folder` label is
  missing, it runs `docker compose down --remove-orphans` (volumes kept). Any plain `devcontainer up`
  then rebuilds: from the CLI, VS Code and devcontainers/ci alike.
- `--remove-orphans` also clears a removed stack's container. Adding a service took 8s, with data kept.
- `dev.py run` = `env` + `devcontainer up` + `exec`.

**S1c, devcontainers/ci with Compose: PARTIAL** (from source, not run in CI).
- `devcontainer build --image-name` and `--cache-from` work: inline cache through a compose override.
- `--cache-to`, `--push`, `--platform` and `--output` are rejected for compose. **The action's
  `cacheTo` breaks compose configs.**
- Plan: `imageName: ghcr.io/<repo>/dev`, `push: filter` on main, no `cacheTo`, so the inline cache
  goes through the registry. Cold-runner cache hits are unproven; pilot it.
- Fallback: prebuild with `docker/build-push-action` (gha cache), tag it as the compose service
  `image:`, then `devcontainers/ci runCmd`.

**S1d, VS Code and the project name: GO.**
- The CLI and the extension run `initializeCommand` before compose.
- The project name resolves in this order: env `COMPOSE_PROJECT_NAME` → `.env` in the workspace
  folder → compose `name:` → directory name. It's passed as `--project-name` to every compose call.
- Keep `name: ${COMPOSE_PROJECT_NAME:?…}` so bare `docker compose` and `make clean` target the right
  project. Caveat: an exported `COMPOSE_PROJECT_NAME` wins over `.env`.

**S6, adding a stack through the host: GO.** dev-only, then add `db/` + the include + `depends_on`
(simulating copier update). The guard said stale, and db came up healthy with dev reaching it in
**12s** (initdb included).

Reference: `spikes/s1/` (`dev.py` with env/guard/ensure, compose, the db stack file, devcontainer.json,
Dockerfile).

## S9: examples stay off; seeds that don't resurrect. **GO, two plan changes**

Toy template, copier 9.19.1, releases v1→v2→v3. Harness: `spikes/s9/s9.py`.

1. **The example is OWNED while its toggle is on** (not seeded). As seeded, a deleted `hello` comes back
   and template changes never reach it.
2. **Seeded files are written only on copy or an explicit reseed.**
   - `_exclude` sees `_copier_operation` (a contextvar, `update` in all three internal renders).
   - Excluding every seed on update breaks adding a stack.
   - Reading the previous answers needs `--trust`, which D23 forbids.
   - So: a hidden question `reseed` (`type: yaml`, `default: []`, `when: false`, never stored).
     `make add-stack L` passes `-d reseed=[L]`.

```yaml
_exclude:
  - "{% if 'db' not in stacks %}db{% endif %}"
  - "{% if not python_example %}python/src/{{ package_name }}/modules/hello{% endif %}"
  - "{% if _copier_operation == 'update' and 'core' not in reseed %}/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'db' not in reseed %}/db/README.md{% endif %}"
_skip_if_exists: [/README.md, /python/README.md, /db/README.md]   # seeds only, never the example
```

**Anchor every pattern with `/`:** both lists use gitignore matching, so an unanchored `README.md` hits
every README. **Today's `_skip_if_exists: README.md` has this bug.**

| Case | Recommended behaviour |
|---|---|
| (a) example turned off | removed; never returns; answers keep `false` |
| (b) example deleted, toggle on | stays deleted (copier re-deletes removed owned files) |
| (c) example edited, then turned off | deleted silently, so the docs say "move it out first" |
| (c2) example edited, toggle on | 3-way merged with template changes; conflict markers if the same lines change |
| (d) moved to another module, then off | the moved code is untouched |
| (e) add the db stack | the db seeds arrive **only with `reseed=[db]`**, so `make add-stack` is the only path (contract test) |
| (f) seeded README deleted | stays deleted; `-d reseed=[core]` restores it and keeps edited seeds |
| (g) owned file deleted | stays deleted |

## S8: fast-tier cost. **Measured**

| Measure | Time |
|---|---|
| render (devcontainer, in-process) | 0.23–0.40s |
| render (host, uvx CLI) | 1.2–1.45s |
| rendered `make lint` | 1.0–1.5s |
| `lint_jinja` (once, whole template) | 0.07–0.5s |
| today's fast suite (132 tests) | 38s serial, **11s at 8 workers** (about 3.5×); about 78 renders, one per test |

**Combinations.** 11 binary factors with requires (worker→db→python app, web→rest), giving 268 valid
configurations.

| Tier | Combinations |
|---|---|
| single | 12 (one axis at a time) |
| all-but-one | 11 |
| pairwise | a **covering array of 10** (vs 52 at one per pair-state) |
| all | 1 |
| union | **about 30** |

**Cut (decided):**
- Fast tier (render + contract): every combination.
- **Full project lint:** single, all-but-one (that's where the `*-bare` bugs show) and all.
- Pairwise: fast tier only.
- **Render each combination once,** with a session-scoped fixture.
- Estimate: **about 28s** (40s at most) at 8 workers.
- e2e: four parallel CI jobs: python app (all interfaces), python library, python+db, all-on.
  Optionally all 10 covering-array rows nightly.
