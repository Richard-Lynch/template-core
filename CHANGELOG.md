# Changelog

The template's releases: `v*` tags on main. Generated repos move to one with
`make update VERSION=vX.Y.Z`. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org). Releases before v1.2.3 are described by their tags' commits.

## [Unreleased]

v2.0.0, a breaking release (Q27: one major bump, no v1.x steps). Its notes are written when it
is cut; until then the design is [docs/design/template-core/](docs/design/template-core/) and
[DECISIONS.md](DECISIONS.md) (D69 onwards). Generated repos regenerate or take it with
`make update VERSION=v2.0.0`.

- **Layered stacks:** the core at the root, each stack in its own directory (`python/`).
- **Behaviour from devkit-core's `dk`**, pinned by commit in the dev image.
- **Hex modules** with an `application/` layer: domain < ports < application < adapters (Q28).
- **The #33 hook fix** (v1.2.3) carries over: hooks bridge into the committing checkout.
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
