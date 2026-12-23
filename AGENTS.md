# AGENTS.md

Rules for any agent working in template-core. Read [README.md](README.md) and
[DECISIONS.md](DECISIONS.md) first; DECISIONS.md outranks everything else here. The v2 design is
[docs/design/template-core/](docs/design/template-core/): plan.md §0 is binding.

- **Where things run:** README "Where things run" is the contract. From the host, run recipes
  with `make <recipe>` (it runs them in this checkout's compose devcontainer); push and `gh` from
  the host.
- **The gate:** `make check` and `make e2e` must pass before work is called done. A template change
  that is not exercised by a rendered-project test is not done: add the assertion to the fast tests
  (`tests/test_template.py`, `tests/test_contracts.py`, `tests/test_update.py`) or the e2e. Build
  assertions from `tests/kit/` rather than by hand.
- **What to test, and when** (D152): the agreed policy is that wide testing runs nightly and before
  a release, and every PR runs the same small set of combinations (docs-only PRs too), plus the
  end-to-end tests its change can affect.
  - Enforced now: `make check` runs one combination here, everything on; in CI it still runs every
    combination, on every PR and on main, as `make test-full` does (D153). `make e2e` runs
    everything in both. The narrower runs, the nightly run and the release check follow in
    https://github.com/Richard-Lynch/template-core/issues/305 (step 2).
  - Don't run `make test-full` here in full: it is heavy and CI runs it. Narrow it to what you
    touched (`ARGS="-k library"`).
  - `make test-plan` says what your branch needs under the policy, what that skips and why. It is
    advice until step 2: never use it to skip a required check.
  - A new top-level path needs a rule in `tools/select_tests.py` (`RULES`), and an end-to-end test
    names its projects with the `workspace` parameter and its stacks in `EXPECTED`
    (`tests/test_select_tests.py`, which fails otherwise). When unsure what a path affects, choose
    `everything`.
  - A new option adds no combination to the PR set (`PR_SET` in `tools/select_tests.py`) without a
    reason. A bug only a full run finds is one.
- **`make <target>` is the only entrypoint** (`make` lists them), on the host and in the
  devcontainer alike (D63). Never introduce another runner or document a raw tool command.
- **Layers.** `template/` mirrors a generated repo: the core at its root, each stack in a plain
  directory (`template/python/`) with its `layer.toml` (owner, requires, axes, shared, root_owned)
  and its questions (`copier.<layer>.yml`, included from `copier.yml`). A layer writes only its own
  directory and the paths its `layer.toml` declares `shared` (a contract test checks it); add its
  axes to `layer.toml` and the tiers test them.
- **Ownership.** Each rendered path is owned, seeded, example or project (plan §3). A seed is listed
  in `copier.yml` twice, in `_skip_if_exists` and as a reseed `_exclude`, and carries
  `Seeded by template-core`; owned config carries `managed by template-core`. Every `_exclude` and
  `_skip_if_exists` pattern is anchored with `/`. An example's toggle has an owned make target
  that turns it off and cleans up after it (`make example-off`: copier, then `dk module remove`);
  never document a bare `make update ARGS="-d python_example=false"`, which leaves its imports.
- **`template/` is Jinja source.** Files ending `.jinja` are rendered; everything else is copied
  verbatim. `tools/lint_jinja.py` enforces `.jinja` iff the file uses Jinja. Write template code so the
  rendered output is formatted for any package name (magic trailing commas where a line holds
  `{{ package_name }}`); the long-name combination checks it.
- **No `_tasks`, `_migrations` or Jinja extensions** in `copier.yml` (D23).
- **Fleet-wide values are `when: false` constants** (D22); per-repo variation is a question.
- **Dependency floors** in `template/python/pyproject.toml.jinja` are at least `cooldown_days` old (D35).
- **Dogfood:** files this repo shares with generated repos are byte-identical to a rendered
  library (`tests/test_repo.py`); after changing one in `template/`, run `make dogfood`.
- **The module template** (`template/python/scaffold/feature/`) is a copier template in its own
  dialect: `[[ ]]` / `[% %]`, `.tmpl` iff it uses Jinja (D64). The `hello` example is generated from
  it by `make dogfood` (its `interfaces` conditionals pass through as the repo template's Jinja):
  never edit `modules/hello/` in `template/`; change the scaffold and run `make dogfood`.
- **Scripts are Python** (stdlib where possible); shell only where clearly better (D30). Config lives
  in config files, never in inline flags of hooks or scripts.
- **Suppressions** name the rule and give a reason: `# ruff: ignore[rule-name] why`.
- **Design principles** (for proposals, plans and fixes):
  - Single source of truth: derive values; never keep two answers or files in sync by hand.
  - CI enforces every mechanical step: drift, staleness, bad config, and template-update
    completeness (a Renovate update PR fails while a follow-up such as `make setup` or
    `repo-apply` is outstanding). Prefer lint rules plus contract tests; if a fix leaves a manual
    step, redesign it or add the CI check.
  - Prove every interface or extension point with at least one real, built example; don't just
    reserve a slot.
  - Setup commands print exactly what is left and point to the right doc; lifecycle docs carry the
    exact steps for every critical action and the example setups stay current.
  - Commands are generic (`make update VERSION=<v>`), never version-specific targets.
- **Changelog fragments, never a version bump** (D146): a PR that changes a shipped path
  (`template/**`, `copier.yml`) adds `changelog.d/<slug>.<type>.md` with `make fragment TYPE=
  TEXT=` (types in `changelog.d/README.md`), or carries the `no-changelog` label when generated
  repos see no change. It never edits `[project].version` or a `## [x.y.z]` CHANGELOG heading: only
  the release PR does (`make release-pr`, L8). `make check` enforces both (`make fragments`).
- Conventional commits on a branch, landed by squash-merged PR (main is protected); record new
  decisions as new rows in DECISIONS.md.
