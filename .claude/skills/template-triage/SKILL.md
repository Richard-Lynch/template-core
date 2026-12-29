---
name: template-triage
description: Triage the template friction generated repos report on template-core (issues labelled `friction`), group them by cause into fixes, and see the fixes released back to the reporting repos. Use when the user asks to triage friction, look at what the fleet reports, or plan the next template fixes.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make friction-triage:*)
  - Bash(make friction-triage-json:*)
  - Bash(make fleet-status:*)
---

# Triage template friction (L15, F5)

Generated repos report template problems with `make friction` (their `template-friction` skill):
one issue per cause, labelled `friction`, with a comment per further repo that hits it.

1. `make friction-triage`: the open friction issues grouped by layer and by path, most-reported
   first (`make friction-triage-json` for the grouping as data).
2. Group the issues that share a cause, and for each group decide with the user: fix it in
   template-core (or in devkit-core / a `workflows-*` repo, if the path or output points there),
   or close it with the reason (works as designed, a project problem) and how the repo should
   proceed.
3. Fix each group in one PR whose body says `Fixes #n` for every issue in it, with a test that
   reproduces the report (the gate rule: a template change is exercised by a rendered-project test).
4. Release (`template-release`, `make release VERSION=`): it comments the version on every friction
   issue closed since the previous tag, so each reporting repo knows to `make update`.
5. Follow it to the reporters (F5): `make fleet-status` until the repos that reported each fixed
   issue show `current` (or their copier PR is merged).
