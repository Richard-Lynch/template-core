---
name: fleet-scan
description: >-
  Health-check every repo in the template fleet (main's CI, waiting Renovate PRs, template
  version, GitHub settings drift, secrets in history). Use when the user asks how the fleet is
  doing or for a periodic sweep.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make fleet-status:*)
  - Bash(make repo-check:*)
---

# Scan the fleet (F7)

1. `make fleet-status`: verifies account and token access, discovers repos on GitHub and reports
   each default branch tip's CI, open Renovate PRs, and the template version against the newest
   tag where answers name template-core.
2. For a repo it flags, in that repo's checkout: `make repo-check` (GitHub rulesets and settings
   against `.github/`); fix with `make repo-apply` only with the user's agreement.
3. Secrets in history are each repo's CI gitleaks scan (#27): a red one is fixed in that repo.
4. Summarise what needs action, by repo.
