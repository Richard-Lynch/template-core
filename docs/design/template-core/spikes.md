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
