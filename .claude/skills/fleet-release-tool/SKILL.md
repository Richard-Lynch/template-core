---
name: fleet-release-tool
description: Release a tool repo template-core pins (devkit-core, workflows-python, workflows-web, config-renovate) or template-core itself, so the fleet picks it up. Use when the user asks to release, tag or ship one of those repos.
user-invocable: true
disable-model-invocation: true
---

# Release a tool repo (F1)

Every tool repo and template-core release the same way: `make release` on the host, which tags
a green, clean `main` with devkit-core's `dk release tag` (with self-pins, in two passes).

1. In template-core, `make release-dry-run VERSION=vX.Y.Z`; in another tool repo,
   `make release VERSION=vX.Y.Z ARGS=--dry-run`. The preview shows the checks and what
   ships since the last tag. It refuses a release with nothing shipped: a repo releases only when
   what its consumers receive changes (OD-10), so a template update merged into a tool repo never
   triggers one, and the fleet has no update cycles.
2. Agree the version with the user: patch for fixes, minor for additions, major for a removal or
   a break.
3. `make release VERSION=vX.Y.Z` (it asks for approval: it pushes a tag). Then propagate it (F2,
   the `fleet-propagate` skill).
