# 5. Standalone services, and deploy

> **Owner decision (2026-12-08/09):** The owner overrode 5.2: v3 builds and pushes the images (b, with #17); environments and running deploys stay v4. Not "image push is v4" as recommended below. 5.1 and `db-dump`/`db-restore` follow the recommendation. See [entities.md §14](../entities.md).

## Questions

1. What does "a first-class standalone service" mean in v3?
2. Does deploy start in v3?

## Context

The owner's B1: "it would allow us to setup and deploy a db: what's wrong with that?!"

Today, db on its own (**P3**) runs Postgres, but the repo never mentions it:
- there are no db targets;
- `docs/template/db.md` is about the app case;
- web gets no `DATABASE_URL`.

The template has no deploy story for anything yet: #17 publishes images, #85 covers web prod. Every service is a dev container (entities.md §2.3).

## Options

- **5.1 Standalone, in dev (v3).**
  - a. **Service verbs that need no binding, plus wiring and docs (recommended):**
    - `db-shell`, `db-dump` and `db-restore` are service verbs that exist in every repo with `db`;
    - `db-migrate`, `db-revision`, `db-downgrade` and `db-reset` exist only when there's a runner (topic 6);
    - `DATABASE_URL` is injected into every stack's containers;
    - `db.md` covers the unbound case first;
    - `make urls` shows Postgres.
  - b. Docs and wiring only, with no targets.
- **5.2 Deploy.**
  - a. **v4, with v3 reserving a slot (recommended).** v3 adds a `deploy_targets` model slot (an empty list) and a "Deploy" lifecycle as `planned`. v4 designs environments, secrets and providers together. Services deploy as managed offerings (Neon, RDS) or as containers. That's a provider choice per environment, so it depends on topic 7.
  - b. A minimal deploy in v3 (`make deploy` pushing images to GHCR, #17), with no environments or secrets. That's half a feature: the image gets pushed, but nothing runs it.
  - c. Full deploy in v3. That makes v3 much larger, and the secrets design isn't done.

## Recommendation

5.1a and 5.2a. A standalone Postgres you can use from a laptop, from any stack, and dump or restore is complete for dev. "Deploy a db" means picking a managed provider per environment, which is the same design as external backends, so the two belong together in v4.

## What it changes

- New targets: `db-shell`, `db-dump`, `db-restore`.
- The `DATABASE_URL` wiring stays in core, driven by the layer declarations (topic 8).
- `db.md` is rewritten.
- The catalog's `db-only`, `web-db` and `library-db` profiles become supported in full (no longer "infrastructure only").
- v3 reserves the deploy slot.

## Decide

1. Standalone: **a** (verbs, wiring and docs) or b (docs and wiring only)?
2. Deploy: **a** (v4, with a slot in v3), b (image push only in v3) or c (full deploy in v3)?
3. Should `db-dump` and `db-restore` be in v3? They're useful, but they're new features.
