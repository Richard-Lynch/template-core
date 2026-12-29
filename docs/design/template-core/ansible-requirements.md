# Ansible collections: what they rely on, and where it lives now

The requirements behind the ansible stack (`template/ansible/`,
https://github.com/Richard-Lynch/template-core/issues/45), taken from a survey on 2026-12-24 of
ansible-devkit v0.7.1 (what every collection pins) and the eight collections
`Richard-Lynch/ansible-collection-{common,home,monitoring,network,proxmox,services,storage,workstation}`.
The parity checklist it answers is
https://github.com/Richard-Lynch/IaaC/issues/1189#issuecomment-7921388825.

All eight are namespace `richard_lynch`, `requires_ansible >=2.19.0`, Python 3.12, on GitHub-hosted
runners only (services too: its `role-boot.yml` says "never a self-hosted one"), with `galaxy.yml`
at the repo's root and three thin callers of ansible-devkit's reusable workflows.

**Place** is one of: **stack** (template-core's ansible stack, built), **core** (template-core
already gives it to every repo), **collection** (stays the collection's own file or workflow),
**open** (not replaced yet: ansible-devkit stays until it is), **dropped**.

| # | Capability | Used by | Today | Place |
| --- | --- | --- | --- | --- |
| 1 | Collection layout and identity (`galaxy.yml`, `meta/runtime.yml`, roles, plugins) | all 8 | devkit's copier template | **stack**: seeded in `ansible/`; namespace and name are their own answers, not the GitHub owner. A root-layout collection sets `ANSIBLE_COLLECTION := .` |
| 2 | ansible-lint (`.ansible-lint`, profile production) | all 8 | collection file; not run in CI | **stack**: `make ansible-lint`, in the gate |
| 3 | `ansible-test sanity`, with `tests/sanity/ignore-*.txt` | all 8 (ignores: 6) | devkit `reusable-ci` | **stack**: `make ansible-sanity`, with the image's `shellcheck`; a test skipped for want of its program fails (D194) |
| 4 | `ansible-test units` over `tests/unit` | 6 (not storage, workstation) | devkit `reusable-ci` | **stack**: `make ansible-test` (nothing to run without the directory), on the devcontainer's Python and on the managed hosts' (`ANSIBLE_PYTHONS`: 3.11 to 3.13, D197), where sanity's compile and import tests run too. **Dropped**: 3.9 and 3.10, which no managed host has |
| 5 | Galaxy dependencies installed beside the collection from `galaxy.yml` ranges | 7 (common is depended on by 6) | devkit `reusable-ci` | **stack**: `collection.py` installs them for every check |
| 6 | ansible-core matrix 2.19, 2.20, 2.21 | all 8 | devkit `reusable-ci` input | **stack**: `ANSIBLE_CORE_VERSIONS`, a declared list sanity and the unit tests run on. One entry (2.21, what the callers run); a second for the length of a move, in one line of `project.mk`, then removed (expand and contract, D189). **Dropped**: a standing three-version matrix |
| 7 | One stable required check | all 8 (`ci / gate`) | devkit `reusable-ci` | **stack**: `ansible / make ansible-check (devcontainer)` in `ci-ansible.json`, beside the core's |
| 8 | Build the Galaxy tarball, with a digest | all 8 | devkit `reusable-release` | **stack**: `make ansible-build`, in the gate and the release. A root-layout collection names the helpers it ships from `tools/` in `ANSIBLE_INCLUDE` (D213) |
| 9 | Release on a version change only (R1, R2): version from `galaxy.yml`, notes from `CHANGELOG.md` | all 8 | devkit `reusable-release` | **stack**: `ansible-publish.yml`, to the destinations the repo answered yes to (D211); an unchanged version releases nothing |
| 10 | Publish to Galaxy once, and check Galaxy serves the built tarball | all 8 | devkit `reusable-release` (`GALAXY_API_KEY` in the `release` environment) | **stack**: `publish-galaxy` job, the same `release` environment and secret names, no repository code; off until `publish_galaxy_ansible` (D211) |
| 11 | Tag and GitHub release with the tarball | all 8 | devkit `reusable-release`, tag made by a release App | **stack**: the tag first, then `publish-github` beside the Galaxy job (D211), with the release App's token when the `release` environment has one (`RELEASE_APP_ID`, `RELEASE_APP_PRIVATE_KEY`), else the job's own |
| 12 | Separate version and tag beside another released module | none yet (service repos to come) | not supported (one root kind) | **stack**: tag `ansible-v<version>` beside a python library; image plus collection is **open** |
| 13 | Secrets scan of every commit | all 8 | devkit `reusable-disclose` (gitleaks, trufflehog) | **core**: gitleaks in `make check-core`. **Dropped**: trufflehog |
| 14 | Estate disclosure rules (private addresses, MACs, emails, `op://`), `.disclose-allow` | all 8 | devkit `reusable-disclose` | **stack**: `make ansible-disclose`, in `make check-core` (the core's job has every commit). The same scanner (`devkit disclose`, a locked tool), over what the branch adds to `main`, with `.disclose-allow` read from `main`. Its gitleaks pass runs too. **Changed**: the scanner is the one the PR's lock pins, not the base's (`ansible/uv.lock` is reviewed like any file). The template's own placeholder is no reference any more (D188) |
| 15 | Ansible static gates (`devkit check all`, 18 checks, `devkit.toml` skips) | all 8 | devkit `reusable-ci` | **stack**: `make ansible-gates`, in the gate: the eleven checks of Ansible content (table below), over the collection's files only, with its `devkit.toml`. **Dropped**: seven (table below) |
| 16 | Workflow lint and runner guards (actionlint, fork guard, lab triggers) | all 8 | devkit `reusable-ci` | **core**: actionlint (with the image's `shellcheck` on `run:` scripts, as on a GitHub runner, D194) and zizmor hooks, `runner-guards.yml` |
| 17 | Role argument specs generated from `meta/argument_specs.py` (`devkit argspec`) | roles in all 8 | devkit CLI, run by hand | **open**: generated files are committed, so nothing breaks; the generator stays in ansible-devkit |
| 18 | Molecule scenarios (92, `driver: default` on localhost) | all 8 | collection files; **no CI runs them** (https://github.com/Richard-Lynch/IaaC/issues/409) | **collection**: not in the stack until something runs them |
| 19 | Real-service boot test (`role-boot.yml`, `tests/boot`) | services | the collection's own workflow | **collection**: stays as it is |
| 20 | Local entrypoints (`make test`, `lint`, `deps-install`, `hooks-install`) | 7 (not services) | devkit Makefile and hooks | **core** and **stack**: `make check`, `make ansible-*`, `.githooks/` |
| 21 | Renovate (shared preset, `galaxy.yml` dependency ranges) | all 8 | devkit preset | **core**: the fleet preset. **stack**: the regex manager for `galaxy.yml` dependencies, in `renovate.json5` (ranges are widened, never auto-merged) |
| 22 | Template updates reach every collection | none (no `.copier-answers.yml`, https://github.com/Richard-Lynch/IaaC/issues/417) | devkit copier template, never re-applied | **core**: `make update`, Renovate's copier PR, the drift workflow |
| 23 | `devkit conform` (repo shape rules) | none in CI | devkit CLI | **dropped**: owned files and the contract tests hold the shape |
| 24 | `export.manifest`, `configured_roles.txt`, `deps-baseline.json` | all 8 / 3 | read by devkit checks | **collection**: `devkit.toml` and `deps-baseline.json` are read by row 15's gates where they are; the other two are the publisher's |

## Where ansible-devkit's gates went (rows 14 and 15)

Their home is the stack: its make targets run them, in the two jobs every collection already has,
and no workflow of ansible-devkit is called. The checks themselves stay ansible-devkit's code, a
tool locked in `ansible/uv.lock` at the fleet's `ansible_devkit_ref`, as the core's
`runner-guards.yml` already runs two of them (D148). They were not copied: they are some 6,000
lines with their own suites, they need PyYAML and Jinja (devkit-core is stdlib only), and a second
copy would drift from the first. So ansible-devkit's workflows, template, Makefile and hooks can
go once the collections are converted; its checks can move in one step later
(https://github.com/Richard-Lynch/template-core/issues/384).

| ansible-devkit check | Now | Why |
| --- | --- | --- |
| `silent-guards`, `diff-leak`, `molecule-verify`, `dependencies`, `inventory-strict`, `rootfs-seal`, `vendored-secrets`, `agent-tree-writes`, `no-tracked-ignored`, `defaults-resolved`, `regex-anchors` | `make ansible-gates` | checks of roles, plugins and scenarios, which nothing else in the stack does |
| `workflow-fork-guard`, `lab-triggers` | dropped from the stack | the core's `runner-guards.yml` runs both on every repo (row 16) |
| `ha-restart-validated`, `traps-are-checked`, `docs-drift`, `ci-covers-hook-tests` | dropped | all eight collections skip them in `devkit.toml`: they check an estate repo's Home Assistant plays and rulebook, and ansible-test runs every unit test |
| `boundary-lint` | dropped | all eight configure no pattern, so it checks nothing |
| trufflehog (disclosure) | dropped | row 13: gitleaks runs twice, in the core's gate and in the disclosure gate |

The gates run over the collection's own files. Beside a collection at the repo's root, the
template's files are left out: the core's hooks (zizmor, hadolint, actionlint) check those, and no
baseline or exclude names them (D188). That takes all of `.github/` and `project.mk` with them, a
collection's own workflow included (row 19): zizmor holds its action pins, and nothing holds an
ad-hoc install written there (https://github.com/Richard-Lynch/template-core/issues/385).

## How the Pi collection retires its own builder

https://github.com/code-is-magic/ansible-collection-pi was not one of the eight. It builds a complete
operator archive with a script of its own, because the stack left out `tools/`, where two files its
controller needs and one its deployment check imports live. Compared on 2026-12-29, at its `main`, with the
three named: the stack's build then holds all that the script's does, except `tools/benchmark.py`,
`tools/check.py` and `tools/role_tests.py`. It holds 13 files more, all for development.

1. Take a release of template-core with `ANSIBLE_INCLUDE`, with `publish_github_ansible` on, and run
   `make repo-apply` before the merge.
2. In `project.mk`: `ANSIBLE_INCLUDE := tools/namespace.py tools/deploy_callbacks/demo_deployment.py
   tools/collection.py`. Add `tools/benchmark.py` if operators are to run it from the archive
   (`docs/operator.md` tells them of it); the other two only check the checkout.
   Named files are under the gate too. Tried on a copy of the repo: lint, the static gates and the build
   pass; `make ansible-sanity` fails on 91 formatting findings (pep8), in `tools/collection.py`. Format it.
3. In `galaxy.yml`'s `build_ignore`, add `"*/PURPOSE.md"`, `.ansible-lint`, `tests/sanity` and `ui/.gitignore`.
4. Drop the building half of `tools/collection.py`. Keep `PREFIX` and `tooling`, which `deploy.py` and a test
   import, but `tooling` has to leave out the scripts that step 2 does not name: `deploy.py` refuses to run
   when a file it expects is not installed. Keep its check of the installed files, over the tarball of
   `make ansible-build`. Then `collection-release` and its step in `check.yml` go.
5. `v1.0.0` stays as it is. Its tag is at an older commit, so nothing is published again: the first release
   built this way is the next version. That release, and any pin to it, is its owner's to approve.

## What is open, in one place

1. Row 12: a service repo's image beside its collection.
2. Row 17: the argspec generator stays in ansible-devkit (generated files are committed).
3. Rows 14 and 15: the checks' code is still ansible-devkit's, as a pinned tool
   (https://github.com/Richard-Lynch/template-core/issues/384).
4. Smaller follow-ups of rows 6, 14, 15 and 21:
   https://github.com/Richard-Lynch/template-core/issues/385.
