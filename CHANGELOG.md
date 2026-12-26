# Changelog

The template's releases: `v*` tags on main (v2.2.0 to v2.7.0 on the branch `v2`, now retired). Generated repos move to one with
`make update VERSION=vX.Y.Z`. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org). Releases before v1.2.3 are described by their tags' commits.

## [Unreleased]

## [2.7.0] - 2026-12-26

Take it with `make update VERSION=v2.7.0` (Renovate opens the PR). A repo with the `deploy` stack
changes (below). One with the python stack gets one more case in `tests/test_outbound.py`, which
checks that an integration's error logs without the URL or the answer (#462); nothing else changes
for it. **Before you take it, check your workflows:** if a job of yours has
`runs-on: ${{ matrix.os }}` or a runner of its own, change it to a literal GitHub-hosted label first,
or `make deploy-units` fails (under Changed). The new answer `deploy_service` is off by default:
without it `cd.yml` stays as it is.

Tagged on the maintenance branch `v2`, like v2.6.3. Its commit has the `full run` status from the
branch's own CI.

### Added

- The `deploy` stack: with the new answer `deploy_service: true`, `cd.yml` asks a deploy service of yours to deploy, through a runner without credentials, and deploys nothing itself (`docs/template/deploy.md`, A deploy service). Off by default, which leaves `cd.yml` as it is. (#464)

### Changed

- The `deploy` stack: `make deploy-units` fails when any job but `cd.yml`'s deploy asks for something else than a literal GitHub-hosted label (https://github.com/Richard-Lynch/template-core/issues/449). Until now an expression, a runner group and a bare `self-hosted` got past it. **If a workflow of yours has `runs-on: ${{ matrix.os }}` or a runner of its own, change it before you take this release:** the check has no exceptions, except a job that calls a reusable workflow, which is not judged. (#464)

## [2.6.3] - 2026-12-26

**Take it if your app logs errors:** until now the log of an error held the value of every local
variable, passwords and tokens among them. `make update VERSION=v2.6.3` (Renovate opens the PR) stops
that, but cleans no log you already have: the first entry says what to do about those. An app with an
integration changes its ids by hand (the second entry). A repo with neither the python nor the
`deploy` stack has nothing to gain from it.

Tagged on the maintenance branch `v2`, like v2.6.2. Its commit has the `full run` status from the
branch's own CI.

### Fixed

- **An app's log no longer shows local variables when it logs an error** (https://github.com/Richard-Lynch/template-core/issues/224). Until now a logged error listed the value of every local variable in every frame of its trace, in the JSON log, on the console and in what went to Logfire, for the app, its commands and the worker. A password, token or personal data held in a local variable was written there in clear, and `raise ... from None` did not prevent it. **Take this update if your app logs errors, and treat the logs you already have as holding secrets:** the update does not clean them. Find out who can read them, delete what you don't need, and replace any credential that appears in them. The trace keeps its files, lines, functions and message. The update does this for an existing repo (`observability.py`, `module.py`, `worker.py`). structlog you configure yourself is left as it is: pass `show_locals=False` to your own formatter, and use `structlog.configure()`, since `configure_once()` now only warns. A script or migration that logs errors should import `observability` first. **One optional line by hand:** `cli.py` is yours, and a command that crashes already hides them with Typer 0.23 or later (the template asks for 0.29). To say so whatever the version, write `app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)`. `docs/template/python.md` lists what can still show a value. (#460)
- An integration's errors no longer quote the URL or the answer, and an id of `.` or `..` can't change the path (https://github.com/Richard-Lynch/template-core/issues/456). `translate`'s messages have the method, the host and the status or kind of failure; the update brings this. The original error is in `__context__`, no longer in `__cause__`. **In an existing integration module, change the ids by hand:** in `adapters/http.py`, import `path_segment` from `outbound.http` and write `{path_segment(item_id, ERRORS)}` for `{quote(item_id, safe='')}`. An empty id, `.` and `..` are then the port's not-found error, and no request is made. So that its tests check this, take the id test in `contract.py` and `vendor` in `test_contract.py` from `python/scaffold/integration/tests/`. (#458)
- The `deploy` stack: `deploy/cd.py`'s git reads the checkout's own repository only. (#457)

## [2.6.2] - 2026-12-26

Only a repo with the `deploy` stack changes: take it with `make update VERSION=v2.6.2` (Renovate opens
the PR). The others have nothing to gain from it. Before you take it, set `require_last_push_approval`
in the ruleset that wants the approval on `main`, or every deploy is refused.

Tagged on the maintenance branch `v2`, like v2.6.1. Its commit has the `full run` status from the
branch's own CI.

### Changed

- The `deploy` stack: CD also stops, before it reads a secret, unless the rule on `main` that wants an approval has `require_last_push_approval`, so nobody can push to a pull request, approve that push and deploy it alone (https://github.com/Richard-Lynch/template-core/issues/447). **Set it in your organisation's or repo's ruleset before you take this release, or every deploy is refused** (`docs/template/deploy.md`, Who can deploy). (#448)

### Fixed

- The `deploy` stack: a deploy no longer offers the keys of an SSH agent, such as your own in 1Password's (https://github.com/Richard-Lynch/template-core/issues/452). `ANSIBLE_PRIVATE_KEY_FILE` therefore has to be a private key without a passphrase; one that only your agent could open no longer works. (#448)

## [2.6.1] - 2026-12-25

Only a repo with the `deploy` stack changes: take it with `make update VERSION=v2.6.1` (Renovate opens
the PR). The others have nothing to gain from it.

Tagged on the maintenance branch `v2`, like v2.6.0. Its commit has the `full run` status from the
branch's own CI.

### Fixed

- The `deploy` stack: two forms of an `op` answer that a deploy on GitHub Actions printed in clear are masked now: each part of a comma-separated answer (`op item get x --fields a,b`), also of a single quoted value with a comma in it, and a value that is quoted twice, such as `to_json` of JSON. (#450)
- The `deploy` stack: `docs/template/deploy.md` was wrong about the runner group. GitHub documents the limit of a group to one workflow for Enterprise Cloud alone. **On the Team plan and on a personal account, leave CD off**: there the hook alone stands between a pushed branch and the runner, which is not enough for credentials that reach every host. (#450)

## [2.6.0] - 2026-12-25

Take it with `make update VERSION=v2.6.0` (Renovate opens the PR). A repo that does not add the new
stack gets a safer `make/bridge.mk` and `tools/dev.py`, and nothing in its rulesets changes.

Like v2.5.0 this release is tagged on the maintenance branch `v2`, not on main, whose next release is
v3.0.0. Its commit has the `full run` status from the branch's own CI.

### Added

- A new stack, `deploy`: Ansible in `deploy/` that deploys to real hosts on every merge (https://github.com/Richard-Lynch/template-core/issues/374). `deploy/deploy.toml` says what deploys on its own; a merge previews, applies, runs again without changes and proves each unit it touches, dev before prod, on a self-hosted runner that no other workflow may use. It is off until the repo sets the Actions variable `DEPLOY_FROM`. Add it with `make add-stack STACK=deploy`, then read `docs/template/deploy.md`. (#438)
- The new stack's secrets: a deploy on GitHub Actions no longer prints diffs, and prints what `op` answered as `***`. Every run gives its plays a private directory, `DEPLOY_TMP`, and removes it at the end, also after a failure or a signal; `OP_CREDENTIALS_CACHE_FILE` names a file in it for the credentials cache of `richard_lynch.common.onepassword_cached`. **CD stops, before it reads a secret, unless the rules on `main` want an approval that a new push dismisses**: add that rule first (`docs/template/deploy.md`, Who can deploy). (#444)

### Changed

- In every repo, `make` targets that run on the host (`bootstrap`, `repo-apply`, `friction`, `release-pr`) now take `ARGS` and `FILE` through the environment, so nothing in a value is run; quotes in them work as before, but a default for one in `project.mk` that names another variable now arrives unexpanded. (#438)

## [2.5.0] - 2026-12-25

Take it with `make update VERSION=v2.5.0` (Renovate opens the PR). Every repo gets the renamed weekly
check, the new workflows-python tag, `docs/template/core.md` and one new answer, `ask_targets: []`. A
collection with `release_app_id` runs `make repo-apply` on main after the merge.

One rendered file changes its name (`drift.yml`, below); nothing else is removed. Like v2.4.0 this
release is tagged on the maintenance branch `v2`, not on main, whose next release is v3.0.0. Its commit
has the `full run` status from the branch's own CI.

### Added

- `ask_targets`, a list of make targets that Claude Code asks about before it runs them (https://github.com/Richard-Lynch/template-core/issues/425): `make update ARGS="-d ask_targets=[deploy]"`. Empty by default, which changes nothing. `docs/template/core.md`, which is new, says what the prompt can't catch. (#436)
- `docs/template/core.md` shows how a repo exempts identifiers that gitleaks takes for API keys, by their shape and in one file only, in a `.gitleaks.toml` of its own (https://github.com/Richard-Lynch/template-core/issues/432). The scan itself is unchanged. (#436)

### Changed

- The weekly drift check is now `.github/workflows/template-drift.yml`, so a repo can have a `drift.yml` of its own, as workflows-python does (https://github.com/Richard-Lynch/template-core/issues/423). `make update` removes the old file. If you had replaced the template's `drift.yml` with a workflow of your own, the update removes that too: restore it with `git checkout HEAD -- .github/workflows/drift.yml` before you commit. (#436)

### Fixed

- The core check passes in a repo whose name starts with a dot, such as `.github` (https://github.com/Richard-Lynch/template-core/issues/422): the shared workflows are workflows-python v4.0.1, or v4.0.2 for a repo in the organisation. (#436)
- `make` and the git hooks no longer take a second devcontainer of the same folder (`.devcontainer/<name>/`) for the template's own and fail with "Dev container not found" (https://github.com/Richard-Lynch/template-core/issues/424). Such a second one still joins the checkout's compose project: `docs/template/core.md` says where to put it instead. (#436)

### Security

- With `admin_bypass: false` a repo's admins can no longer create a release tag by hand: `release-tag-creation` names the release App alone (https://github.com/Richard-Lynch/template-core/issues/437). A repo that wants them to answers `admin_bypass: true`. Run `make repo-apply` on `main` after the update. (#439)

## [2.4.0] - 2026-12-25

Take it with `make update VERSION=v2.4.0` (Renovate opens the PR). A repo without the ansible stack
gets a safer `make repo-apply` (`make/bridge.mk`, `tools/dev.py`), its line in `lifecycles.md`, a line
in the `template-update` skill and one new answer, `admin_bypass: false`; its rulesets stay as they are.

A collection, in this order:

- Take the update beside its old workflows, with the answers that keep its rules (`release_app_id`,
  `admin_bypass`) and a file for any other ruleset of its own, and merge it. `make ansible-test` may ask
  you to move the modules' unit tests to `tests/unit/plugins/modules/` and
  `tests/unit/plugins/module_utils/`: on 3.11, ansible-test runs no others.
- On main, `make repo-apply`. It stops at each ruleset that no file declares: name it with
  `--delete-ruleset` if the template's replaces it. The template's checks, `disclosure gate` among them,
  are required from here on, so a PR that was open needs a new commit for them to run.
- Then remove the old workflows in a PR of its own.

This release is tagged on the maintenance branch `v2` (v2.3.1 plus these changes), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which renders
every combination and runs every end-to-end test.

### Added

- Ansible: the required check `disclosure gate` (`ansible-disclose.yml`) judges a pull request with `main`'s workflow, scanner, pins and exemptions, so a pull request can no longer turn its own disclosure gate off (https://github.com/Richard-Lynch/template-core/issues/382). When you take this release, merge the update first and run `make repo-apply` after it: GitHub can only run the workflow once it is on `main`. (#427)
- A collection's gate tests it on the Pythons of the hosts it manages: `make ansible-sanity` runs ansible-test's compile and import tests, and `make ansible-test` the unit tests, on 3.11, 3.12 and 3.13 beside the devcontainer's 3.14. A module that a host's older Python cannot parse or import now fails the gate: fix the module. Another list is `ANSIBLE_PYTHONS` in `project.mk` (`docs/template/ansible.md`). (#421)

### Fixed

- **`make repo-apply` no longer deletes a ruleset it doesn't know** (https://github.com/Richard-Lynch/template-core/issues/408): it stops, with nothing changed, when GitHub has one that no file in `.github/rulesets/` declares. `ARGS="--delete-ruleset <name>"` deletes it, printing its JSON first. Two new questions declare the rules of a repo that comes from ansible-devkit: `release_app_id` (only that GitHub App and the admins create release tags) and `admin_bypass` (the admins may bypass the rulesets; off by default). (#429)

## [2.3.1] - 2026-12-25

Take it with `make update VERSION=v2.3.1` (Renovate opens the PR). A repo without the ansible stack
gets two changed files, `.devcontainer/Dockerfile` (shellcheck) and `tools/dev.py` (the pin check);
its dev container is rebuilt once.

**shellcheck now really runs, so scripts that passed may fail.** In a collection `make ansible-sanity`
checks its `*.sh` files; known so far: ansible-collection-gaming's `dst-shard.sh` (SC2329, where an
ignore of SC2317 becomes unnecessary) and ansible-collection-monitoring's `wan-egress-ip-metrics.sh`
(SC2337). In every repo actionlint checks the `run:` scripts of workflows. Fix the script.

A collection, after taking it:

- Before `make repo-apply`, commit any ruleset of its own (such as `release-tag-creation`, bypass
  actors included) as a file in `.github/rulesets/`: repo-apply deletes those no file declares.
- A `renovate.json` of its own extends `github><owner>/<repo>:renovate.json5` and keeps its
  `packageRules`; `docs/template/ansible.md` shows it.

This release is tagged on the maintenance branch `v2` (v2.3.0 plus these changes), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which renders
every combination and runs every end-to-end test.

### Fixed

- A collection's release can no longer leave a version on Galaxy without its tag: `ansible-release.yml` checks Galaxy and its key, creates the tag, and only then uploads. In a repo whose rules restrict who creates release tags, the App those rules let through does it: `RELEASE_APP_ID` and `RELEASE_APP_PRIVATE_KEY` in the release environment (`docs/template/ansible.md`). That environment is now `release`, not `galaxy`, as in the collections that release through ansible-devkit: run `make repo-apply`, after committing any ruleset of the repo's own to `.github/rulesets/` (it deletes those no file declares), and if you have set `GALAXY_API_KEY` in `galaxy`, set it in `release`. (#412)
- `make ansible-build` packs only the files git tracks. It also took new files that `.gitignore` does not name, so a local `.env`, key or notes file in the checkout went into the Galaxy tarball. CI builds from a clean checkout: its releases were not affected. (#416)
- A repo's own Renovate rules have a documented place: a `renovate.json` that extends the template's `renovate.json5`, so the repo's `packageRules` come last and win, and the template's own config still applies (`docs/template/ansible.md` in a repo with the ansible stack). A repo that has a `renovate.json` without that `extends` turns the template's config off: add it. (#415)
- The devcontainer has `shellcheck`, which two gates were skipping without failing (https://github.com/Richard-Lynch/template-core/issues/397). `make ansible-sanity` now checks a collection's `*.sh` files, and fails when ansible-test skips a test because its program is not installed. In every repo, actionlint (`make lint`) now checks the `run:` scripts of your workflows too, so a script of your own may get a finding: fix the script. (#406)

### Security

- **The devkit-core pin is proven before it runs** (https://github.com/Richard-Lynch/template-core/issues/203): GitHub serves a fork's commits through the original repo's URL, so a commit pinned in `.devcontainer/Dockerfile` could have been a fork's. `tools/dev.py` now asks devkit-core that the commit is its release tag's before it builds or starts the dev container, or runs `dk` on the host, and stops if it isn't. An unedited pin needs no change. The first `make` with a new pin needs the network once; the answer is kept in `~/.cache/template-core/devkit-verified`. (#407)

## [2.3.0] - 2026-12-25

Take it with `make update VERSION=v2.3.0` (Renovate opens the PR). A repo without the ansible stack
gets one change: `ARGS=` on the sub-makes in `Makefile` and its stacks' `stack.mk`. If this update
is given `ARGS="-d ..."`, the recipe that takes it is still the old one: when it ends in a pytest
error, the files are updated, and `make check` by itself is the gate.

To add an Ansible collection: `make add-stack STACK=ansible` on a clean tree, then
`docs/template/ansible.md`; after merging, `make repo-apply`.

This release is tagged on the maintenance branch `v2` (v2.2.0 plus these changes), not on main,
whose next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which
renders every combination and runs every end-to-end test.

### Added

- An ansible stack: `stacks` takes `ansible`, which puts an Ansible collection in `ansible/` (or beside one kept at the repo's root, with `ANSIBLE_COLLECTION := .` in `project.mk`) with its gate and its release to Galaxy. `make ansible-check` is its one required check: ansible-lint, ansible-devkit's static gates, `ansible-test sanity` and `units` on each of `ANSIBLE_CORE_VERSIONS`, and the Galaxy build; `make check-core` gains its disclosure gate. `ansible-release.yml` publishes `galaxy.yml`'s version once, and only when the repo sets the variable `GALAXY_PUBLISH`. Add it with `make add-stack STACK=ansible`; a repo without it renders as before. Details: `docs/template/ansible.md`. Backported from main (https://github.com/Richard-Lynch/template-core/pull/380, https://github.com/Richard-Lynch/template-core/pull/386, https://github.com/Richard-Lynch/template-core/pull/391). (#399)

### Fixed

- `make update ARGS=...` no longer ends in an error after a good update (https://github.com/Richard-Lynch/template-core/issues/189): `ARGS` went on to the gate's pytest, which then ran no tests. Every recipe that runs the gate or setup again (`update`, `regenerate`, `upgrade`, `example-off`, `web-example-off`) clears it. The update that takes this release still runs the old recipe: if it fails in pytest, run `make check` by itself. (#398)

## [2.2.0] - 2026-12-24

Take it with `make update VERSION=v2.2.0` (Renovate opens the PR). A repo with the default answers
gets no change but two new keys in `.copier-answers.yml` (`repo_owner`, `codeowners`).

A repo that moved to the organisation code-is-magic runs, once:

```sh
make update VERSION=v2.2.0 ARGS="-d repo_owner=code-is-magic -d codeowners=@code-is-magic/maintainers"
```

Pass both answers: `codeowners` is stored, so it does not follow a later change of `repo_owner`.
REPO.md is a seed, so its `owner:` line stays as it is: edit it by hand. `make bootstrap` still
creates a new repo under your own account whatever `repo_owner` says.

This release is tagged on the maintenance branch `v2` (v2.1.0 plus this change), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which
renders every combination and runs every end-to-end test.

### Added

- A repo names the account it lives under with `repo_owner` (default `Richard-Lynch`) and its code owner with `codeowners` (default `@Richard-Lynch`, or `@<repo_owner>/maintainers` elsewhere). A repo in the organisation code-is-magic (`repo_owner: code-is-magic`) also calls the organisation's copies of the shared workflows at their own tags, extends its Renovate preset and trusts its tags in `zizmor.yml`, all from that one answer; a repo with the defaults renders as before. A repo that moves runs `make update ARGS="-d repo_owner=code-is-magic -d codeowners=@code-is-magic/maintainers"` once. (#394)

## [2.1.0] - 2026-12-13

Take it with `make update VERSION=v2.1.0` (Renovate opens the PR). Then, once, in the repo:

1. After `make update` (or on Renovate's copier PR's branch), run `make docs-index` again and
   commit REPO.md: dk v0.8's `make lint` fails until REPO.md has its required-checks table
   (`<!-- dk:checks -->`), which this inserts after the index. The `dk docs index` inside
   `make update` still runs the old dk of the running container; the next `make` rebuilds the
   devcontainer onto the new one (it also brings `gh`, which the fragments check needs in CI).
   Then `make repo-apply` on the host: a library's settings declare the `no-changelog` label.
2. Python libraries, to switch to changelog fragments (D143): add the seed
   `python/changelog.d/README.md`, with `make update ARGS="-d reseed=[python]"` (it writes the
   python seeds that are missing, so it also restores one you deleted) or by copying it from a
   fresh render. Without it the fragments check stays off.
   `python/CHANGELOG.md` is a seed, so it keeps its old header: edit it by hand if you like (the
   new text says PRs add fragments and `make release-pr` writes the sections). Existing entries
   stay as they are.
3. A library PR that takes this release itself changes template-owned files (and may change
   `pyproject.toml`'s `[project]`): label it `no-changelog`, or add a fragment.
4. From then on, a PR that changes the package adds a fragment (`make fragment TYPE=fixed
   TEXT="..."`) instead of bumping `[project].version` or adding a CHANGELOG section, and a
   release is `make release-pr` on the host, then merging that PR.

### Added

- **REPO.md lists the required checks** (#116, D141): the `dk:checks` block (each required status
  check, its ruleset, workflow and the make target that runs it locally) is generated by
  `make docs-index` and checked by `make lint`.
- **drift.yml's `rulesets` job** (#116, D142): weekly (and on demand), with the workflow's
  read-only token, it compares GitHub's rulesets with `.github/rulesets/` and fails on a required
  check that never reported on main's newest commit. It reports only: `make repo-apply` fixes it.
- **Changelog fragments and the release PR for python libraries** (#117, D143, D144):
  `python/changelog.d/` (seeded README), `make fragment TYPE= TEXT=`, `make release-pr` (host), and
  the fragments check in `make check-core`. A library's core workflow re-runs on label changes, and
  Renovate's PRs carry the `no-changelog` label, which a library's `repo-settings.json` declares
  (`make repo-apply` creates it). Lifecycle L16 and the `template-release` skill.
- **`gh` in the dev image** (D145): pinned by version and per-architecture sha256. In CI the
  fragments check finds the PR of the merge commit under test through it, with the gate's token.
- **workflows-python v4.0.0, and the CI callers grant `pull-requests: read`** (D145): v4's gate
  job asks for it (the fragments check reads a private repo's PR), and a reusable job may hold no
  more than its caller grants, so `core.yml` and `python.yml` grant it in this same release. A repo
  whose own workflows call workflows-python v4 must grant it there too.

### Changed

- **devkit-core v0.8.1** (94823e3): `dk repo checks`, `dk repo check --rulesets-only --contexts`,
  the REPO.md checks block, and `dk release fragment|prepare|pr|check-fragments` (which finds the
  PR through gh in the devcontainer CI job).
- **Node toolchain** updated (#112, Renovate).

### Fixed

- The worker and worker-ping wait until procrastinate's migrations reach its head, so a worker
  started mid-migration no longer crashes (#105, #135).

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
