---
name: fleet-pins
description: Find workflows in the fleet that call an own repo (workflows-*, config-renovate) by a floating tag or branch instead of an exact version, before floating tags are deleted. Use when auditing pins or retiring floating tags (workflows-python#13).
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make fleet-pins:*)
---

# Keep pins exact (F6)

Pins are exact tags or commit SHAs, bumped by Renovate (OD-6; the template's own callers: SHAs, D222). `make fleet-pins` lists every
`uses: Richard-Lynch/...@ref` in a fleet repo's workflows whose ref is a floating tag (`v3`) or a
branch, with the file and line. Fix each in its repo (a template-owned workflow: through a
template release; a tool repo's own: a PR there). When it prints nothing, the floating tags can be
deleted from the tool repos.
