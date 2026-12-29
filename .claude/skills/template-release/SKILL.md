---
name: template-release
description: Release a new template-core version (tag vX.Y.Z on a green main) so Renovate opens copier PRs in every generated repo. Use when the user asks to release, tag or publish template-core.
user-invocable: true
disable-model-invocation: true
allowed-tools:
  - Bash(make release-pr-dry-run)
---

# Release template-core (L8)

Feature PRs never bump the version: each adds a fragment to `changelog.d/` (`make fragment`, D146).
A release is a release PR, a full run of CI on its merge, then the tag. `make release-pr`,
`make full-run` and `make release` run on the host (they act on GitHub as you), so the user
approves each acting run.

1. `make release-pr-dry-run`: the version the fragments call for and the section it would
   write. Confirm the version with the user (patch: fixes; minor: new options or pins; major: a
   removed or renamed owned file, or anything that breaks a generated repo; `breaking` and
   `removed` fragments make it a major). Until v3 every release is a 2.x, breaking or not (D212).
2. `make release-pr`: it rebuilds `release/next` from origin/main (force-push), bumps
   `[project].version`, writes the CHANGELOG section, deletes the fragments, runs `uv lock` and
   opens or updates the PR. Add the "Take it with `make update VERSION=vX.Y.Z`" line and any
   upgrade steps as a commit on that branch (a rerun drops them); merge the PR once green.
3. `make full-run`: every combination and every end-to-end test on main's newest commit (D156). Wait
   for it to pass. If the nightly run already passed on that commit, it says so and starts nothing.
   It also runs every failed run on that commit again: `dk release tag` wants them all green, an
   older nightly run and the nightly report too.
4. `make release-dry-run VERSION=vX.Y.Z` on that main: it refuses unless it is on `main`,
   the tree is clean and up to date with origin, that commit's full run and every other CI run on
   it passed, VERSION is
   newer than the last tag and matches `[project].version`, and the bump is big enough (a file
   removed from `template/` since the last tag needs a major, unless `.github/release-rules.json`
   names it, as D212 has it until v3).
5. `make release VERSION=vX.Y.Z`: the annotated tag is pushed; Renovate opens a copier PR in every
   generated repo, whose CI decides.
