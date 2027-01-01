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
- **What to test, and when** (D152, D156). `tools/select_tests.py` decides, and CI fails if anything
  it chose did not run, or if a filter or a skip left in dropped a single test (a new reason to skip in
  CI goes in `MAY_SKIP`, `tests/kit/combinations.py`):
  - **Here:** `make check` runs one combination, everything on, and not the template-update tests.
    Target: under 2 minutes. `make e2e` runs every end-to-end test.
  - **On a PR and on main:** the six combinations of the PR set (docs-only PRs too), the update tests
    and the end-to-end tests the change can affect. Target: under 5 minutes. A change to the
    selection, `copier.yml`, a `layer.toml`, a template file every repo gets (outside the stacks'
    own) or an unknown file runs everything.
    A merge to main runs nothing again when its PR's run tested the very same content (D158).
    The fast tests are shared out over `PARTS` jobs, the gate being the first (D233). To run one job's
    share here: `make test-full ARGS=--part=2`. A new end-to-end test goes in the shortest `e2e-` job of ci.yml.
  - **Every night and before a release:** a full run, with everything. `make release` refuses a
    commit without one that passed; `make full-run` starts it, and GitHub refuses a `v*` tag there
    too (D178). When the nightly run is red, an issue, every PR's checks and `make fleet-status`
    say so: fix it before anything else.
  - **By hand, before you push:** `make test-full ARGS=tests/test_update.py` when you change
    `copier.yml`, a `copier.*.yml`, what is seeded or owned, `make update`, `add-stack`,
    `remove-stack` or `example-off`. `make test-full ARGS="-k <combination>"` for a combination your
    change is about. Not `make test-full` in full: it is heavy.
  - `make test-plan` says what your branch will run in CI, what that skips and why.
  - A new top-level path needs a rule in `tools/select_tests.py` (`RULES`), and an end-to-end test
    names its projects with the `workspace` parameter and its stacks in `EXPECTED`
    (`tests/test_select_tests.py`, which fails otherwise). When unsure what a path affects, choose
    `everything`.
  - A new option adds no combination to the PR set (`PR_SET` in `tools/select_tests.py`) without a
    reason. A bug only a full run finds is one.
  - Nor does it add one to the full run unless it changes what other answers render. Otherwise its
    axis in `layer.toml` is the one value that renders the most (`[true]`), and a test of its own
    renders its modes on the smallest project that has it (`tests/test_ansible_publish.py`).
- **Hooks are a convenience, not the gate** (D228). The commit hook adds about 2 s of lint and format;
  a push runs no hook and starts no container. `make check` and CI decide. A check that takes over a
  second or two goes in `make check`, not in a hook; a new hook with `stages: [pre-push]` is never
  the answer.
- **`make <target>` is the only entrypoint** (`make` lists them), on the host and in the
  devcontainer alike (D63). Never introduce another runner or document a raw tool command.
- **Layers.** `template/` mirrors a generated repo: the core at its root, each stack in a plain
  directory (`template/python/`) with its `layer.toml` (requires, axes, shared, root_owned)
  and its questions (`copier.<layer>.yml`, included from `copier.yml`). A layer writes only its own
  directory and the paths its `layer.toml` declares `shared` (a contract test checks it); add its
  axes to `layer.toml` and the tiers test them.
- **Ownership.** Each rendered path is owned, seeded, example or project (plan §3). A seed is listed
  in `copier.yml` twice, in `_skip_if_exists` and as a reseed `_exclude`, and carries
  `Seeded by template-core`; an owned file carries `managed by template-core`. Both go in the first five
  lines, where `make template-why` looks. A file that can't carry one goes in its layer doc's table, "Files
  without an ownership header" (`template/docs/template/`), which the contract test reads. Every `_exclude` and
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
  - A generated repo passes every gate as generated, with no exception (no allow-list entry,
    baseline, skip or exclude for a template file). When a gate and the template disagree, one of
    them is fixed, never excepted (D188).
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
