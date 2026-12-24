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
| 3 | `ansible-test sanity`, with `tests/sanity/ignore-*.txt` | all 8 (ignores: 6) | devkit `reusable-ci` | **stack**: `make ansible-sanity` |
| 4 | `ansible-test units` over `tests/unit` | 6 (not storage, workstation) | devkit `reusable-ci` | **stack**: `make ansible-test` (nothing to run without the directory) |
| 5 | Galaxy dependencies installed beside the collection from `galaxy.yml` ranges | 7 (common is depended on by 6) | devkit `reusable-ci` | **stack**: `collection.py` installs them for every check |
| 6 | ansible-core matrix 2.19, 2.20, 2.21 | all 8 | devkit `reusable-ci` input | **open**: the stack checks on the one locked ansible-core (https://github.com/Richard-Lynch/template-core/issues/45) |
| 7 | One stable required check | all 8 (`ci / gate`) | devkit `reusable-ci` | **stack**: `ansible / make ansible-check (devcontainer)` in `ci-ansible.json`, beside the core's |
| 8 | Build the Galaxy tarball, with a digest | all 8 | devkit `reusable-release` | **stack**: `make ansible-build`, in the gate and the release |
| 9 | Release on a version change only (R1, R2): version from `galaxy.yml`, notes from `CHANGELOG.md` | all 8 | devkit `reusable-release` | **stack**: `ansible-release.yml`; an unchanged version releases nothing |
| 10 | Publish to Galaxy once, and check Galaxy serves the built tarball | all 8 | devkit `reusable-release` (`GALAXY_API_KEY` in the `release` environment) | **stack**: `publish` job, `galaxy` environment, no repository code; off until `GALAXY_PUBLISH` is `true` |
| 11 | Tag and GitHub release with the tarball | all 8 | devkit `reusable-release`, tag made by a release App | **stack**: `github-release` job with the job's own token, after Galaxy has it. **Dropped**: the release App (the python library's release has none either) |
| 12 | Separate version and tag beside another released module | none yet (service repos to come) | not supported (one root kind) | **stack**: tag `ansible-v<version>` beside a python library; image plus collection is **open** |
| 13 | Secrets scan of every commit | all 8 | devkit `reusable-disclose` (gitleaks, trufflehog) | **core**: gitleaks in `make check-core`. **Dropped**: trufflehog |
| 14 | Estate disclosure rules (private addresses, MACs, emails, `op://`), `.disclose-allow` | all 8 | devkit `reusable-disclose` | **open**: no equivalent; keep `disclose.yml` on a public collection |
| 15 | Ansible static gates (`devkit check all`, 18 checks, `devkit.toml` skips) | all 8 | devkit `reusable-ci` | **open**: no equivalent; they need a home before ansible-devkit can go |
| 16 | Workflow lint and runner guards (actionlint, fork guard, lab triggers) | all 8 | devkit `reusable-ci` | **core**: actionlint and zizmor hooks, `runner-guards.yml` |
| 17 | Role argument specs generated from `meta/argument_specs.py` (`devkit argspec`) | roles in all 8 | devkit CLI, run by hand | **open**: generated files are committed, so nothing breaks; the generator stays in ansible-devkit |
| 18 | Molecule scenarios (92, `driver: default` on localhost) | all 8 | collection files; **no CI runs them** (https://github.com/Richard-Lynch/IaaC/issues/409) | **collection**: not in the stack until something runs them |
| 19 | Real-service boot test (`role-boot.yml`, `tests/boot`) | services | the collection's own workflow | **collection**: stays as it is |
| 20 | Local entrypoints (`make test`, `lint`, `deps-install`, `hooks-install`) | 7 (not services) | devkit Makefile and hooks | **core** and **stack**: `make check`, `make ansible-*`, `.githooks/` |
| 21 | Renovate (shared preset, `galaxy.yml` dependency ranges) | all 8 | devkit preset | **core**: the fleet preset. **Open**: the regex manager for `galaxy.yml` dependencies |
| 22 | Template updates reach every collection | none (no `.copier-answers.yml`, https://github.com/Richard-Lynch/IaaC/issues/417) | devkit copier template, never re-applied | **core**: `make update`, Renovate's copier PR, the drift workflow |
| 23 | `devkit conform` (repo shape rules) | none in CI | devkit CLI | **dropped**: owned files and the contract tests hold the shape |
| 24 | `export.manifest`, `configured_roles.txt`, `deps-baseline.json` | all 8 / 3 | read by devkit checks | **collection**: go with row 15 |

## What is open, in one place

1. Rows 14 and 15 are the reason ansible-devkit cannot be retired yet: its disclosure rules and its
   static gates have no other home.
2. Row 6: one ansible-core, not three.
3. Row 12: a service repo's image beside its collection.
4. Rows 17 and 21: the argspec generator and Renovate's `galaxy.yml` manager.
