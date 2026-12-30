---
name: fleet-propagate
description: Follow a tool or template-core release through the fleet until every repo has it (Renovate pin PR in template-core, a template release, copier PRs in generated repos). Use after any release, or when the user asks whether the fleet is up to date.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make fleet-status:*)
  - Bash(make fleet-status-strict:*)
---

# Propagate a release (F2)

1. A tool release (F1): template-core's Renovate opens a grouped pin PR; its CI runs the tiers and
   it automerges on green. One that moves `workflows_ref` or `workflows_web_ref` is red until you
   commit `make dogfood` on its branch: it fetches the workflows at the new tag (D177). It also
   moves the release's commit, which `make check` has GitHub confirm (`template-pins`, L17). Then release template-core (`template-release`, L8).
2. A template-core release: Renovate opens a copier PR in every generated repo; each repo's CI
   decides. A red one is fixed in that repo, or reported as friction (L14) if the template caused it.
3. `make fleet-status` until every generated repo shows `current` and no Renovate PR is waiting
   (`make fleet-status-strict` fails while anything is behind or red).
