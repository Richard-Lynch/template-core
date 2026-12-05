# 9. Skills, lifecycles and scorecards

## Questions

1. What makes a skill "consistent, measured, validated and enforced" (§13)?
2. How do lifecycles make manual steps outside the repo explicit?
3. Which lifecycles are missing, and what are the naming fixes?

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

## Recommendation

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
