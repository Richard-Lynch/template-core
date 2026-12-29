# Changelog fragments (template-core's own)

A PR that changes what generated repos receive (`template/**` or `copier.yml`, the `shipped` globs
of `.github/release-rules.json`) adds one file here instead of editing `CHANGELOG.md` or
`[project].version`, so PRs merge in any order without conflicts (D146).

Add one with `make fragment TYPE=<type> TEXT="<one line for a generated repo's maintainer>"`. It
writes `<slug>.<type>.md`, the slug taken from the branch name (`ARGS="--slug name"` picks
another). The body is the bullet's text; the release adds the PR number.

| Type         | For                                            | Bumps                      |
| ------------ | ---------------------------------------------- | -------------------------- |
| `breaking`   | a change a generated repo must act on          | major                      |
| `removed`    | a template file or option taken away           | major                      |
| `added`      | a new option, target, layer or file            | minor                      |
| `deprecated` | something that will go                         | minor                      |
| `changed`    | a change in existing behaviour or a pin        | patch                      |
| `fixed`      | a bug fix                                      | patch                      |
| `security`   | a vulnerability fixed                          | patch                      |
| `notes`      | plain-language notes (extra; not collected)    | none: it needs a typed one |

**Until v3 every release is a 2.x** (D212): don't use `breaking` or `removed`, which would make it a
major. Pick `added` or `changed`, and say in bold what a repo has to do. A template file that is
removed or renamed is named by its old path under `template_owned` in `.github/release-rules.json`,
or `make release` refuses.

`make check` fails a PR that changes a shipped path without a fragment, or that edits
`[project].version` or a CHANGELOG version heading outside a `release/*` branch. When generated
repos see no change, label the PR `no-changelog` instead; Renovate's PRs carry it.

To release (L8), `make release-pr` on the host opens or updates the one release PR, `release/next`:
it bumps the version by the strongest fragment, writes the CHANGELOG section, deletes the
fragments and refreshes uv.lock. Add the section's "Take it with `make update VERSION=vX.Y.Z`" line
and any upgrade steps as a commit on that branch (a rerun of `make release-pr` rebuilds it from
origin/main and drops them), merge it once green, then `make release VERSION=vX.Y.Z` tags it.
