# Changelog

The template's releases: `v*` tags on main. Generated repos move to one with
`make update VERSION=vX.Y.Z`. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org). Releases before v1.2.3 are described by their tags' commits.

## [Unreleased]

## [2.0.5] - 2026-12-05

Take it with `make update VERSION=v2.0.5` (Renovate opens the PR), then `make setup` once: the
worker now waits for the marker `make setup` writes, so until then it does not start.

### Fixed

- **The compose worker could stay down after `make setup`** (#76): it started as soon as its
  console script appeared, which uv writes partway through `uv sync`, so it could crash on a
  package not yet installed, and watchfiles never restarts a child that exits by itself.
  `make setup` now marks the end of the sync (`/opt/venv/.synced`) and the worker waits for it.

## [2.0.4] - 2026-12-05

Take it with `make update VERSION=v2.0.4` (Renovate opens the PR).

### Fixed

- **`make api-check` failed in every repo whose last release tag has its package under
  `python/src`** (devkit-core v0.7.1): griffe resolved the search path against the tag's root, so
  dk v0.7.0 raised ModuleNotFoundError. Found by agent-sessions.

## [2.0.3] - 2026-12-05

Take it with `make update VERSION=v2.0.3` (Renovate opens the PR). Take it before Renovate's next
devkit-core bump: from v0.7.0 dk installs only from `python/`, which this release's Dockerfile and
`tools/dev.py` name.

### Changed

- **devkit-core v0.7.0, installed from `#subdirectory=python`** (D140): devkit-core moved onto
  template-core v2, so its package lives in `python/`. The dev image and `tools/dev.py dk` install
  it from there.

### Fixed

- **A library's `release.yml` never published** (#98): `build.yml` uploaded only `notes`, so
  `testpypi` failed with "Artifact not found for name: dist". workflows-python v3.2.1 uploads the
  built sdist and wheel as `dist`; `workflows_ref` moves to it. A new test reads `build.yml` at
  the pinned tag and fails if it does not upload every artifact `release.yml` downloads.
- **`make smoke` for an app with the db stack** (#80, devkit-core v0.6.2): the prod container joins
  this checkout's compose network with the devcontainer's `DATABASE_URL`, so an app that opens its
  pool at startup gets healthy.
- **`make web-audit` failed on two new advisories** (GHSA-w3gc-668g-rf8f, cross-spawn, Windows
  only; GHSA-3924-r96c-gp9w, minimatch, low): both fixes are still inside the cooldown, so both are
  accepted until 2026-12-08 with the two before them (the dated ignore list).

## [2.0.2] - 2026-12-04

The last of #36's live run, and the first tool release through the whole chain (AC8). Take it
with `make update VERSION=v2.0.2` (Renovate opens the PR).

### Changed

- **devkit-core v0.6.1** (#92, Renovate): `make add-stack` and `make remove-stack` end by naming
  the next steps: commit the lockfile the first `make check` writes, and `make repo-apply` (after
  merging an add; from the PR's branch for a remove).
- **A template update that changes `.github/rulesets/` needs `make repo-apply` before its PR can
  merge** (L4, F3, F4; the `template-update` skill): GitHub keeps requiring the old checks until
  then. Found regenerating app-any-deck across the major (#36).

### Fixed

- **`make web-audit` failed on a new cross-spawn advisory** (GHSA-m6qr-m48x-3xhh, Windows only,
  fixed by the cross-spawn 7.1.0 still inside the cooldown): accepted beside GHSA-ghv9-86vm-4v8m
  until 2026-12-08 (D135's dated ignore list).

## [2.0.1] - 2026-12-04

Found by running every lifecycle live on a generated repo (#36). Take it with
`make update VERSION=v2.0.1`.

### Fixed

- **A repo without the python app could not build its devcontainer in CI** (D139): a library,
  core-only or web-only repo has no devcontainer feature, and GitHub's runners refuse the
  featureless build ("additional privileges requested: --allow=fs.read=..."). Every repo now has
  the docker-outside-of-docker feature, its `devcontainer-lock.json` and the direct docker socket.

### Changed

- **Stack rulesets follow add-stack and remove-stack** (L3, L9b; the `template-stack` skill): after
  `make remove-stack`, run `make repo-apply` from the PR's branch, or the PR waits on the removed
  stack's required checks; after merging `make add-stack`, `make repo-apply` makes its ruleset live.
  `make add-stack STACK=web` leaves `web/pnpm-lock.yaml` to commit after the first `make check`.

## [2.0.0] - 2026-12-03

The template-core v2 lift (epic #12): one breaking major after v1.2.3 (Q27, no v1.x steps). The
design is [docs/design/template-core/](docs/design/template-core/); the decisions are
[DECISIONS.md](DECISIONS.md) D69 onwards.

### Upgrading from v1

**Every path moves, so regenerate rather than update.** On a clean tree, take a fresh copy of
v2.0.0 beside the repo (`uvx copier copy --vcs-ref v2.0.0 gh:Richard-Lynch/template-core <dir>`
with the old answers), move your code into the new layout (the stack's code under `python/`, each
module's code into its hex layers), then `make check`; the fleet's `F3` row ("Adopt an existing
repo") is the checklist. From v2.0.0 on, `make regenerate` and `make update` take later releases.

### Changed (breaking)

- **Renamed** `template-python-app` → `template-core` (OD-1, L10).
- **Layered stacks** (D69 onwards): the core sits at the repo root; each stack is a plain
  directory (`python/`, `db/`, `web/`) with its own questions, `stack.mk`, services and docs. The
  `stacks` question picks them; `make add-stack STACK=` and `make remove-stack STACK=` change them
  later (L3, L9b; `dk stack`, D94).
- **Behaviour lives in devkit-core's `dk`**, pinned in the dev image (D82): help, docs, modules,
  deps, smoke, API checks, releases and `repo check|apply` (on the host through uvx, OD-9).
  Generated repos keep only `make/bridge.mk` and `tools/dev.py` of the old tooling.
- **Hex modules:** `domain < ports < application < adapters` plus `modules/common` (Q28), with
  async ports, import rules generated from each `MODULE.md`'s `depends_on`, and
  `make deps` / `make deps-sync` (L11).
- **Ownership model** (plan §3): every rendered path is owned, seeded, example or project. Owned
  files follow the template; seeds are written once; the `hello` example sits behind
  `python_example` and `make example-off` (L9c).
- **A compose devcontainer** per checkout, its project named from `.env`, rebuilt by a config-hash
  guard; `make clean` removes everything the checkout made (L9d).
- **CI per stack:** `core.yml` plus one caller per stack (`python.yml`, `web.yml`) on
  workflows-python v3.2.0 / workflows-web v1.0.0, pinned by exact tag; one GitHub ruleset per
  stack (`main.json`, `ci-<stack>.json`), so removing a stack removes its required checks (D92).

### Added

- **The db stack** (#15): Postgres in compose, SQLAlchemy + Alembic for python apps, migrations as
  L13 (`make db-revision`, `db-migrate`, `db-downgrade`, `db-reset`).
- **Workers** (#16): procrastinate jobs on the db stack's Postgres.
- **The web stack** (#34): React + TypeScript + Vite with hex modules and workflows-web CI.
- **Module kinds** (`make module KIND=`): `feature`, `integration` (D116), `cli` (D131).
- **Lifecycles L1–L15** from `lifecycles.toml`, each behind a make target with a skill and tests
  (#24, D95, D96): `make bootstrap` (L1), `make release` (L8), `make drift`, and the fleet's F1–F9
  (`make fleet-status`, `fleet-pins`, `fleet-clean`, `regenerate`; #41).
- **Self-describing docs** (REPO.md, PURPOSE.md, MODULE.md) checked by `dk docs check` and indexed
  by `make docs-index` (L12).
- **The friction loop** (#40): `make template-why FILE=`, `make friction`, `make friction-triage`.
- **Security:** gitleaks in the hooks and over the full history in CI (#18, #27), CODEOWNERS (#19),
  Renovate `ignorePaths` rendered from each repo's owned files (D93).

### Fixed

- **The #33 hook fix** (v1.2.3) carries over: hooks bridge into the committing checkout.
- `project.mk` host targets reach the bridge (D119); the docker socket is reached directly and a
  lost exit status never passes (#50); devcontainer git never prunes other worktrees (#64).

### Notes for apps already on a pre-release v2 commit

- **Integration modules** (`make module KIND=integration`, D116) over an owned `outbound` package,
  which now holds `make_client`. An app from before keeps its seeded
  `common/adapters/http.py` and `tests/modules/common/test_http.py`; they still pass the gate beside
  the owned copy (tested). Nothing to do. To keep one copy, switch your imports to
  `<package>.outbound.http` and delete those two files.
- **Module commands** (D130, #69): with `cli` in `interfaces`, a feature module has
  `adapters/cli.py`, a Typer sub-app the app's `cli.py` mounts as `<app> <module> <command>`
  (hello: `<app> hello echo --text Ada`). The owned `module.py` gains a `cli` field, so **an app
  with `cli` must act**: the seeded `cli.py` is never overwritten, so copy its `mount(app,
  build_modules())`, its `mount` and `logs_to_stderr` from the template's
  `template/python/src/{{ package_name }}/cli.py.jinja` (and the seeded `tests/test_cli.py`'s new
  test); give each of your modules' `build_module()` a
  `cli=` (a `build_cli` like hello's, or `typer.Typer()` for none yet); and pass `cli=typer.Typer()`
  in the seeded `tests/test_app.py`'s `a_module`. An app without `cli` has nothing to do.
- **Command-only modules** (D131, #70): `make module KIND=cli NAME=ops` (apps with `cli`) renders
  a module whose only interface is its commands, `<app> ops <command>`. In an app with `cli`, the
  owned `module.py` makes `router` and `mcp` optional (`None`), so **before adding one**, an
  existing app copies from the template the `None` checks of `main.py` (`build_mcp_server` and the
  router loop) and of `tests/test_app.py` (its MCP-instructions, pairing and prefix tests), which
  are seeds: the template's `template/python/src/{{ package_name }}/main.py.jinja` and
  `template/python/tests/test_app.py.jinja` show them.
- **Host targets in project.mk** (D119): `HOST_TARGETS += x` there now runs `x` on the host; keep
  the devcontainer targets inside project.mk's `ifeq ($(IN_DEVCONTAINER),1)`.

## [1.2.3] - 2026-11-30

### Fixed

- **Hooks could silently check nothing (#33). Update every generated repo:**
  `make update VERSION=v1.2.3`. A commit or push from a git worktree could run no hooks at all:
  every hook reported `(no files to check) Skipped` and the commit went through, lint- and
  type-failing code included. When Claude Code creates a worktree it points the shared
  `core.hooksPath` at the main checkout's `.githooks`, and the hooks bridged into the checkout they
  were installed in rather than the one committing, so prek checked the main checkout's (empty)
  index. Hooks now bridge into the checkout git runs them in. CI's gate was never affected.
- `git commit -a` and `git commit <paths>` on the host no longer fail with
  `Unable to create '.../index.lock': File exists`. `tools/dev.py run` now forwards git's
  per-invocation environment (`GIT_INDEX_FILE`, `GIT_DIR` and the rest of an explicit list) into
  the devcontainer, so the hooks check the index git is committing.
