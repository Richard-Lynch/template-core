# 9. Skills, lifecycles and scorecards

> **Owner decision (2026-12-08/09):** The owner overrode the live-state option in 9.6: CI converges repo settings in v3 (F5 = a), not "the PR fails until `repo-apply` is run". The credential is a new GitHub App, `template-fleet-settings`, made with the owner's existing GitHub App tooling and created by the owner (agenda Q16 = a, 2026-12-13); the required check becomes one `gate` job (Q17 = a). The rest is accepted; evals are v4. See [entities.md §14](../entities.md).

## Questions

1. What makes a skill "consistent, measured, validated and enforced" (§13)?
2. How do lifecycles make manual steps outside the repo explicit?
3. Which lifecycles are missing, and what are the naming fixes?
4. How does taking a template release complete itself, so that no follow-up step is left to a person (owner, 2026-12-07)?

## Context

The current skills are `template-clean`, `-db-migrations`, `-deps`, `-docs`, `-friction`, `-module`, `-stack`, `-update` and `-web`. There's no `template-python` skill: python's lifecycles are spread over three skills ([matrix-review.md](../matrix-review.md), peer asymmetries).

The PyPI trusted-publisher setup is mentioned only in template-core's own README. A generated library's README omits it, and the first release fails with an opaque OIDC error.

These lifecycles are missing although their targets exist:
- upgrading dependencies;
- developing locally;
- changing an answer after creation;
- the worker;
- releasing a library;
- adding or removing a service or capability;
- fleet: adding a tool repo, and retiring a repo.

## Options

- **9.1 Skill scorecard criteria (D = tested), recommended set:**
  - (D) one skill per entity: `template-<l>`, plus `template-<s>-<v>` for bindings;
  - (D) the frontmatter `name` matches the directory, and the description says when to use it;
  - (D) every lifecycle it drives names it, and it names those lifecycle IDs;
  - (D) every `make` target it mentions exists in the manifest;
  - (D) `ask` targets are never pre-approved;
  - (D) `new-*` lifecycles end with `make scorecard`;
  - (R) it follows the shared section order: when, steps, verify, out-of-band.

  For "measured", the options are:
  - a. **Scorecard only in v3; skill evals with `claude plugin eval` in v4 (recommended).**
  - b. Evals in v3.
- **9.2 Out-of-band steps.**
  - a. **A lifecycle `out_of_band` field (recommended).** Each entry has `what`, `where` (a URL template), the `values` (derived from the answers) and a `check` target where one is possible. The skill, the docs and `bootstrap`'s final message render these entries. First entries:
    - PyPI and TestPyPI trusted publishers, with `make python-pypi-setup` printing the filled-in form values and checking the name is free;
    - installing the Renovate app;
    - the GitHub Pages source for docs.
  - b. Prose in each skill. That's the status quo, and the steps get lost.
- **9.3 Missing lifecycles:** add every one listed in Context as scripted, or as a checklist where no target exists. Recommended.
- **9.4 The `deps` rename.** Module dependencies take a different name from package dependencies:
  - a. **`module-deps` and `module-deps-sync`, with the skill folded into `template-module` (recommended).** This matches `module` and `module-remove`.
  - b. `uses`.
- **9.5 Peer gaps:** web gets an `integration` module kind and `web-test-live`; python gets a `template-python` skill. Recommended, in v3.

## Self-completing template updates (owner, 2026-12-07)

**The problem.** v2.0.5's worker fix needs `make setup` once after the update: until then the worker waits for a marker that only setup writes. F3 needs `make repo-apply` before a PR that changes rulesets can merge. Today the CHANGELOG and the `template-update` skill tell a person to do both, and nothing checks either.

**The owner's rule:** CI/CD handles every step a template update implies. A Renovate update PR does not pass while any such step is outstanding.

**Proposal:**
- Every step after an update is declared by the template, alongside each release's CHANGELOG entry, as one of two kinds:
  - **Derived:** CI reruns it and fails if the tree changes. Examples: `make setup`'s lockfiles, `make dogfood`, regenerated docs and indexes, `make update`'s own re-render.
  - **Live state:** CI checks it and fails until someone applies it. Examples: `make repo-check` for rulesets, settings and environments; the out-of-band steps from 9.2.
- **Runtime state never needs a manual step.** Whatever depends on the install (the worker's `.synced` marker, the venv) is rebuilt by the devcontainer's own start (`postCreate`/`postStart` run `make setup`) or derived when it's checked. So taking v2.0.5 needs no human step. Any fix that would need one is redesigned so that it doesn't.
- **The update PR's gate** runs `make check` plus a new `make update-check`: it reruns the derived steps with `--check` (no diff allowed) and runs `make repo-check`. A ruleset change then fails visibly with "run make repo-apply" instead of blocking the merge silently. Renovate's automerge (#111's scope) then stays safe.
- **Live-state steps can't be applied by CI without an admin token.** Options: (a) the PR fails until the owner runs `make repo-apply`, as now but enforced; (b) a CI job with an admin token applies the settings on merge (#111, after v3). **Recommendation:** (a) in v3, (b) with #111.


9.1 with evals in v4 (a); 9.2a; 9.3; 9.4a; 9.5. All of it is v3, apart from evals.

## What it changes

- `lifecycles.toml` gains `out_of_band` and about 9 rows.
- Skill layout: `template-python` is added; `template-deps` is folded into `template-module`; `template-db-migrations` becomes `template-python-db`.
- New target: `python-pypi-setup`.
- `bootstrap` prints the outstanding out-of-band steps.
- New scorecard rows for skills.

## Decide

1. Skill criteria as listed? Yes, or edit them. Evals: **a** (v4) or b (v3)?
2. Out-of-band steps: **a** (an `out_of_band` field plus a check target) or b (prose)?
3. Add all the missing lifecycles? Yes, or drop some.
4. The `deps` rename: **a** (`module-deps`) or b (`uses`)?
5. Web `integration` kind, `web-test-live` and the `template-python` skill in v3? Yes or no.
6. Self-completing updates: steps declared as derived or live state; `make update-check` in the update PR's gate; runtime state rebuilt by the devcontainer's start, never left to a person. Yes, or edit it. For live state: **a** (the PR fails until `repo-apply` is run) in v3, with b (CI applies it) under #111?
