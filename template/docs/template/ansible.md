# The ansible stack (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

How the ansible stack (`ansible/`: one Ansible collection) is checked, built and released.

## Running it

- The collection is `ansible/`: `galaxy.yml` (its namespace, name, **version** and dependencies),
  `meta/runtime.yml`, `roles/`, `plugins/`, `tests/unit/`. All of it is yours.
- `make setup` installs the tools (ansible-core, ansible-lint) from `ansible/uv.lock` into their
  own venv (commit the lock, like `python/uv.lock`). `make ansible-add ARGS="--dev <tool>"` adds
  one; `make ansible-upgrade` moves them inside the cooldown.
- `make ansible-check` (part of `make check`, and CI's one ansible job) is:

  | Target | What runs |
  | --- | --- |
  | `make ansible-lint` | ansible-lint with your `.ansible-lint` |
  | `make ansible-sanity` | `ansible-test sanity` (your `tests/sanity/ignore-*.txt` apply) |
  | `make ansible-test` | `ansible-test units` over `tests/unit/`; nothing without it |
  | `make ansible-build` | `ansible-galaxy collection build` into `ansible/dist/`, with its sha256 |
  | `make ansible-release-notes` | `CHANGELOG.md` has the section of `galaxy.yml`'s version |

- ansible-test only works inside `ansible_collections/<namespace>/<name>/`, so each target runs on
  a copy of the files git knows (tracked, and new files it does not ignore) under
  `/tmp/ansible-workspace`, with the collections `galaxy.yml` depends on installed beside it from
  Galaxy. A file `.gitignore` lists is not checked and not built.
- The checks run on one ansible-core, the locked one, and on the devcontainer's Python.

## Releasing

A release is a merged change to `version` in `galaxy.yml`:

1. In one PR, change `version` and add its `## [x.y.z]` section to `CHANGELOG.md` (the release's
   notes; the release fails without it).
2. On the push to main, `ansible-release.yml` asks whether the tag of that version has a GitHub
   release. If it has, nothing happens: an unchanged version is never published again.
3. If not, it builds the tarball in the devcontainer, publishes it to Galaxy, checks that Galaxy
   serves exactly that tarball, then creates the tag and the GitHub release with the tarball.

The tag is `v<version>`; in a repo that also releases a python library, `ansible-v<version>`, so
each module has its own version, tag and release.

**Publishing is off until you turn it on.** Until then the run stops after the build and keeps
the tarball as the run's `collection` artifact. To turn it on:

1. `make repo-apply` (it creates the `galaxy` environment, deployable from main only).
2. Put the Galaxy API token of the namespace's owner in 1Password, then set it as the `galaxy`
   environment's secret `GALAXY_API_KEY`.
3. Set the repo's Actions variable `GALAXY_PUBLISH` to `true`.

The publishing job is the only one that reads the secret, and it runs no code from the repo.
After a failure, use **Re-run failed jobs** on that run: a version Galaxy already has is not
uploaded twice, and the run still holds the tarball it built. A new build of the same version has
another sha256 (the build is not reproducible), so a fresh run stops at "Galaxy serves ..., this
run built ..." rather than release a tarball Galaxy does not serve; if the first run's artifact is
gone, release the next patch version.

## A collection with galaxy.yml at the repo's root

A collection that predates this stack keeps `galaxy.yml`, `roles/` and `plugins/` at the root. It
takes the stack as it is and says where the collection is, in `project.mk`:

```make
ANSIBLE_COLLECTION := .
```

Then delete the example collection (`ansible/galaxy.yml`, `meta/`, `roles/`, `plugins/`, `tests/`,
`README.md`, `CHANGELOG.md`, `.ansible-lint`: seeds, never written again) and add the stack's own
files to the root `galaxy.yml`'s `build_ignore` (`ansible`, `make`, `tools`, `docs`, `logs`,
`data`, `Makefile`, `project.mk`, `compose.yaml` and the dot-directories).

## Rules for agents

- Change the version only to release, and always with its `CHANGELOG.md` section.
- Roles declare their arguments in `meta/argument_specs.yml`; modules and plugins carry their
  documentation, which `make ansible-sanity` checks.
- A sanity failure is fixed, or ignored in `tests/sanity/ignore-<ansible-core version>.txt` with
  the reason as a comment.
- Dependencies on other collections are ranges in `galaxy.yml` (`">=1.0.0,<2.0.0"`), never a
  `requirements.yml` only CI reads.
