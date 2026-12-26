# Progress: step 2 (the foundation) and step 13 (devkit-core)

This is the v2 record. Current status (2026-12-13): v2 is shipped at v2.0.5; v3 is in design on the `v3` branch (see [entities.md](https://github.com/Richard-Lynch/template-core/blob/v3/docs/design/template-core/entities.md)).

PR #31 (`feat/v2-foundation`). Gate: `make check` 413 passed, 2 skipped (65s, 125s on a loaded
machine); `make e2e` 4 passed; CI (check, audit, e2e) green. Decisions: DECISIONS.md D69–D82.
Deviations in detail: plan.md §0 "Build deviations"; TODOs: plan.md §11 "Progress".



## #74 `make worker-ping` readiness (`fix/worker-ping-readiness`)

- The ping deferred its job straight away under one 30s `asyncio.timeout`: a worker still waiting
  for `make setup`, or restarted by watchfiles, made it time out as a `CancelledError`.
- Now each step has its own explicit deadline and message: the queue's tables
  (`check_connection`), then a live worker (a `procrastinate_workers` heartbeat within 30s), then
  the job itself. Only then is ping deferred; a missing step prints `ping: <what is missing>`.
## #70 the `cli` module kind (D131; `feat/cli-kind` on `feat/module-cli`, worktree `~/code/template-core-clikind`)

- `python/scaffold/cli/`: domain (`RunReport`), `ports/inbound.py`, `application/service.py`
  (Clock), `adapters/cli.py` (`run --dry-run`), `module.py`, MODULE.md (`interfaces: [cli]`) and
  tests (fakes, conftest, test_service, test_cli). Validators: `kind == 'app'` (first), `'cli' in
  interfaces`; `serve` and `version` reserved (the app's own commands).
- Module contract: with `cli`, `cli` comes first and `router`/`mcp` are `| None = None`; main.py
  and test_app.py skip `None` (only in cli apps). Apps without cli are unchanged.
- tests/test_cli_kind.py; L2 lists it; the e2e makes `probe_ops` and runs `e2e-app probe_ops run`.

## #69 feature modules get a cli adapter (D130; `feat/module-cli`, worktree `~/code/template-core-modcli`)

- With `cli` in `interfaces` the feature kind renders `adapters/cli.py` (`build_cli(use_cases)`, a
  `typer.Typer(no_args_is_help=True)`) and `tests/modules/<name>/test_cli.py` (CliRunner, the fakes).
- The owned `module.py` contract gains `cli: typer.Typer` (with `cli`); the seeded `cli.py` mounts
  `registry.build_modules()` as `<app> <module> <command>` (`mount`); the seeded `test_cli.py`
  checks it; `.importlinter` forbids modules importing `cli`.
- hello (dogfood, `ALL_INTERFACES` now has cli) has `<app> hello echo --text …`; the e2e runs it.
- Existing apps with cli: CHANGELOG says what to copy (cli.py is a seed, never overwritten).
- Next: #70, the `cli` kind (`feat/cli-kind`).

## #42 module kinds (D120; `feat/module-kinds`)

- `python/scaffold/module` -> `python/scaffold/feature` (the default kind), with a `# summary:` line,
  a `stacks` question, `db`'s validator (needs the db stack) and `worker` (needs DB=1; #16 adds its files).
- `make module NAME= [KIND=] [STACK=] [DB=1] [WORKER=1]` -> `dk module new --kind ...` (dk v0.4.0);
  `make module` alone lists the kinds; the bridge forwards KIND and WORKER.
- MODULE.md gets `scaffold: python/<kind>@<_commit>` from dk; test_module checks it and the refusals.
- The integration kind (#43, PR #56) rebases onto this.
## #35: per-stack CI callers, rulesets and Renovate ignorePaths (D92, D93; `feat/per-stack-ci`)

- **Callers:** `core.yml` (`make check-core`: core prek hooks with `--skip` of each stack's prek
  project, `dk docs check`, `gitleaks git` over the full history; `fetch-depth: 0`, no audit job,
  owns the image cache) and `python.yml` (`make python-check`, `make python-audit`, `image: false`,
  plus smoke / test-on). `ci.yml` is gone. Needs **workflows-python v3.2.0** (PR #14: `audit`,
  `image` inputs); `workflows_ref` is bumped to it.
- **Rulesets:** `main.json` is static (branch rules + `core / make check-core`);
  `ci-python.json` holds the python job's checks, rendered only with the stack (python
  `layer.toml` `root_owned`). **dk side (dk-lead):** `repo apply` must delete a live ruleset no
  file declares, or `remove-stack` leaves `ci-python` required. Not yet released.
- **ignorePaths:** rendered in `renovate.json5` per stack/option, one precise `[x]path` per owned
  file a manager reads; `test_renovate_ignores_exactly_the_owned_files_it_could_update` derives
  the list from the ownership model. config-renovate `project.json5`'s fixed list stays only for
  v1 repos (a repo's own list replaces it).
- **#27:** history scanned once with gitleaks 8.30.1 (template-core, devkit-core,
  workflows-python, config-renovate, all refs): no leaks. template-core's own `make lint` runs the
  history scan too.
- **Other stacks:** db (`db-layer`) and web (`workflows-web`) follow the same shape: `<stack>-check`
  in `STACK_CHECK`, a caller, a `ci-<stack>.json`, their owned pinned files in `ignorePaths`.

## #25 `dk stack` (D94)

- devkit-core v0.3.0's `dk stack add|remove` backs `make add-stack`/`remove-stack`; `tools/stack.py`
  is gone from the template and this repo (and from dogfood's shared list).
- It updates at the current template version (`--vcs-ref=:current:`, like `example-off`), then sets
  REPO.md's `stacks` and rewrites its index: the add/remove test now runs `dk docs check` after each.
- v0.3.0 also retries `dk python smoke`'s MCP probe (devkit-core#5, the flake below).

## Review fixes (Fable's review of PR #31; D83–D85)

- **`make example-off`** (python apps; D84): `copier update --vcs-ref :current: -d
  python_example=false` (copier refuses a dirty tree), `dk module remove hello`, then `make check`.
  The update test now runs the project's own `make check` after the toggle. `make update` runs
  `dk docs index` before the gate.
- **The devcontainer lock is owned** (D83): `.devcontainer/devcontainer-lock.json` renders for
  python apps; the e2e asserts `devcontainer up` adds nothing but `python/uv.lock`; template-core's
  `renovate.json5` bumps it (a regex manager; contract-tested).
- **Pins:** dk v0.2.0 (2907537; v0.1.1 fixed the gaps below, v0.2.0 adds `dk module remove`),
  workflows-python v3.1.0. The gap workarounds are gone; compose's guards are strict again.
- **`make module-remove NAME=x [ARGS=--keep-code]`** (L9a): `dk module remove`.
- **Config, not flags:** pytest's `-p no:cacheprovider` is in `pytest.toml` / `[tool.pytest]`
  (not the image's `PYTEST_ADDOPTS`); `uv audit`'s opt-in is `[tool.uv] preview-features`.
- **FastMCP** gets `version=__version__` (the e2e checks `serverInfo`); README: reseed for options
  turned on later, and `gh:` sources for `make update`.

## Step 13: devkit-core `dk` v0.2.0 (29075375ae3803733185975ac602c394b9990a28; was v0.1.0 fe27dc2)

- **Installed in the dev image** (`.devcontainer/Dockerfile`):
  `uv tool install "git+https://github.com/Richard-Lynch/devkit-core@${DEVKIT_CORE_REF}"`, with
  `# renovate: datasource=git-tags depName=Richard-Lynch/devkit-core packageName=https://github.com/Richard-Lynch/devkit-core version=v0.2.0`
  above `ARG DEVKIT_CORE_REF=<sha>`.
  - **git-tags, not git-refs:** git-tags bumps the tag and its commit together; git-refs only
    follows one ref's commit.
  - config-renovate's ARG manager matches only `ARG *_VERSION=`, so template-core's
    `renovate.json5` has its own regex manager for the `*_REF` digest. The pins contract test
    names a manager for it.
- **The make targets now call dk:**

  | Target                                      | Now runs                                                            |
  | ------------------------------------------- | ------------------------------------------------------------------- |
  | `help`                                      | `dk help`                                                           |
  | `lint`                                      | `dk docs check`, after the prek hooks                               |
  | `docs-index` (new)                          | `dk docs index`                                                     |
  | `deps`, `deps-sync`, the `module-deps` hook | `dk deps show`, `dk deps sync [--module M]`, `dk deps check`        |
  | `module`                                    | `dk module new`, then `dk docs index` (the new module's index line) |
  | `smoke`                                     | `dk python smoke`                                                   |
  | `api-check`                                 | `dk python api-check`                                               |

- **Host targets** (OD-9): `repo-check` and `repo-apply` run `python3 tools/dev.py dk repo …`, which
  runs `uvx --from git+…@<sha> --python 3.14 dk`. The SHA is read from the Dockerfile ARG, so the pin
  has one home. Verified from the host: `make repo-check` printed "matches .github/".
- **Removed:**
  - `tools/repo.py`, `tools/deps.py`, `tools/make_help.py`;
  - `python/tools/{module,smoke,api_check,release}.py`;
  - their tests, and the local doc schemas (the kit now reads `dk docs schema`).
- **Still copied into a repo:** `make/bridge.mk` and `tools/dev.py` (`tools/stack.py` went with
  #25, D94).
- **Docs:** every rendered combination passes `dk docs check` (a contract test). REPO.md renders
  dk's exact index, and values containing `: ` are quoted.

### dk gaps found wiring v0.1.0 (all fixed in v0.1.1; the workarounds are gone)

1. **`dk module new` passed no `interfaces`.** Now it passes the app's answer (`cli` included);
   `python/scaffold/app.yml` and `_external_data` are gone.
2. **`dk python release notes` read the root `CHANGELOG.md`.** Now `python/CHANGELOG.md` first: a
   library's changelog is a python seed in `python/` again (no `root_owned` changelog).
3. **dk refused answers without `package_name`.** Now `package_name` is asked only with python.
4. **`dk help` printed a fixed variable list.** Now derived from the recipes.

## Deviations from the plan

- **The dev image is stack-agnostic.**
  - It is built from `.devcontainer/`, with the interpreter taken from a `PYTHON_VERSION` build
    arg that `compose.yaml` renders from the answers.
  - The core's hook tools (gitleaks, typos, zizmor, actionlint, check-jsonschema, hadolint, prek,
    copier, dk) are baked into it.
  - The prod image is `python/Dockerfile`, built from `python/`.
- **compose variables are strict `:?` again** (workflows-python v3.1.0's `devcontainer-run` writes
  `.env` first; they had defaults before it).
- **The make aggregates are `STACK_*`:** make predefines `LINT`.
- **The verbs CI calls keep plain names** (`smoke`, `test-on`, `build`, `api-check`,
  `docs-deploy`). The stack-internal targets are `python-*`.
- **`workflows_ref` is `v3.1.0`,** the exact tag, with the copier-constant Renovate manager.
- **import-linter:**
  - its config files are positional arguments (`--config` is deprecated);
  - `.importlinter` needs its own `[importlinter] root_package`;
  - it seeds one real contract (modules never import the composition root).
- **No direct `mcp` dependency:** tool annotations are a dict, and `starlette` comes with the `mcp`
  interface only.
- **An option turned on later needs a reseed:** turning on `cli`, `data` or `has_docs` brings its
  seeded files only with `make update ARGS="-d reseed=[python]"` (README). Seeds are written once.
- **Library docs** are `python/zensical.toml` + `python/docs/`. The root `docs/` is the project's
  prose.
- **`remove-stack`** also deletes what copier never rendered in the stack's directory (its lock).
- **`stacks: []` (core only)** renders and passes `make lint`: the layer mechanism is generic before
  db and web.
- **`features` defaults to `[]`,** and an app must serve rest or mcp (a validator).
- **gitleaks scans what is being committed** (`--pre-commit --staged`). A history scan in CI is a
  TODO.

## workflows-python v3.1.0 (taken)

`devcontainer-run` runs `python3 tools/dev.py env` before devcontainers/ci, so compose's guards are
strict again; `build.yml` releases a library from the v2 layout through dk (`python/CHANGELOG.md`,
`python/pyproject.toml`'s version, `python/dist/`).

## Open TODOs

- **devkit-core:**
- **config-renovate:** render each repo's `ignorePaths` from its owned files. The v2 owned set adds
  `python/Dockerfile`, `python/.pre-commit-config.yaml`, `compose.yaml`, the `*.base.*` configs and
  an app's `.devcontainer/devcontainer-lock.json`;
  never ignore `python/pyproject.toml` or `uv.lock`, which Renovate owns.
- **The plan's later steps:**
  - `lifecycles.toml`, `tests/test_lifecycles.py` and the `template-*` skills (§9);
  - the db and worker layers (step 4), web (step 5);
  - per-stack CI callers and rulesets on workflows-python's `target`;
  - a gitleaks history scan in CI;
  - the `new-repo` plugin (#24).
- **Speed:** the fast suite is near or over the ~60s goal on a busy machine. The update tests
  (about 30s of copier updates) are the first place to trim.

## Q28: modules have an application layer (D86; done, verified by `make check`)

- `domain < ports < application < adapters`. The scaffold's service moved to
  `application/service.py`; it subclasses the inbound use-case `Protocol` (so it imports its own
  `ports/`), and `domain/` keeps only the models. `make dogfood` regenerated hello.
- `importlinter.base.ini`: `(application)` is an optional layer (`common` has none; import-linter
  fails a container missing a required layer), and the framework-free contract covers
  `*.application`. dk v0.2.0's `dk deps` already ranks the layer.
- Docs: the scaffold's MODULE.md, the generated AGENTS.md, `docs/template/python.md`, the prek hook
  name, README G6, plan §4/§6/§11, spec Q28.
- Tests: `test_module` checks a new module's four layers and that a framework or an adapter import
  in `application/` breaks both contracts (near misses); `test_template` expects
  `hello/application/service.py`.
- Not done (optional in the original proposal): a `forbidden` contract stopping adapters importing
  `application`.

## Status (2026-11-30, finishing agent)

`make check` (419 passed) and `make e2e` (4 passed) green and warning-free; the review fixes and
Q28 are committed and pushed. Fixed on the way: the e2e's serverInfo check (the `.mcp.json` stdio
proxy reports its own) moved into the project's `test_app.py` over `/mcp`.

- **Flake seen (devkit-core):** `dk python smoke`'s MCP probe got empty stdout from `docker exec`
  (exit 0, no request reached the server) three times on a heavily loaded host, right after a fresh
  prod build; it passed on every retry later. A retry (or `docker exec` output check) in dk's
  `probe_mcp` would harden it.

## Merged main's #33 fix (v1.2.3, D87) (2026-11-30)

The hooks bridge into the committing checkout (cwd) with v2's workspace-mode prek, and
`tools/dev.py` forwards `GIT_ENV` as `--remote-env`. `test_tools`' hook tests read the template's
files; the renamed e2e test uses `python/` paths. CHANGELOG.md has an Unreleased v2.0.0 stub.
`make check`, `make e2e` and PR CI green (merge 32bb3ae).

## #24 lifecycles (lifecycle-lead, 2026-12-01; branch feat/lifecycles, worktree ~/code/template-core-lifecycles)

- **Built:** `lifecycles.toml` (core + template-core rows) and `template/python/lifecycles.toml`;
  `tools/lifecycles.py` (rows, generated docs) wired into `make dogfood`; README's lifecycles table and
  the generated `docs/template/lifecycles.md`; `tests/test_lifecycles.py`; skills
  (`template/.claude/skills/template-{stack,update,clean,docs,module,deps}`,
  `.claude/skills/template-{layer,dogfood,release}`); `make bootstrap` (L1, `tools/dev.py
  bootstrap`) with unit tests and the e2e workspaces bootstrapping `--local`; `make release` (L8,
  `tools/release.py`, `tests/test_release.py`); `make drift` and `make deps-sync` tests. D95, D96.
- **For a new layer (db, worker, web):** add `template/<layer>/lifecycles.toml` rows (variants of a
  core lifecycle take the next free letter, e.g. `L9e` for `db_example` off), its skills under
  `template/.claude/skills/template-*/` (list them in `layer.toml` `shared`, `_exclude` them when the
  layer is off), `make dogfood`, `make check`.
- **Elsewhere:** the `new-repo` plugin (cc-marketplace PR); L5's `make release` + skill in each tool
  repo (devkit-core: dk-lead; workflows-python, config-renovate: open).
- **Next:** run every lifecycle for real on a throwaway render (drift), `make e2e`, PR.

## Step 4a: the db layer (#15, branch `feat/db-layer`, worktree `~/code/template-core-db`)

Design (DECISIONS D88+; a restart resumes from the checklist below):

- **`db` is a stack** (`stacks` choice, `template/db/`): `layer.toml` (requires nothing; no axes of
  its own: the stack flag is the tiers' factor), `PURPOSE.md`, `services.yaml` (Postgres
  `18-trixie` by digest, healthcheck, the `pgdata` volume that `make clean`'s `down --volumes`
  removes), `.env.example` (what the app reads: `DATABASE_URL`). No questions, so no
  `copier.db.yml`. The root `compose.yaml` includes `db/services.yaml` and gives `dev` its
  `depends_on` (healthy) and `DATABASE_URL`.
- **Python integration** (python app + db; files in `python/`, the db layer's `shared`):
  - `pyproject.toml`: `sqlalchemy[asyncio]`, `psycopg[binary]`, `alembic`; `[tool.alembic]` (S2;
    no alembic.ini); deptry DEP002 psycopg.
  - `modules/common/adapters/db.py` (seeded with common; a db seed inside python's seeded
    `common`, re-included by `!` when `db` is reseeded): `Base` (MappedAsDataclass), the
    `DATABASE_URL` settings, engine, session factory, `transaction()`.
  - `src/<pkg>/migrations/` (owned: env.py, script.py.mako); `versions/` holds the project's
    revisions on branch `<pkg>`, and the example's on its own branch `hello`.
  - `python/conftest.py` (owned): per-xdist-worker test databases migrated with alembic, a
    savepoint-rolled-back session factory per test. `tests/test_migrations.py` (owned): upgrade,
    `alembic check`, downgrade to base, upgrade (this is "db-check": part of `make test`).
  - pytest markers `slow` and `integration` in the owned `pytest.toml` (#23).
  - `python/stack.mk`: `db-migrate` (also in `make setup`), `db-revision MSG=`, `db-downgrade
    [REV=]`, `db-reset`; `make module` passes `--db`; `example-off` downgrades hello's branch first.
- **Scaffold `db` option** (dk's `--db`): a driven repository port in `ports/outbound.py`, its
  SQLAlchemy adapter `adapters/db.py`, the service records through it, an in-memory fake, an
  integration test. hello is generated from it with its `db` tags passed through as
  `'db' in stacks` (tools/dogfood.py): **the db example is hello's repository**, behind
  `python_example`, removed by `make example-off`; its migration is an owned example file.

Done (D106–D108): layer files + compose; python integration; scaffold `db` + dogfood; contracts
(re-included seeds, compose pins, services-only stacks have no CI caller) and tiers; add/remove db
test; the e2e app has the db stack (`make module` with a repository, `db-revision`, `db-downgrade
REV=`, `db-migrate`, example-off's `hello@base`); docs. Rebased on #35 (per-stack CI): db adds
`[d]b/services.yaml` to the rendered `ignorePaths`.

Gate: `make check` green (522 tests); `make e2e`: `test_app`, `test_library`, the rebuild test
pass. `test_host_commits_and_worktrees_run_their_own_checkouts_hooks` fails locally on unmodified
main too (prek sees the wrong index for `commit -a` from a worktree checkout); CI decides.
PR #53. Round 2 (team-lead): rebased on #51 (`dk stack`; tools/stack.py gone, so D97 "stack.py keeps
REPO.md true" is dropped and db's D rows are D106–D108); `make module ... DB=1` asks for a repository
(#42; dk-lead adds the `stacks` validator with the scaffold rename); `live` marker + `make test-live`
+ owned `tests/live.py` (D109); db alone has its own e2e (`test_db_alone`) and tier test.
`remove-stack db` leaves db's two seeds in `common` (asked dk-lead for `dk stack remove` to delete
them). Lifecycle rows wait for #24 (asked lifecycle-lead for L13, migrations).
Next: #16 workers on `feat/worker-layer` in this worktree after the merge.

## #43: the python `integration` module kind (D116) (2026-12-01)

- `template/python/scaffold/integration/` (a sibling of `scaffold/module/`, which #42 renames to
  `feature/`): `copier.yml` (D64's dialect, `# summary:` after the header, `kind == 'app'`
  validated, `name` reserves `common` and `outbound`), the module (`domain/models.py`,
  `ports/outbound.py`, `adapters/http.py`, `settings.py`, `MODULE.md`; no `module.py`) and its tests
  (`fakes.py`, `contract.py`, `test_contract.py`, `test_http.py`, `test_live.py`).
- Owned, app-only: `src/<pkg>/outbound/{__init__,errors,http}.py` (`make_client` moved here from
  `common/adapters/http.py`, its test into `tests/test_outbound.py`), `tests/outbound.py`
  (`ContractSuite`). Live tests use #53's mechanism (D109): `test_live.py` is marked `live` and
  calls `tests/live.py` `require_env`; `make test-live` runs it.
- Tests: `tests/test_integration.py` (renders an app, then the kind with copier as dk passes it,
  `tests.kit.render.add_module`; files, no registration, lint and format clean for short and long
  names, the validators, the summary line, the marker); `test_e2e.py::test_app` adds `probe_api` and
  runs the whole gate (pyrefly, the contract suite on both implementations, 100% coverage) and
  `make test-live` (a visible skip naming `E2E_APP_PROBE_API_API_KEY`).
- Waits on: devkit-core v0.4.0 (`dk module new --kind`, `scaffold:` in MODULE.md's schema) and
  #42 (`make module KIND=`). The docs already say `make module KIND=integration`.

### Proposed dk check: every outbound adapter runs its contract suite

Cross-file, so not ast-grep; it belongs with `dk deps check` (same AST walk, the `module-deps`
hook, `make lint`). For each module M (a directory with MODULE.md under `src/<pkg>/modules/`):

1. **Ports:** the top-level classes in `modules/M/ports/outbound.py` with `Protocol` (or
   `typing.Protocol`) among their bases.
2. **Implementations:** the classes in `src/<pkg>/modules/M/adapters/*.py` and
   `tests/modules/M/fakes.py` with a base bound by `from <pkg>.modules.M.ports.outbound import P
   [as Q]` to one of those ports. Only declared implementations count (the port is a base, as D86's
   services do); a structural one is invisible.
3. **Suites:** the classes in `tests/modules/M/contract.py` with a base bound by `from
   tests.outbound import ContractSuite`.
4. **Runs:** a class in `tests/modules/M/test_*.py` runs implementation C when a base is bound by
   `from tests.modules.M.contract import S` to a suite and its body assigns `implementation = C`,
   with C bound by an import of C from the file that defines it. (At run time `ContractSuite`
   asserts the `port` fixture returns an instance of `implementation`, so the name can't lie.)
5. **Fail**, per implementation with no run: `<file>:<line>: <C> implements <M>'s <P> but no test
   runs its contract suite: add a class to tests/modules/M/test_contract.py that subclasses the
   suite in tests/modules/M/contract.py, with implementation = <C> and a port fixture`. And per
   module with implementations but no suite: `tests/modules/M/contract.py: no ContractSuite
   subclass for <P>`.

A module with no declared implementation (hello, a feature without `db`) passes untouched. The db
layer's repository adapters come under it once they subclass their port (then they get a suite).

## #59 + #62: devcontainer git and delete-only pushes (hooks-fix, 2026-12-01; branch `fix/hooks-59-62`, worktree `~/code/template-core-hooksfix`)

- #59 (D127): compose `environment` sets `gc.worktreePruneExpire=never` for the dev service (both
  compose files); e2e: the worktree test ages the worktree's record and runs `git gc` in the main
  checkout's devcontainer, and the worktree must still be listed on the host.
- #62 (D128): `pre-push` exits 0 for a delete-only push without bridging; mixed pushes bridge with
  the refs on stdin. Unit tests in `tests/test_tools.py`.

## Step 4b: workers (#16, branch `feat/worker-layer`, worktree `~/code/template-core-db`)

Design (D110–D113; dk-lead takes D114+):
- `worker` is an app `interfaces` choice; a validator requires `'db' in stacks` (OD-5; procrastinate
  is Postgres-backed). Deps: procrastinate; alembic gains `procrastinate.contrib.alembic:versions`.
- Owned `src/<pkg>/worker.py`: the procrastinate App on `DATABASE_URL`, every module's
  `adapters/tasks.py` blueprint discovered with pkgutil (no registry markers), a `ping` task;
  script `<project>-worker`. A compose `worker` service (dev image, venv shared, `UV_NO_SYNC`,
  restarts until `make setup` has run, reloads on changes with watchfiles).
- Scaffold `worker` option (needs `db`): an outbound queue port `EchoJobs`, its procrastinate adapter
  and Blueprint task (`archive`: records through the repository), fakes + tests. hello gets it via
  dogfood passthrough (`worker` → `'worker' in interfaces`).
- `make module WORKER=1` waits for dk v0.4.0 (`--worker`); `make worker-ping` defers the ping job.

Done (D110–D112): the interface + validator, worker.py, the compose worker, scaffold `worker` + hello's
job, migrations round trip on own branches, `db-reset` by schema, the e2e app has `worker`
(`make worker-ping` against the compose worker). `make check` 674 passed; `make e2e` 6/6.
Rebased on #66 (dk v0.4.0, `scaffold/feature`): `make module ... DB=1 WORKER=1` is wired (the e2e
makes such a module); L2 lists the e2e. Next: dk v0.5.0 (stack remove deletes db's seeds) flips
the add/remove-db test.

## #40 friction loop (lifecycle-lead, 2026-12-01; branch feat/friction on feat/lifecycles, worktree ~/code/template-core-friction)

- Built: `make template-why`, `make friction` (bridge, host), the `template-friction` skill, AGENTS.md section, L14/L15 rows (with `ask`), `make friction-triage` + `tools/triage.py`, release comments on fixed friction, the label and issue form, `template-triage` skill. D129.
- dk v0.5.1 (71a8a9f; v0.5.0's friction leaked a token in origin's URL) pinned: L14's template-why and friction dry-run tests (tests/test_friction.py); `make release` → `dk release tag` with `.github/release-rules.json` (tools/release.py gone). #72 pinned v0.5.0; #58 bumps it.

## #41 fleet lifecycles (lifecycle-lead, 2026-12-01; branch feat/fleet on feat/friction, worktree ~/code/template-core-fleet)

- `fleet.toml` (the fleet's repos + F1–F9 rows), read by tools/lifecycles.py; `tools/fleet.py` (`make fleet-status`, `fleet-pins`, `fleet-clean`), `make regenerate` (F4) in generated repos, `fleet-*` skills. D132.
- fleet-clean is conservative (team-lead review): merged only by a merged PR at the tip, a merge commit, or patch-equivalence (a commit-less branch never); a worktree only if clean, untouched for `--hours` (24), no process cwd in it, no running devcontainer; containers only stopped orphans. Live run: nothing removable, three things left alone with reasons.
- Live `make fleet-pins`: devkit-core and app-any-deck still call `@v2` (F6 work, workflows-python#13).
- L5/F1: workflows-python#17 and config-renovate#12 run the pinned `dk release tag`.
## #34 web layer (web-lead; branch feat/web-layer, worktree ~/code/template-core-web, PR #65)

- 2026-12-01: the web stack built (React + TS + Vite), PR #65 opened, then parked for the owner's
  layout review (draft); web-next (#39) built on feat/web-next-layer, then deferred (left as is).
- 2026-12-03, owner's decisions (docs/design/template-core/web.md): hex web modules in #34
  (`web/scaffold/feature/`, domain < ports < adapters, ui on the ports, fakes in `test/`, an owned
  `src/common/`, eslint-plugin-boundaries in `eslint.base.js`, glob discovery); a full `pnpm audit`
  with a dated ignore list; `require_serial` ESLint hook, xdist capped at 8; `STACK_PREK` /
  `web-check` per #35. D133–D137 (D122–D126 renumbered).
- `make module` renders web's half through devkit-core v0.6.0 (74dc969, pinned here): full-stack
  kinds, web kinds, web-only repos, `module remove` of the web dir. tests/test_web_module.py and
  the e2e `test_web` run it. `make check` (966) and `make e2e` (6) green.
