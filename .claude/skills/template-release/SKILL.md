---
name: template-release
description: Release a new template-core version (tag vX.Y.Z on a green main) so Renovate opens copier PRs in every generated repo. Use when the user asks to release, tag or publish template-core.
user-invocable: true
disable-model-invocation: true
---

# Release template-core (L8)

`make release` runs on the host (it tags and pushes as you), so it is never pre-approved: the user
approves each run. It refuses unless it is on `main`,
the tree is clean and up to date with origin, the last CI run on that commit passed, VERSION is
newer than the last tag, and the bump is big enough: a file removed from `template/` since the
last tag needs a major.

1. `make release VERSION=vX.Y.Z ARGS=--dry-run`: the checks and the changes since the last tag.
2. Confirm the version with the user (patch: fixes; minor: new options or pins; major: a removed or
   renamed owned file, or anything that breaks a generated repo). Pre-stable, breaks are allowed (D67).
3. `make release VERSION=vX.Y.Z`: the annotated tag is pushed; Renovate opens a copier PR in every
   generated repo, whose CI decides.
