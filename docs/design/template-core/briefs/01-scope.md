# 1. The v3 vs v4 scope line

> **Owner decision (2026-12-08/09):** The owner chose option a **plus** building and publishing the python and web images (#17); environments, secrets and running deploys stay v4 (F1). #68 and #20 are in v3. The line otherwise stands. See [entities.md §14](../entities.md).

## Question

Which themes ship in v3.0.0, and which wait for v4? Each borderline item is decided inside its own topic. This brief only settles the line.

## Context

v3 is the next release (entities.md §13). It is already committed to five things:
- the model machinery (§9, §10): declarations, `dk names`, the manifest, scorecards, `make conform`, the generators and the catalog;
- the isolation refactor;
- fixes for the v2 defects P1–P8 ([matrix-review.md](../matrix-review.md));
- CLI-only and worker-only apps;
- the `workflows` repo.

A major release is also the only place renames and answer changes can land (the rule against stale compatibility shims). So anything that changes answers or names belongs in v3, even when the feature behind it is built later.

## Options

- **a. Model and correctness (recommended).** v3 contains:
  - the model, the isolation refactor, P1–P8 and answers v3;
  - API contracts (topic 4);
  - static serving (#85, topic 10);
  - skills and lifecycles (topic 9);
  - the friction fixes (topic 11).

  v4 adds production and new infrastructure:
  - deploy targets and environments, and image publishing (#17);
  - secrets, external backends, Redis, auth and observability;
  - several migration histories;
  - Next.js (#39, #44), Ansible (#45) and mobile clients;
  - #46, #47, #21, #22 and #27.

  v3 still reserves the answer and model slots v4 needs (topics 5–7), so v4 is a minor-shaped addition and not another major.
- **b. Minimal v3.** Only the model, P1–P8 and answers v3. Contracts, static serving and the friction fixes move to v3.x minors. v3 ships sooner, but #37 (adopting app-generic-mcp) waits for v3.x.
- **c. Bigger v3.** Option a plus deploy and #17. This brings production forward, but it is the largest batch and the hardest to review.

## Recommendation

**a.** v3 already has to touch every file because of the renames. Contracts, serving and friction land on the same refactored files, so doing them in v3 avoids touching those files twice. Deploy needs its own design (environments, secrets), and none of the v3 work blocks it.

## What it changes

It fixes the scope of entities.md §10. The rule becomes: anything that would rename or re-key goes in v3, and only additive things wait for v4. #37 becomes the first adoption onto v3.

## Decide

1. The line: **a**, b or c?
2. Which of these should v3 reserve slots for, even though they are built in v4: deploy targets and environments (topic 5), external backend providers (topic 7), several migration histories (topic 6)? Yes or no for each.
3. Do #68 (the `tool` package kind) and #20 (SECURITY.md and a licence question) go into v3? I'd say yes to both: each is small, and #68 proves that a new package kind is cheap once the model exists.
