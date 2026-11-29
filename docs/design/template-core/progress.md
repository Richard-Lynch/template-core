# Progress: step 2 (the foundation) and step 13 (devkit-core)

PR #31 (`feat/v2-foundation`). Gate: `make check` 413 passed, 2 skipped (65s, 125s on a loaded
machine); `make e2e` 4 passed; CI (check, audit, e2e) green. Decisions: DECISIONS.md D69–D82.
Deviations in detail: plan.md §0 "Build deviations"; TODOs: plan.md §11 "Progress".

## Step 13: devkit-core `dk` v0.1.0 (fe27dc249536073a11334f24af8bb768376c8b39)

- **Installed in the dev image** (`.devcontainer/Dockerfile`):
  `uv tool install "git+https://github.com/Richard-Lynch/devkit-core@${DEVKIT_CORE_REF}"`, with
  `# renovate: datasource=git-tags depName=Richard-Lynch/devkit-core packageName=https://github.com/Richard-Lynch/devkit-core version=v0.1.0`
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
- **Still copied into a repo:** `make/bridge.mk`, `tools/dev.py`, and `tools/stack.py` (dk has no
  stack command yet).
- **Docs:** every rendered combination passes `dk docs check` (a contract test). REPO.md renders
  dk's exact index, and values containing `: ` are quoted.

### dk gaps (worked around in template-core; devkit-core untouched)

1. **`dk module new` passes no `interfaces`,** so a rest-only app would get an MCP adapter.
   Workaround: the module template reads them from an owned `python/scaffold/app.yml` through
   `_external_data`. A path outside the destination would need `--trust`.
2. **`dk python release notes` reads `CHANGELOG.md` at the repo root.** Workaround: a library's
   changelog is a python-layer seed at the root (`layer.toml` `root_owned`).
3. **dk refuses an answers file without `package_name`,** so a core-only repo fails `dk docs check`.
   Workaround: `package_name` is asked and stored even without the python stack.
4. **`dk help` prints a fixed variable list** in its header (no `MODULE`, `STACK`). Cosmetic.

## Deviations from the plan

- **The dev image is stack-agnostic.**
  - It is built from `.devcontainer/`, with the interpreter taken from a `PYTHON_VERSION` build
    arg that `compose.yaml` renders from the answers.
  - The core's hook tools (gitleaks, typos, zizmor, actionlint, check-jsonschema, hadolint, prek,
    copier, dk) are baked into it.
  - The prod image is `python/Dockerfile`, built from `python/`.
- **compose variables have defaults, not `:?`,** because devcontainers/ci's build step reads the
  compose config before any initializeCommand (see "workflows-python v3.1" below).
- **The make aggregates are `STACK_*`:** make predefines `LINT`.
- **The verbs CI calls keep plain names** (`smoke`, `test-on`, `build`, `api-check`,
  `docs-deploy`). The stack-internal targets are `python-*`.
- **`workflows_ref` is `v3.0.0`,** the exact tag, with the copier-constant Renovate manager.
- **import-linter:**
  - its config files are positional arguments (`--config` is deprecated);
  - `.importlinter` needs its own `[importlinter] root_package`;
  - it seeds one real contract (modules never import the composition root).
- **No direct `mcp` dependency:** tool annotations are a dict, and `starlette` comes with the `mcp`
  interface only.
- **An option turned on later needs a reseed:** turning on `cli`, `data` or `has_docs` brings its
  seeded files only with `-d reseed=[python]`. Seeds are written once.
- **Library docs** are `python/zensical.toml` + `python/docs/`. The root `docs/` is the project's
  prose.
- **`remove-stack`** also deletes what copier never rendered in the stack's directory (its lock).
- **`stacks: []` (core only)** renders and passes `make lint`: the layer mechanism is generic before
  db and web.
- **`features` defaults to `[]`,** and an app must serve rest or mcp (a validator).
- **gitleaks scans what is being committed** (`--pre-commit --staged`). A history scan in CI is a
  TODO.

## workflows-python v3.1 (for the release after this PR)

1. **Compose guards.** template-core chose defaults (`${COMPOSE_PROJECT_NAME:-unconfigured}`,
   `${CONFIG_HASH:-unset}`, `DEV_*` defaulting to `/workspace`) because devcontainers/ci's
   `devcontainer build` runs `docker compose config` before any initializeCommand, and `:?` failed
   every CI job. Every `devcontainer up` (CLI, VS Code, CI) still writes `.env` first. To make the
   guards strict again, `devcontainer-run` runs `python3 tools/dev.py env` (when the file exists)
   before devcontainers/ci.
2. **`build.yml` (library releases) in the v2 layout:**
   - `dk python release status >> "$GITHUB_OUTPUT"`: prints `version=` (from
     `python/pyproject.toml`) and `released=`; needs `GH_TOKEN` and `GITHUB_REPOSITORY`;
   - `dk python release notes > dist-notes.md`: the section of the root `CHANGELOG.md` for that
     version;
   - `make build` (= `uv --directory python build`), with the artifact path `python/dist/`;
   - dk is in the devcontainer: run these through `devcontainer-run`. On the bare runner use
     `uvx --from git+https://github.com/Richard-Lynch/devkit-core@<sha> --python 3.14 dk …`.

## Open TODOs

- **devkit-core:**
  - a `dk stack add|remove`, so `tools/stack.py` leaves the template (AC6);
  - dk gaps 1–3 above.
- **config-renovate:** render each repo's `ignorePaths` from its owned files. The v2 owned set adds
  `python/Dockerfile`, `python/.pre-commit-config.yaml`, `compose.yaml` and the `*.base.*` configs;
  never ignore `python/pyproject.toml` or `uv.lock`, which Renovate owns.
- **The plan's later steps:**
  - `lifecycles.toml`, `tests/test_lifecycles.py` and the `template-*` skills (§9);
  - the db and worker layers (step 4), web (step 5);
  - per-stack CI callers and rulesets on workflows-python's `target`;
  - a gitleaks history scan in CI;
  - the `new-repo` plugin (#24).
- **Speed:** the fast suite is near or over the ~60s goal on a busy machine. The update tests
  (about 30s of copier updates) are the first place to trim.

## Where a use-case service should live (the owner is deciding; nothing implemented)

**The problem.** With `domain < ports < adapters`, `domain/service.py` may not import its own
module's `ports/`. A service implements the inbound port and calls the outbound ports, so it can
only reach `common`'s ports. `hello` passes only because its one driven port is `common`'s Clock.
The db layer's repository port (S2) would break the rule at once.

**Options.**

1. **Driven `Protocol`s declared inside `domain/`.** No new layer, but `ports/outbound.py` loses its
   meaning: the domain owns the ports it calls, and adapters import them from `domain`.
2. **A fourth layer between ports and adapters (recommended):** `domain < ports < application <
adapters`, the hexagonal "application" layer.
   - Name it `application/`. `app/` collides with `kind=app` and `main.app`, and `service/` with
     the file name.

**What option 2 changes.**

- **hello and the scaffold** (one source; `make dogfood` regenerates hello):
  - `domain/service.py` moves to `application/service.py`, with an `application/__init__.py`;
  - the service imports `domain.models`, `ports.inbound` (the protocol it implements) and
    `ports.outbound` (what it calls);
  - `ports/outbound.py` declares the module's driven `Protocol`s. hello's needs only time, so it
    re-exports `common`'s `Clock`, or the service keeps importing `common` (always allowed);
  - `module.py` imports the service from `application.service`;
  - adapters keep depending on `ports.inbound` only, never on `application`;
  - `MODULE.md` "Shape" names the new layer; `domain/__init__.py`'s docstring drops "the
    service".
- **`importlinter.base.ini`:**
  - `layers = adapters, application, ports, domain` (high to low);
  - the framework-free contract's `source_modules` gains `<pkg>.modules.*.application`, so the
    service stays plain Python too;
  - optionally, a `forbidden` contract stops `<pkg>.modules.*.adapters` importing
    `<pkg>.modules.*.application`, so only `module.py` (outside the layers) wires the service to
    its adapters.
- **Tests:**
  - in the scaffold and hello, `tests/modules/<m>/{conftest,test_service,test_mcp}.py` import
    the service from `application.service`; the tests themselves are unchanged;
  - template-core's `tests/test_template.py` and contracts are unaffected (no path assertions on
    the service), apart from MODULE.md's text;
  - devkit-core's own deps tests get the new layer.
- **devkit-core (a dk change, needed before the template change):**
  - `deps.py`'s layer ranks become domain 0, ports 1, application 2, adapters 3;
  - the framework-in-domain check also covers `application`;
  - without this, `dk deps check` would rank `application` wrongly and miss a framework in it;
  - the MODULE schema, the tiers and `dk module new` are unaffected.
- **Docs:**
  - `docs/template/python.md` "Module boundaries";
  - the generated AGENTS.md's module rules;
  - plan §4's package tree and §6 rule 2 ("domain imports neither ports nor adapters; ports may
    import domain; application may import both; adapters may import all three");
  - DECISIONS: a row superseding D77's note.
