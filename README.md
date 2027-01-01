# template-core

The [Copier](https://copier.readthedocs.io) template for repositories in `code-is-magic` and
`Richard-Lynch`. A generated repo is **a core plus stacks**: the core at the root (devcontainer on
Compose, the make bridge, hooks, CI callers, rulesets, Renovate, Claude Code config, `docs/`,
`logs/`, `data/`) and each stack in its own directory (`python/`, `db/`, `web/`,
`ansible/`, `ansible-project/` and `deploy/`). It owns the tooling; each repo owns its code. A new template tag reaches every repo as a
Renovate PR, and that repo's CI decides whether it merges. (It was `template-python-app` until v2.)

**Status:** `main` is the v2 line, and v2 releases are tagged on it (v2.2.0 to v2.7.0 were on a branch `v2`). The v3 design and its code are on
the [`v3`](https://github.com/code-is-magic/template-core/tree/v3) branch (D204).

| ID  | Read                                                     | For                                                      |
| --- | -------------------------------------------------------- | -------------------------------------------------------- |
| R1  | This file                                                | Using and changing the template; where every action runs |
| R2  | [DECISIONS.md](DECISIONS.md)                             | Every decision, with why                                 |
| R3  | [AGENTS.md](AGENTS.md)                                   | Rules for agents working in this repo                    |
| R4  | [docs/design/template-core/](docs/design/template-core/) | The v2 design: spec, plan (§0 binding), spikes |

Behaviour is [`devkit-core`](https://github.com/code-is-magic/devkit-core)'s `dk` (pinned by
commit in the dev image): `make help`, `docs-index` and the docs check in `lint`, `deps`, `module`,
`smoke`, `api-check`, `add-stack`/`remove-stack`, `repo-check`/`repo-apply` (on the host, through
uvx at the same pin). Before either runs it, `tools/dev.py` asks devkit-core once per pin that the
commit is the release tag's, so a fork's commit can't pass for it (D167). A generated repo copies only `make/bridge.mk`,
`make/core.mk` (the core's targets), `make/prek_lint.py` (the hooks over new files too, D171) and
`tools/dev.py`. Related repos: [`workflows-python`](https://github.com/code-is-magic/workflows-python) (reusable
workflows and the `devcontainer-run` action, called by commit, D223) and
[`config-renovate`](https://github.com/code-is-magic/config-renovate) (Renovate presets).

## Create a repo

Host needs: docker (with compose), python3 ≥ 3.12, node (the devcontainer CLI runs through npx),
`gh`, uv ≥ 0.13 (`uvx`).

```bash
uvx copier copy gh:code-is-magic/template-core my-service   # the one raw command (OD-8)
cd my-service && make bootstrap   # or make bootstrap-public / make bootstrap-local
```

`make bootstrap` (L1, on the host) runs `git init`, `make up` (the devcontainer; postCreate runs
`make setup`, which installs the hooks and writes `python/uv.lock`), the first commit with the hooks
running, `gh repo create` (private unless `--public`) and push, `make repo-apply` (rulesets, merge
settings, environments, Pages, as admin) and waits for every CI run on that commit. A step already done is
skipped, so after a failure run it again. It stops before it would make public an
email address that isn't a GitHub noreply one; to publish one on purpose, add `--publish-email`. Claude Code's `new-repo` skill
([cc-marketplace](https://github.com/Richard-Lynch/cc-marketplace)) asks the questions and runs both.

Questions (asked once, stored in `.copier-answers.yml`; each layer's live in its directory):

| ID  | Question         | Layer  | Default                   | Effect                                                                                            |
| --- | ---------------- | ------ | ------------------------- | ------------------------------------------------------------------------------------------------- |
| Q1  | `project_name`   | core   | (required)                | kebab-case name                                                                                   |
| Q2  | `description`    | core   | `project_name`            | one line, everywhere a description goes                                                           |
| Q3  | `stacks`         | core   | `[python]`                | the stack directories; add one later with `make add-stack STACK=`                                 |
| Q4  | `package_name`   | python | `project_name` snake_case | import name, `python/src/<package_name>/`                                                         |
| Q5  | `kind`           | python | `app`                     | `app`: FastAPI service of modules, one pinned Python, prod image. `library`: SPEC 0 window, PyPI  |
| Q6  | `python_version` | python | `3.14`                    | apps only                                                                                         |
| Q7  | `interfaces`     | python | `rest`, `mcp`             | apps: how each module is served (REST under `/api/<module>`, MCP at `/mcp`), `cli` (Typer: `<app> <module> <command>`), and `worker` (procrastinate jobs; needs `db`) |
| Q8  | `features`       | python | none                      | `data`: Polars + DuckDB, with seed code and tests                                                 |
| Q9  | `has_docs`       | python | `true` for libraries      | Zensical site (`python/docs/`), strict build in the gate, mike-versioned deploy                   |
| Q10 | `python_example` | python | `true`                    | apps: the `hello` module, owned while on; `make example-off` removes it (and its registry lines)  |
| Q11 | (stack) `db`      | db     | off                       | Postgres in `db/services.yaml`; with an app: SQLAlchemy + Alembic, `make db-*`, hello's repository (D106–D108) |
| Q12 | `publish_image`  | python | `true`                    | apps: every push to `main` publishes the prod image as `ghcr.io/<owner>/<repo>/api:sha-<commit>` and prints the pin, tag and digest (`.github/workflows/image.yml`, `make python-image`; D206). Off: neither is rendered |
| Q13 | `image_platforms` | python | `linux/amd64`            | with `publish_image`: `linux/amd64`, `linux/arm64` or both, each built on a hosted runner of its own, never under emulation; both are joined under the one tag |
| Q14 | `publish_github_ansible` | ansible | `false`          | a change of `galaxy.yml`'s version is released on GitHub: tarball, `SHA256SUMS`, notes, immutable (D211) |
| Q15 | `publish_galaxy_ansible` | ansible | `false`          | the same tarball is published to Ansible Galaxy, in a job of its own |
| Q16 | `publish_openartifact_ansible` | ansible | `false` | the same tarball through an approved group to a hosted deploy target. All off means no release workflow |
| Q17 | `ansible_project_root` | ansible-project | `automation` | where the Ansible project is (`site.yml`, `inventory/`, `roles/`), nested or not; the template's own files are in `ansible-project/` |
| Q18 | `ansible_project_adopt` | ansible-project | `false`   | a project is there already: nothing is written in it. Off: an example is, and refused if the directory has files |
| Q19 | `idle_stop_minutes` | core | `60` | minutes without use before the stack stops; 0 disables it |
| Q20 | `macos_ansible` | ansible | `false` | the collection's Molecule scenarios also run on a hosted Mac, after a merge that touches it or by hand |

Two more core questions say whose the repo is: `repo_owner` (default `github_owner`), the account it
lives under, and `codeowners` (default `@<github_owner>`, or `@<repo_owner>/maintainers` when the
repo lives elsewhere), an `@user` or `@org/team` for CODEOWNERS and REPO.md. A repo in an
organisation answers `repo_owner`, and `codeowners` when its owner is not that team (which has to
exist, with write access). Every project uses the same reusable workflows and Renovate presets from
`code-is-magic` (D232). Taking a template update leaves the project owner unchanged.
After a repository transfer to that organisation, run
`make update ARGS="-d repo_owner=code-is-magic -d codeowners=@code-is-magic/maintainers"` once.

Fleet-wide constants (`when: false`: never stored, so a change reaches every repo on its next
update, D22): `cooldown_days` (7), `library_pythons` (3.13–3.15), `library_dev_python` (3.14),
`coverage_floor` (95), `github_owner`, `workflows_repo` + `workflows_ref` (an exact tag,
Renovate-bumped), `renovate_repo`, `shared_owner` and `workflows_web_ref`.
Each release `<name>_ref` has its commit in `<name>_sha`, which its own
repo has confirmed (`make workflow-pins`, L17, D219); the generated workflows call that commit, with
the tag as its comment (D223). The hidden `reseed` (never stored) is how `make add-stack` brings a
new stack's seeds.

A repo's own Renovate rules go in a `renovate.json` of its own, which extends the template's
`renovate.json5` (`"extends": ["github><owner>/<repo>:renovate.json5"]`) and so comes after it and the
shared preset: its `packageRules` win (`docs/template/core.md`; D196).

Seeds are written once, so an option turned on later (`cli` in `interfaces`, `data` in `features`,
`has_docs`) brings its seeded files only with `make update ARGS="-d reseed=[python]"` (a reseed never
overwrites a file that exists). `make update` runs copier inside the devcontainer, so a repo whose
`_src_path` in `.copier-answers.yml` is a host path can't update: render from `gh:code-is-magic/template-core`.

The template moved to `code-is-magic` on 31 December 2026. Existing projects with
`gh:Richard-Lynch/template-core` in their answers can keep using `make update` through the
GitHub redirect. Leave the generated answers file intact. The project's own `repo_owner`
still selects its workflow and Renovate sources.

## What a generated repo gets

Every path has one of four owners (plan §3), written into each directory's `PURPOSE.md`:

| Owner       | On `make update`                         | Examples                                                                                                                                 |
| ----------- | ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| **owned**   | replaced (3-way merge; edits conflict)   | `Makefile`, `make/bridge.mk`, `tools/dev.py`, `compose.yaml`, `.devcontainer/`, CI callers, rulesets, `<layer>/stack.mk`, `python/*.base.*` |
| **seeded**  | written on copy (or `-d reseed=[layer]`) | `README.md`, `AGENTS.md`, `REPO.md`, `_typos.toml`, `project.mk`, `python/ruff.toml`, `python/src/<pkg>/main.py`                         |
| **example** | owned while its toggle is on; off = gone | `python/src/<pkg>/modules/hello/` and its tests                                                                                          |
| **project** | never written by the template            | every other module, `docs/` (outside `docs/template/`), `logs/`, `data/`                                                                 |

Owned files say `managed by template-core`; seeded ones say `Seeded by template-core: yours`. A file that
can't is in a table of its layer's doc, "Files without an ownership header" (`docs/template/<layer>.md`).

| ID  | File(s)                                                                            | What                                                                                                     |
| --- | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| G1  | `compose.yaml`, `.devcontainer/{devcontainer.json,Dockerfile}`, `tools/dev.py`     | One compose project per checkout; the dev image (uv, prek, copier and the core's hook tools)             |
| G2  | `Makefile`, `make/bridge.mk`, `<layer>/stack.mk`, `project.mk` (seeded)            | **The one entrypoint** (D63): each layer's targets feed the root composites (`check`, `lint`, ...)       |
| G3  | `.pre-commit-config.yaml`, `<stack>/.pre-commit-config.yaml`, `.githooks/`         | prek workspace: gitleaks, typos, actionlint, zizmor, hadolint, check-jsonschema; each stack's own        |
| G4  | `.github/` (workflows, rulesets, `repo-settings.json`, `CODEOWNERS`)               | a CI caller and a ruleset per stack; settings as code (`make repo-check`/`repo-apply`); a line per layer |
| G5  | `REPO.md`, `*/PURPOSE.md`, `MODULE.md`                                             | The repo describes itself: validated frontmatter; navigate REPO.md → PURPOSE.md → MODULE.md              |
| G6  | `python/` (`pyproject.toml`, `*.base.*` + overlays, `src/`, `tests/`, `scaffold/`) | The Python stack: modules of `domain/ports/application/adapters`, `make module`, `make deps`/`deps-sync` |
| G7  | `docs/` (committed), `logs/` and `data/` (only `PURPOSE.md` tracked)               | The project's docs; agent output; local datasets                                                         |

## Where things run

`make <target>` is the only command anyone types or documents (D63): on the host it runs the target
in this checkout's devcontainer (rebuilding it first when its config changed), inside it runs
directly, and CI runs the same targets.

| ID  | Action                | Who                        | Runs in                  | Entrypoint                                             | Why there                                                             |
| --- | --------------------- | -------------------------- | ------------------------ | ------------------------------------------------------ | --------------------------------------------------------------------- |
| A1  | Create a repo         | person, Claude Code        | host                     | `uvx copier copy`, then `make bootstrap`               | Needs your GitHub credentials                                         |
| A2  | Start the environment | person, editor             | host → devcontainer      | `make up`, or "Reopen in Container"                    | One compose project per checkout, worktrees included                  |
| A3  | Run any target        | person, Claude Code        | devcontainer             | `make <target>`, the same on the host and inside       | The tools and versions CI uses (RULE-0077)                            |
| A4  | Commit, push          | person, Claude Code        | host                     | `git commit`, `git push`                               | A commit runs the quick hooks in the devcontainer; a push runs none (D228) |
| A5  | Gate, smoke, audit    | GitHub Actions             | runner → devcontainer    | `core.yml`, `<stack>.yml` → `workflows-python@<commit>` | Read-only tokens for PR code (STD-021)                                |
| A6  | Dependency updates    | Renovate                   | GitHub                   | `renovate.json5` → `config-renovate`; a repo's own rules: `renovate.json` | Automatic; minor/patch dev deps automerge on green CI                 |
| A7  | Template updates      | Renovate, person           | GitHub, devcontainer     | copier manager PR, `make update`, `make drift`         | A PR per template tag; CI decides                                     |
| A8  | Add / remove a stack  | person, Claude Code        | devcontainer, then host  | `make add-stack STACK=`, `make remove-stack STACK=`    | A clean tree, one diff; the next host `make` rebuilds                 |
| A9  | Add a module (apps)   | person, Claude Code        | devcontainer             | `make module NAME=notes [KIND=feature] [DESCRIPTION=...]` | copier renders the kind's `python/scaffold/<kind>/` (D64, D120)                        |
| A10 | Module dependencies   | person, Claude Code        | devcontainer             | `make deps`, `make deps-sync [MODULE=]`                | `depends_on` is derived from the imports, never edited                |
| A11 | MCP for Claude Code   | Claude Code                | host → devcontainer      | `.mcp.json` → `tools/dev.py mcp`                       | Starts this checkout's app at a session's first use; no host port      |
| A12 | Dev server URLs       | person                     | host                     | `make urls`                                            | Ports are Docker-assigned on loopback                                 |
| A13 | Clean up              | person, the template's e2e | host                     | `make clean`                                           | Its compose project: containers, volumes, images (shared caches stay) |
| A14 | Change the template   | person, Claude Code        | this repo's devcontainer | `make check`, `make e2e`, `make dogfood`               | The same shape as a generated repo (D38)                              |
| A15 | Publish an app's image | GitHub Actions            | runner (no devcontainer) | `image.yml` → `make python-image`, on pushes to `main` | The job's own token writes the package; never on a pull request's code (D206) |
| A16 | Edit in VS Code on the host | person                 | host                     | `make editor`                                          | The host can't use the devcontainer's Linux venv; the path is the same (D216) |

## Lifecycles

Every operation in a repo's life, for generated repos and template-core alike, is a `make` target
with a test and a Claude Code skill that drives it (spec R10). [`lifecycles.toml`](lifecycles.toml)
(with the fleet's workflows F1–F9) and each layer's `template/<layer>/lifecycles.toml` are the one
source: `make dogfood` writes this table and the generated repos' `docs/template/lifecycles.md`, and
`tests/test_lifecycles.py` checks every row's targets, skill and tests. Generated repos' skills are owned
(`.claude/skills/template-*`); template-core's are in `.claude/skills/`; L1's is the `new-repo`
plugin in [cc-marketplace](https://github.com/Richard-Lynch/cc-marketplace).

<!-- lifecycles:start (make dogfood) -->
| ID | Lifecycle | Runs in | Target | How | Verifies | Skill |
| --- | --- | --- | --- | --- | --- | --- |
| L1 | Create a repo | a generated repo | `make bootstrap` `make bootstrap-local` `make bootstrap-public` | `uvx copier copy gh:code-is-magic/template-core <dir>` (the one raw command, OD-8), then `make bootstrap` in it (private; `make bootstrap-public` stops before it publishes a git email that isn't a GitHub noreply address, unless you add `--publish-email`). In an organisation that creates the repo itself and takes changes to main by pull request only, bootstrap does not fit: copy on a branch with `-d repo_owner=<org>`, `make up`, commit, open the pull request, and once it is merged run `make repo-apply` on main with `GH_TOKEN` set to a token that administers the repo (an App's will do), or no status check is required there | one commit, pushed to a new GitHub repo, settings applied, every CI run on the first commit green (a library's first release only warned until PyPI is set up); in an organisation, GitHub's rulesets match .github/ | `cc-marketplace:new-repo` |
| L2 | Add a module | a generated repo | `make module` | `make module NAME=<name> [KIND=feature] [DESCRIPTION=...]` (`make module` alone lists the kinds): a feature's domain, ports, application and an adapter per interface (REST, MCP, CLI: `<app> <module> <command>`) with tests; `KIND=cli`: commands only | MODULE.md valid, the module registered, the gate passes | `template-module` |
| L2b | Add a web module | a generated repo | `make web-test` | add `web/src/modules/<name>/index.tsx` default-exporting a WebModule; `make check` | App.tsx shows it with no registration; its tests and the gate pass | `template-web` |
| L3 | Add a stack | a generated repo | `make add-stack` `make repo-apply` | `make add-stack STACK=<stack>` on a clean tree, `make check` (the host rebuilds the devcontainer), commit with any lockfile it made; after merging, `make repo-apply` adds the stack's ruleset | the stack's directory and seeds arrive; every other path is unchanged but the shared ones; the gate passes; after merging, its `ci-<stack>` ruleset is live | `template-stack` |
| L4 | Take a template release | a generated repo | `make update` `make drift` `make repo-apply` | merge Renovate's copier PR, or `make update [VERSION=vX.Y.Z]`; `make drift` (and the weekly drift workflow) says whether one is waiting; when it changes `.github/rulesets/`, `make repo-apply` from the PR's branch before merging, or the drift workflow's rulesets job fails | `_commit` is the new tag, no conflicts, the gate passes, GitHub's rulesets match .github/ | `template-update` |
| L5 | Release a tool repo to every downstream repo | each tool repo (devkit-core, workflows-python, workflows-web, config-renovate) | `make release` | `make release VERSION=vX.Y.Z` in the tool repo; template-core's Renovate opens the pin PR | Renovate PRs bump its pin in template-core, then (after a template release) in every repo; each CI passes | `release` |
| L6 | Add or change a layer | template-core | `make check` | `template/<layer>/` with layer.toml, copier.<layer>.yml, PURPOSE.md, stack.mk, lifecycles.toml; include it in copier.yml; `make check`, then `make test-full ARGS="-k <layer>"` for its combinations | the tiers cover its axes; the layer contracts pass | `template-layer` |
| L7 | Change the module template | template-core | `make dogfood` | edit `template/python/scaffold/feature/`, then `make dogfood` (also after changing a shared file or this table) | the hello example is the module template rendered | `template-dogfood` |
| L8 | Release template-core | template-core | `make release-pr` `make release-pr-dry-run` `make full-run` `make release` `make release-dry-run` | `make release-pr` on the host (it rebuilds release/next and opens the PR), merge it once green, `make full-run` and wait for it to pass, then `make release VERSION=vX.Y.Z` on the host from that main (preview first with `make release-pr-dry-run` and `make release-dry-run VERSION=vX.Y.Z`) | feature PRs add only fragments; the release PR's version and section come from them; the tag is on a main whose full run passed; a removed template file is named in .github/release-rules.json until v3 (D212); Renovate's copier PRs follow | `template-release` |
| L9a | Remove a module | a generated repo | `make module-remove` `make module-remove-keep-code` | `make module-remove NAME=<name>` (or `make module-remove-keep-code NAME=<name>`) | its code, tests, registry lines and index entry are gone; the gate passes | `template-module` |
| L9b | Remove a stack | a generated repo | `make remove-stack` `make repo-apply` | `make remove-stack STACK=<stack>` on a clean tree, commit, open the PR, then `make repo-apply` from that branch: it deletes the stack's ruleset, whose checks the PR no longer runs (any other ruleset that no file declares stops it, unless named) | the stack's directory and wiring are gone; the gate passes; its ruleset is gone, so no PR waits on its checks | `template-stack` |
| L9c | Turn the example off | a generated repo | `make example-off` | `make example-off` on a clean tree (move what you want out of hello first) | hello, web's half too, and its registry lines are gone for good; the gate passes | `template-module` |
| L9d | Clean up a checkout | a generated repo | `make clean` | `make clean` on the host (`make down` stops the containers but keeps the volumes) | nothing this checkout made is left in Docker (containers, volumes, images) | `template-clean` |
| L9e | Turn the web example off | a generated repo | `make web-example-off` | `make web-example-off` on a clean tree (move what you want out of hello first) | web's hello is gone for good, nothing names it; the gate passes | `template-web` |
| L10 | Retire template-python-app | template-core | a checklist | a checklist, run once: the rename (done) and regenerating app-mr-potato-head on v2.0.0 (D67) | the repo is renamed template-core; the one downstream repo regenerated (#36) | none |
| L11 | Maintain module dependencies | a generated repo | `make deps` `make deps-sync` | `make deps` shows declared and actual imports; `make deps-sync [MODULE=]` is the only writer of depends_on | each MODULE.md's depends_on matches its imports; the import rules pass | `template-deps` |
| L12 | Keep the docs valid | a generated repo | `make docs-index` `make lint` | edit the frontmatter or a ruleset, `make docs-index`; `make lint` runs `dk docs check` | REPO.md, every PURPOSE.md and MODULE.md match their schemas; REPO.md's index and required-checks table (from .github/rulesets/) are fresh | `template-docs` |
| L13 | Database migrations | a generated repo | `make db-revision` `make db-migrate` `make db-downgrade` `make db-reset` | change the rows, `make db-revision MSG=...`, read it, commit; `make db-migrate` applies every head | a revision on the project's branch for the rows' changes; `alembic check` and the migrations' round trip pass in the gate | `template-db-migrations` |
| L14 | Report template friction | a generated repo | `make template-why` `make friction` `make friction-dry-run` | `make template-why FILE=<path>`; draft in logs/, `make friction-dry-run FILE=<draft>`, then without it once the user agrees | the problem is the template's (owned or seeded path, dk, bridge, CI, preset); one deduped friction issue on template-core carries the repo's facts | `template-friction` |
| L15 | Triage template friction | template-core | `make friction-triage` `make friction-triage-json` | `make friction-triage` groups open `friction` issues by layer and path; fix in a PR that says `Fixes #n`; `make release` comments the version on them | every open friction issue is grouped with the others of its cause into a fix; the release that fixes it is commented on it | `template-triage` |
| L16 | Release a library | a generated repo | `make fragment` `make release-pr` `make release-pr-dry-run` | each PR adds `make fragment TYPE=<type> TEXT=...` (CI's check-core checks it); `make release-pr` on the host opens or updates release/next; merge it, and release.yml publishes and tags | each PR that changes what users get carries a fragment (or the no-changelog label); one release PR bumps the version and writes the CHANGELOG section from them; merging it publishes and tags | `template-release` |
| L17 | Move the release of a shared repo | template-core | `make workflow-pins` `make workflow-pins-check` `make workflow-pins-check-all` | Renovate's PR moves the tag and the commit together; by hand, edit the tag in `<name>_ref` and run `make workflow-pins`; then `make dogfood`. `make check` asks GitHub about each pair main doesn't have, a full run about all of them | each release the template calls has beside its tag the full commit that tag is at in its own trusted repo; without that answer nothing is written, and `make check` fails. The generated workflows call that commit | `template-pins` |
| F1 | Release a tool repo | template-core | `make release` `make release-dry-run` | in template-core, preview with `make release-dry-run VERSION=vX.Y.Z`, then `make release VERSION=vX.Y.Z`; in another tool repo, preview with `make release VERSION=vX.Y.Z ARGS=--dry-run`; then F2 | an annotated vX.Y.Z tag on a green main of the tool repo; only a change to what it ships releases it (OD-10: no update cycles) | `fleet-release-tool` |
| F2 | Propagate a release through the fleet | template-core | `make fleet-status` `make fleet-status-strict` | Renovate opens the pin PR in template-core, then `make release` there, then copier PRs everywhere; `make fleet-status` shows who is behind | template-core pins the new tool version, then every generated repo is on the newest template-core tag with no open copier PR | `fleet-propagate` |
| F3 | Adopt an existing repo onto template-core | template-core | `make fleet-status` | a fresh `uvx copier copy` beside it, move the project code into the generated layout, `make bootstrap-local`, swap the history in; `make repo-apply` from the PR's branch (its required checks change); fleet status discovers its answers | the repo has one .copier-answers.yml from template-core, its code moved into the stack layout, and its gate green | `fleet-adopt` |
| F4 | Regenerate a repo | a generated repo | `make regenerate` `make repo-apply` | on a clean tree, `make regenerate [VERSION=vX.Y.Z]` (copier recopy with the stored answers), review the diff, commit; across a major the required checks change, so `make repo-apply` from the PR's branch before it can merge | owned files are the template's again, seeds and project code are untouched, the gate passes, GitHub's rulesets match .github/ | `template-update` |
| F5 | Turn friction into fixes | template-core | `make friction-triage` `make fleet-status` | L15, then `make fleet-status` until the reporting repos have taken the release | each open friction issue is in a fix; after its release the reporting repos are on it | `template-triage` |
| F6 | Keep pins exact | template-core | `make fleet-pins` | `make fleet-pins` lists every `uses: Richard-Lynch/...@ref` that is not an exact vX.Y.Z or a commit SHA | no fleet workflow calls an own repo by a floating tag or branch; floating tags can then be deleted (workflows-python#13) | `fleet-pins` |
| F7 | Scan the fleet | template-core | `make fleet-status` `make repo-check` | `make fleet-status`; in any repo it flags, `make repo-check`; the history scan runs in each repo's CI (#27) | every repo's main is green, nothing waits on Renovate, its GitHub settings match .github/ (repo-check in each), its history has no secret (gitleaks in CI) | `fleet-scan` |
| F8 | Run a lift as parallel workstreams | template-core | `make fleet-status` `make fleet-clean` | a shared brief (style, working rules, done), one lead per issue in its own worktree, PRs merged by the coordinator, `make fleet-clean` after each merge | each workstream has a brief, its own worktree and PR; the coordinator merges; nothing is left behind | `fleet-workstreams` |
| F9 | Clean up across the fleet | template-core | `make fleet-clean` `make fleet-clean-apply` | `make fleet-clean` reports across the discovered fleet; `make fleet-clean-apply` removes what is safe (clean, merged); `make clean` in a checkout before deleting it | no merged branch, finished worktree, or container or volume of a deleted checkout is left on this machine | `fleet-clean` |
<!-- lifecycles:end -->

## Change the template

1. Branch, then `make up` (this repo's compose devcontainer). Edit `template/` or `copier.yml`.
2. `make check`: prek hooks, the Jinja linter, ast-grep rule tests, Pyrefly and the fast tests
   (`make test`). They render one option combination, everything on, and run its own `make lint`;
   plus the layer contracts (ownership, a layer touches only its directory and `shared`, CODEOWNERS,
   docs, pins) and unit tests of the owned tools. In CI the same `make check` runs
   `make test-selected` instead (D153, D156): the PR set of six combinations and the update
   regressions, or every combination of the tiers generated from each layer's `layer.toml` (single,
   all-but-one, pairwise, all), linted but for the pairwise rows, when the change needs that.
   `make test-plan` says which. There it runs one of four equal parts of them, and three more jobs
   run the others (D233). `make test-full` runs them all here, on purpose: it is heavy, so
   narrow it to what your change touches, e.g. `make test-full ARGS="-k library"`, or
   `ARGS=tests/test_update.py` for the update regressions. The last lines of a run say which
   combinations it ran.
3. `make e2e`: renders an app and a library, builds each compose devcontainer on the host daemon and
   runs its full gate as CI does (failing on any warning line); then the app's smoke test, MCP
   bridge, `make` bridge, the rebuild guard and a worktree, and the library's matrix, build,
   versioned docs and API-break check. Each is removed by `make clean`, which must leave nothing.
   It runs one test at a time; CI runs those the change can affect, as parallel jobs (D156, D233).
   Every test ends with a line per step and its seconds, and the run with each test's setup, call
   and teardown.
4. `make dogfood` after changing a file this repo shares (`tools/dogfood.py` names them) or the
   module template (the `hello` example is generated from it), or a layer's axes or questions (the
   tests read the chosen combinations from `tests/kit/combos.json`).
5. If the PR changes `template/` or `copier.yml`: `make fragment TYPE=fixed TEXT="..."`
   (`changelog.d/README.md` lists the types), or label the PR `no-changelog` when generated repos
   see no change. Never bump the version or add a CHANGELOG section in a feature PR (D146).
6. PR (CI runs what `make test-plan` says, and its last job checks that it did), squash merge. Every
   night CI runs everything on main. Release when the coordinator chooses (L8, below).

| ID  | Change                                  | Do                                                                                                                                                    |
| --- | --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| H1  | A tool setting for every repo           | Edit the owned base (`template/python/ruff.base.toml`, ...); tag a minor                                                                              |
| H2  | A fleet value (cooldown, Python window) | Change the constant in its layer's `copier.*.yml`; tag a minor                                                                                        |
| H3  | A new per-repo choice                   | New question with a default in its layer's `copier.*.yml`; add it to `layer.toml` axes                                                                |
| H4  | A dependency floor                      | At least `cooldown_days` old (D35)                                                                                                                    |
| H5  | Remove/rename an owned file             | Copier deletes files the template drops; until v3, name its old path in `.github/release-rules.json` and say so in the fragment (D212); after it, tag a major |
| H6  | A new layer                             | `template/<layer>/` with `layer.toml`, `copier.<layer>.yml`, `PURPOSE.md`, `stack.mk`; include it in `copier.yml`; the tiers and contracts pick it up |
| H7  | Required checks                         | Job names in `workflows-python` and the rulesets (`main.json`: the core's; `ci-<stack>.json`: a stack's) move together, and with `template/REPO.md.jinja`'s `dk:checks` rows (D141) |

Keep the template free of `_tasks`, `_migrations` and Jinja extensions (D23).

### Release template-core (L8)

Feature PRs only add fragments to `changelog.d/`, so parallel PRs never conflict on the version or
CHANGELOG.md (D146). One release PR collects them, with devkit-core's `dk release` (the flow
generated libraries use, D143), Python at the root:

1. `make release-pr` on the host (preview first with `make release-pr-dry-run`): rebuilds `release/next` from
   origin/main (never a rebase; it force-pushes), bumps `[project].version` from the newest `v*`
   tag by the strongest fragment, writes the `## [x.y.z]` section with each fragment's PR, deletes
   the fragments, runs `uv lock`, and opens or updates the PR.
2. On that branch, add the section's "Take it with `make update VERSION=vX.Y.Z`" line and any
   upgrade steps as a commit (a rerun of `make release-pr` drops them). Merge it once green.
3. `make full-run` on the host: every combination and every end-to-end test on main's newest commit
   (D156), unless it has a full run already. Wait for it to pass.
4. `make release VERSION=vX.Y.Z` on the host from that main (preview first with `make release-dry-run VERSION=vX.Y.Z`): the tag. It
   refuses a commit without a full run that passed. It refuses a minor when a
   template file is gone, unless `.github/release-rules.json` names the path (D212). Renovate opens the copier
   PR everywhere.

Step 4 also wants every other CI run on that commit green and finished, the morning's nightly report
included; `make full-run` runs a red one again.

GitHub refuses a `v*` tag, also one pushed by hand, on a commit without the `full run` status that a
passed full run gives it (`.github/rulesets/release-tags.json`, D178). This stops mistakes, not a
person with write access: anyone who can push workflow files to this repo can set that status.
**If the full run can't pass and the release can't wait**, the owner:

1. On GitHub, Settings > Rules > Rulesets > `release-tags`: set the enforcement to Disabled.
2. On an up-to-date main: `git tag --annotate vX.Y.Z --message vX.Y.Z`, then
   `git push origin refs/tags/vX.Y.Z` (`make release` would refuse). The tag can't be moved or
   deleted afterwards: `version-tags` still holds.
3. `make repo-apply`: puts the rule back as declared. `make repo-check` shows no difference.
4. Say in the release's CHANGELOG section, or in an issue, that it went out without a full run.

## Releasing a library to PyPI

Each PR that changes the package adds a changelog fragment to `python/changelog.d/` (`make
fragment TYPE=... TEXT=...`), or is labelled `no-changelog` (Renovate's are); `make check-core`
(CI's core job, full history) fails a shipped change without one, and a version or CHANGELOG edit
outside `release/*`. `make release-pr` on the host rebuilds `release/next` from origin/main, bumps
`[project].version` by the strongest fragment and writes the `## [x.y.z]` section (L16, D143).
Merging it makes `release.yml` build, publish to TestPyPI and PyPI (Trusted Publishing), tag
`vx.y.z`, create the GitHub release and deploy the versioned docs.
One-time setup per package: on PyPI and TestPyPI add a pending trusted publisher (owner
`Richard-Lynch`, the repository, workflow `release.yml`, environment `pypi` / `testpypi`).

## Layout

```text
copier.yml            settings, the full _exclude/_skip_if_exists, then each layer's questions (!include)
template/             the generated repo as Jinja sources, core at the root
  copier.core.yml     the core's questions and fleet constants
  python/             the python layer: layer.toml, copier.python.yml, and what lands in python/
tests/kit/            the test kit (render, files, gate, answers, docs, docker, tiers)
tests/                test_template (every combination), test_contracts, test_update, test_module,
                      test_tools (dev.py), test_bridge, test_stop (a stopped command),
                      test_editor (VS Code's environments),
                      test_forwarding (settings and secrets), test_repo (dogfood), test_tiers,
                      test_gate (what `make check` runs here and in CI), test_e2e
lifecycles.toml       every lifecycle L1-L12 (a layer adds rows in template/<layer>/lifecycles.toml)
tools/                dev.py (shared with generated repos), render.py, lint_jinja.py, dogfood.py,
                      lifecycles.py (the lifecycle docs), triage.py (`make friction-triage`),
                      select_tests.py (`make test-plan`: what a PR has to run, D152), ci_ran.py (did
                      CI run it, D156), full_run.py (`make full-run`, and what `make release` needs),
                      nightly.py (the issue about a red nightly run, D178)
changelog.d/          changelog fragments waiting for the next release PR (D146)
docs/design/          the design this implements
```

## Open items

| ID  | Item                                                                                                                       |
| --- | -------------------------------------------------------------------------------------------------------------------------- |
| O1  | The plan's later steps (§11): db/worker/web layers, per-stack CI, the tool repos' `make release` (L5) |
| O17 | Hooks on a fresh clone before `make setup`: [ansible-mac#77](https://github.com/Richard-Lynch/ansible-mac/issues/77)       |
| O18 | `make repo-apply` enables Pages only once the first docs deploy has created `gh-pages`                                     |
