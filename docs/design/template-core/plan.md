# Plan: template-core (#12)

Built from [spec.md](spec.md) (R1–R12, AC1–AC9) and [research.md](research.md). Status: **draft, for
Fable's review and then the owner's.** Decisions still open for the owner are marked **OD-n** and
collected at the end.

## 1. Shape in one paragraph

There is one template, `template-core`, with one `copier.yml`, one release stream and one answers file
per generated repo. A generated repo is **a core plus stacks**. The core sits at the root:
devcontainer, make bridge, hooks, CI, rulesets, Renovate, the Claude config. Each stack lives in a
fixed-name directory (`python/`, `db/`, later `web/`, `infra/`, `ansible/`). The template's own tree
mirrors that, so a layer is a directory with an owner. Shared files compose through each tool's native
include, so no Jinja generates Jinja:

- **make:** a wildcard `*/stack.mk`;
- **Compose:** `include:`;
- **prek:** workspace mode;
- **CI:** one caller workflow and one ruleset per stack.

Behaviour lives in a versioned stdlib package, `devkit-core` (CLI `dk`); only the host bootstrap stays
copied. Every pin has exactly one home. Every lifecycle has a target, a test, a docs row and a skill,
and all of them come from one `lifecycles.toml`.

## 2. Repositories

| Repo                    | Role                      | Change                                                                                                                                                                                                                                   |
| ----------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **template-core**       | the template              | **OD-1:** rename `template-python-app` → `template-core`. Renaming keeps the history, issues #12–#28 and tags, and GitHub redirects old clone URLs, so `gh:` sources keep resolving. The new layout ships as **v2.0.0** (breaking; D67). |
| **devkit-core** (new)   | versioned behaviour: `dk` | stdlib only; git tags only (as ansible-devkit); `v*` tag ruleset; its own CI, rulesets and Renovate, following the core conventions                                                                                                      |
| **workflows-python**    | reusable Python CI        | v3: a `target`/`stack` input instead of the hard-coded `make check`; exact `vX.Y.Z` tags only; delete the floating `v1`/`v2` (research: `v2` points at an untagged breaking commit)                                                      |
| **config-renovate**     | presets                   | own repos exempt from the cooldown and grouped; `pinDigests:false` for our own actions; disable the presets manager in `project`; `ignorePaths` for owned files that carry pins                                                          |
| later: workflows-web, … | per-stack CI              | when the stack exists                                                                                                                                                                                                                    |

## 3. Generated-repo layout (python-app + db)

```
.copier-answers.yml           one per repo (R1)
Makefile                      no Jinja: include make/bridge.mk; include $(sort $(wildcard */stack.mk))
make/bridge.mk  tools/dev.py  host bootstrap, the only copied behaviour (AC6)
compose.yaml                  dev service + one `include:` line per stack
.devcontainer/devcontainer.json   dockerComposeFile, service dev, initializeCommand: dev.py env
.devcontainer/Dockerfile      dev image: core tools (prek, copier, gitleaks, typos, actionlint,
                              zizmor, hadolint, devkit-core) + one block per stack toolchain
.pre-commit-config.yaml       core hooks only (language: system); stacks add their own (prek workspace)
.github/workflows/core.yml    make lint + drift
.github/workflows/python.yml  → workflows-python@vX.Y.Z with target python-check (only if python)
.github/rulesets/main.json    core required checks; ci-python.json adds python's (rulesets aggregate)
.github/CODEOWNERS            one line per layer (#19)
renovate.json5  .gitignore  _typos.toml  AGENTS.md  README.md  .claude/{settings.json,skills/}
python/  stack.mk pyproject.toml uv.lock .python-version .pre-commit-config.yaml .gitignore
         Dockerfile (prod) src/<pkg>/ tests/ scaffold/module/ (D64)
db/      stack.mk compose.yaml README.md   (migrations live in python/src/<pkg>/db/migrations)
```

- **Fixed stack directory names** (research: copier renames or deletes directories named from answers).
  Several services within a stack are **modules** (D64), not directories.
- **Make naming:** stack targets are `<dir>-<verb>` (`python-check`, `db-migrate`). Each fragment adds
  prerequisites to the aggregates (`check: python-check`), and `make check`/`setup`/`fix` stay the
  entry points. Verified on make 3.81 and 4.4.

## 4. Template-core layout and the layer contract

```
copier.yml                    settings only + explicit `!include` per layer (core first)
lifecycles.toml               single source: lifecycle → targets, tests, README row, skill (L1–L10)
template/                     mirrors the generated repo
  copier.core.yml             core questions (project_name, stacks, …), excluded from output
  python/copier.python.yml    python questions (kind, interfaces, python_version, …)
  db/copier.db.yml            db questions (when: 'db' in stacks; every one has a default)
  {% if 'python' in stacks %}python{% endif %}/…    the layer's files
  {% if 'db' in stacks %}db{% endif %}/…
layers/<layer>.toml           the layer's declaration (below), read by the tests and by `make layer`
tests/kit/                    the shared test kit (§8)
tests/layers/<layer>/         the layer's own tests
.claude/skills/               template-author skills (§7)
```

`copier.yml` must list copier's default excludes itself (research: they're skipped when `_subdirectory`
is set) plus `copier.*.yml`.

**The layer declaration** (`layers/<layer>.toml`) is what the contract tests read:

```toml
name = "db"; dir = "db"; owner = "@Richard-Lynch"
requires = ["python"]            # stacks this layer needs
answers = { stacks = ["python", "db"] }   # the minimal answers that turn it on
targets = ["db-migrate", "db-revision", "db-downgrade", "db-reset", "db-check"]
aggregates = { check = ["db-check"] }
owned = ["db/compose.yaml", "db/stack.mk"]          # replaced on update
seeded = ["db/README.md"]                            # created once
shared = { "compose.yaml" = "include line", ".devcontainer/Dockerfile" = "psql block",
           ".github/CODEOWNERS" = "owner line" }     # the only root files it may touch
pins = ["postgres image digest"]                     # each one also needs a Renovate manager (§6)
skills = []                                          # generated-repo skills it brings
```

## 5. The layers in this lift

- **core:**
  - devcontainer on Compose, with a per-checkout `COMPOSE_PROJECT_NAME`: `dev.py env` writes `.env`
    with `<name>-<sha256(path)[:8]>`. This fixes the isolation bug the research reproduced.
  - the make bridge with a host-target `+=` hook;
  - hooks via prek workspace (the `.githooks` shims drop `--config`);
  - gitleaks (#18), typos, actionlint, zizmor, hadolint, check-jsonschema;
  - CODEOWNERS (#19); rulesets and settings; Renovate;
  - Claude config: the existing settings plus skills, and the MCP bridge folded into `dev.py mcp`;
  - `make clean` = `compose down -v --rmi local` plus the label sweep (D68).
- **python:** today's template, moved under `python/`, standalone `pyproject.toml`/`uv.lock`.
  - `kind: app|library`. Apps choose interfaces `rest`, `mcp` (both on by default), `cli`, `worker`.
  - Module-shaped apps and `make module` (D64) carry over.
- **db (#15):**
  - Postgres 18 (trixie, pinned by digest; Renovate bumps within the major only), not published by
    default.
  - SQLAlchemy 2.1 async + psycopg 3 + Alembic. Migrations inside the package
    (`src/<pkg>/db/migrations`), so prod can migrate.
  - Targets: `db-migrate`, `db-revision MSG=`, `db-downgrade`, `db-reset`, and `db-check` (scratch
    db: upgrade, `alembic check`, down to base, up again; part of `check`).
  - Tests: one template database per run, one database per xdist worker, savepoint rollback per test.
  - The module template gains `db` (default: the db stack is on), which adds a repository port, an
    `adapters/db.py` and an in-memory fake. **OD-4:** use-case ports become `async` (for every app,
    or only with db).
- **workers (#16):**
  - procrastinate 3.x (Postgres-only, async, psycopg 3). A `worker` interface requires `db`
    (**OD-5**).
  - `src/<pkg>/worker.py`; per-module `adapters/tasks.py`; a `<pkg>-worker` console script running
    from the same prod image; `make worker`.
  - procrastinate's Alembic revisions are added to `version_locations`. Smoke runs a ping job.

## 6. Behaviour and pins (R9, L5)

- **devkit-core (`dk`, #25):**
  - Stdlib only, so a git install never pulls unlocked dependencies.
  - One package with subcommand groups: `dk help`, `dk repo check|apply`, `dk python module|smoke|api-check|release`,
    `dk db …` (when needed), `dk lifecycle`.
  - Installed in the dev image through a Renovate-annotated ARG. Reads `.copier-answers.yml`; no
    `devkit.toml` (it would clash with ansible-devkit's).
  - Moves out of the template: `make_help`, `module`, `smoke`, `api_check`, `release`, and `repo.py`
    (de-duplicates the three copies). `dev.py` passes the host's `gh auth token` into the container
    for `repo apply` only.
  - Stays copied: `bridge.mk` and `dev.py` (which absorbs `mcp_stdio.py`). Check that the name `dk`
    is free before using it.
- **One home per pin:** a pin in a template-owned file is bumped only in template-core and reaches
  repos through the copier PR. Renovate in a generated repo never edits owned files
  (`project.json5` `ignorePaths`, rendered per repo from the layers' owned lists, with a test).
  Repo-owned pins (`uv.lock`, `_commit`) are bumped in the repo.

| Pin                                                  | Home in template-core                                                      | Received by repos via            |
| ---------------------------------------------------- | -------------------------------------------------------------------------- | -------------------------------- |
| devkit-core                                          | dev Dockerfile ARG `# renovate: datasource=github-tags`                    | copier PR                        |
| workflows-*                                          | `copier.yml` constant, exact tag, `# renovate:` comment + a custom manager | copier PR                        |
| config-renovate                                      | constant `renovate_ref`; preset `…:project.json5#vX.Y.Z`                   | copier PR                        |
| base images, tool ARGs, the devcontainer CLI version | Dockerfile / `dev.py` + managers                                           | copier PR                        |
| the template version                                 | none (`_commit` in the repo)                                               | Renovate copier manager (proven) |
| app deps                                             | none (`uv.lock` in the repo)                                               | Renovate, 7-day cooldown         |

- **The hands-free chain (L5 → L8):**
  1. A tool repo (`devkit-core`, `workflows-*`, `config-renovate`) tags `vX.Y.Z` through `make release`.
  2. template-core's Renovate opens a grouped PR (own repos: no cooldown).
  3. template-core's CI runs single → pairwise → all.
  4. Automerge on green for patch and minor (majors go through the dashboard).
  5. A merge of an own-tool bump auto-tags a template-core patch release (`make release` in CI).
  6. Every generated repo gets a copier PR, and its own CI gates it.

  AC8 is proven live on the pilot.

## 7. Lifecycles (R10, AC7): one table, `lifecycles.toml`

| L   | What                              | Runs                    | Target (new marked *)                                                                                                                                 | Verifies at the end                                                                     | Tests                                                               | Skill (where)                                                     |
| --- | --------------------------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ----------------------------------------------------------------- |
| L1  | create a repo                     | host                    | `uvx copier copy gh:…/template-core` + `make bootstrap`* (git init, commit, up, lock, `gh repo create`, `repo-apply`, watch the first CI; idempotent) | repo-check clean; the first CI green                                                    | kit unit tests (fake gh); e2e up to `--local`; live pilot           | `new-repo` (cc-marketplace plugin: it must exist before any repo) |
| L2  | add a module                      | devcontainer            | `make module NAME= [DESCRIPTION=] [DB=]`                                                                                                              | registered; check green                                                                 | test_module + e2e                                                   | `module` (gen, python app)                                        |
| L3  | add a stack                       | devcontainer            | `make add-stack STACK=`* (refuses a dirty tree; copier update with stacks += X; setup; check)                                                         | the new dir; existing paths byte-identical except the declared shared ones; check green | kit + e2e (AC3)                                                     | `stack` (gen)                                                     |
| L4  | take a template release           | Renovate / devcontainer | Renovate copier PR; `make update [VERSION=] [ARGS=]`; `make drift` weekly                                                                             | `_commit` = the tag; no `.rej` files or markers; check green                            | kit + e2e of `make update` against a local tag; live                | `update` (gen)                                                    |
| L5  | release a tool repo → downstream  | tool repo → Renovate    | `make release VERSION=`* in each tool repo; `make drift` also reports referenced pins that are behind                                                 | PRs in core then in the pilot, both green                                               | a fast test that every pin has a manager; the validator; live (AC8) | `release-tool` (core)                                             |
| L6  | add or change a layer             | core devcontainer       | `make layer NAME=`* (scaffolds the dir, `copier.<layer>.yml`, `layers/<layer>.toml`, `stack.mk`, tests, a CODEOWNERS line, a lifecycle row)           | the layer contract tests pass (§8)                                                      | contract tests                                                      | `layer` (core)                                                    |
| L7  | change the module template        | core devcontainer       | `make dogfood`                                                                                                                                        | hello == the rendered scaffold                                                          | test_repo (exists)                                                  | `module-template` (core)                                          |
| L8  | release template-core             | host or CI              | `make release VERSION=`* (main, clean, green; semver enforced: a removed owned file means a major)                                                    | the tag; Renovate PRs on the pilot                                                      | kit (fake git/gh); live                                             | `release` (core)                                                  |
| L9  | remove a module / a stack / clean | devcontainer / host     | `make module-remove NAME=`_; `make remove-stack STACK=`_ (destructive: refuses a dirty tree; copier deletes even edited files); `make clean`          | check green; `assert_cleaned`                                                           | test_module; e2e                                                    | `module`, `stack`, `clean` (gen)                                  |
| L10 | retire template-python-app        | host                    | rename (OD-1); a final v1.x whose `make drift` says "regenerate from template-core"                                                                   | parity: core targets ⊇ tpa targets                                                      | a fast parity test                                                  | `retire-tpa` (core, one-shot)                                     |

**Skills:**

- **Format:** the cc-marketplace frontmatter (`name`, `description` with "Use when…", `user-invocable`,
  `disable-model-invocation`, `argument-hint`, `allowed-tools: [Bash(make <t>:*)]`).
- **Body:** run the make target, read its failure modes, check the "verifies" column, and stop on red.
  No logic and no raw commands. Skills wrap targets; they never re-implement them.
- **Where they live:**
  - Generated-repo skills ship as owned files under `.claude/skills/`, with names conditional per layer.
  - Author skills sit in core's `.claude/skills/`.
  - `new-repo` is in cc-marketplace.

**`tests/test_lifecycles.py`** cross-checks `lifecycles.toml` against the targets in `make help` (of core,
or of a render with the layers on), the test node ids, the README "Where things run" rows (rendered by
`make dogfood` between markers, never hand-edited), the skill files and their `allowed-tools`. It also
checks the reverse: no orphan skill, no target missing from the table.

## 8. Testing (owner: single → pairwise → all; layer-owned tests; a shared kit)

**Tiers.** The matrix is **generated from `layers/*.toml`**, so a new layer joins every tier
automatically:

| Tier     | Combinations                                           | Fast suite (render, lint, contract) | e2e (devcontainer: gate, audit, smoke, clean) |
| -------- | ------------------------------------------------------ | ----------------------------------- | --------------------------------------------- |
| single   | each layer alone (+ requires), each kind and interface | all                                 | a representative (python app)                 |
| pairwise | every pair of layers, every pair of interfaces         | all                                 | one pair (python + db)                        |
| all      | everything on                                          | yes                                 | yes, with its own CI job                      |

**Layer contract tests** run for every layer from its declaration, so a new layer gets them free:

- the owned and seeded files exist if and only if the layer is on;
- no file outside the layer's directory changes, except its declared shared files;
- its targets appear in `make help` and its aggregates resolve (`make -n check`);
- it has a CODEOWNERS line;
- each pin has a Renovate manager;
- each skill names real targets;
- **add/remove:** render without the layer, commit, add it with `make add-stack`, and assert the diff
  equals the declaration; then remove it and assert it's gone.

**Layer-owned tests** in `tests/layers/<layer>/` cover what's specific to the layer (db: migrations
round-trip, `db-check` fails on drift; worker: a job round-trips). Each layer's e2e assertions sit
next to its tests.

**The shared test kit** (`tests/kit/`, pytest helpers, stdlib + pyyaml/tomllib):

- **Render:** `render(answers)`, `update(repo, answers, vcs_ref)`, `commit(repo)`.
- **Files:**
  - `assert_exists(*paths)` / `assert_absent(*paths)`;
  - `assert_text(path, contains=/equals=/matches=)`, `assert_line(path, line)`;
  - `assert_toml|yaml|json(path, key_path, value)`;
  - `assert_changed_only(repo, allowed)`, a git diff against the declaration.
- **Gate:**
  - `make(repo, target, **vars)` (as the devcontainer runs it);
  - `assert_targets(repo, {...})`;
  - `assert_lint_clean(repo)`, `assert_format_clean(repo)`;
  - `assert_no_diff(repo, target)`: fix, format or lock rewrites nothing;
  - `assert_warning_free(output)` (the shared WARNING regex);
  - `assert_git_clean(repo)`.
- **Copier:** `assert_answers(repo, **expected)`, `assert_one_answers_file`, `assert_no_conflicts`
  (no `.rej` files or markers).
- **Docker:** `assert_cleaned(folder)`, `devcontainer(repo)` (the e2e driver, moved here).
- The kit has its own near-miss tests (PHIL-004), as `tests/test_lint_jinja.py` does.

## 9. Delivery: milestones, each one shippable and green

0. **Spikes (de-risk first; throwaway):**
   - S1: a Compose devcontainer + devcontainers/ci image cache in ghcr (devcontainers/ci#302).
   - S2: pyrefly strict with SQLAlchemy `Mapped` and procrastinate tasks.
   - S3: Renovate — `.yml.jinja` workflow matching, `minimumReleaseAge:null` in packageRules overriding
     the top level, the copier.yml custom manager; check the Renovate app is installed on the template.
   - S4: prek workspace through the `.githooks` shims.
   - S5: `dk repo apply` in the container with a passed token (fallback: `repo.py` stays copied).
1. **Core + python at parity in the new layout** (template-core v2.0.0):
   - the layout, the `copier.yml` `!include` split, `_exclude`, layer declarations, the test kit,
     contract tests, tiers (single, pairwise, all);
   - Compose devcontainer, `dev.py env`, Compose-aware clean, `stack.mk` composition, prek workspace;
   - `core.yml` + `python.yml` callers with per-stack rulesets; workflows-python v3 (target input,
     exact tags); gitleaks; CODEOWNERS;
   - all of today's behaviour at parity, proven by a parity test against tpa's targets and the e2e.
2. **devkit-core** (#25):
   - the repo, `dk`, tools moved, the dev image pin;
   - config-renovate changes; the L5 chain with core auto-release; the AC8 live proof.
3. **db + workers** (#15, #16): the layers, the module-template `db` option, the layer tests, e2e
   python+db and all.
4. **Lifecycles and skills complete:** bootstrap, add/remove-stack, module-remove, release,
   `lifecycles.toml` + the cross-check, every skill, `new-repo` in cc-marketplace (#24).
5. **Pilot and stabilise:**
   - regenerate app-mr-potato-head on template-core (the owner's `feat/engine-core` work moves by hand);
   - run L1 end to end, then L3 adding db, L4, L5 and L8 live;
   - **OD-2:** declare template-core stable here or after app-generic-mcp migrates (that migration needs
     the web stack).
6. **Retire template-python-app** (L10).

## 10. Risks

- **Compose project-name discipline:** every entry point must run `initializeCommand`, so python3 is
  needed on the host and the runner.
- **Compose + image cache in CI is unproven** (S1).
- **Stack removal destroys edited files:** a dirty-tree guard plus docs.
- **Fleet-wide PRs on every tool patch:** grouped and automerged; each repo's CI gates them.
- **The test matrix grows:** tiers are generated, pairwise is O(n²); keep e2e to the representative
  combinations plus "all".
- **Async ports change the module contract (D64);** strict typing with SQLAlchemy and procrastinate
  (S2).
- **D38 dogfood moves:** template-core's own repo follows its core layer (its dev Dockerfile, bridge
  and hooks).

## Open decisions for the owner

- **OD-1:** rename `template-python-app` → `template-core` (keeps history, issues, redirects), rather
  than a new repo. _Recommended: rename._
- **OD-2:** when it counts as stable: after the pilot regenerates and runs L1–L9 live, or only after
  app-generic-mcp migrates (needs web). _Recommended: the pilot, and treat app-generic-mcp as the
  first post-stable migration._
- **OD-3:** every repo's devcontainer moves to Compose, even without db (one shape, so adding db later is
  one include line). _Recommended: yes._
- **OD-4:** use-case ports are `async` for every app (one contract) rather than only with db.
  _Recommended: every app._
- **OD-5:** `worker` requires `db` (procrastinate, no Redis anywhere). _Recommended: yes._
- **OD-6:** drop floating major tags in favour of exact tags plus Renovate PRs (workflows-python v3).
  _Recommended: yes._
- **OD-7:** names: `devkit-core` / `dk`. _Recommended: yes, once `dk` is confirmed free on PATH._
