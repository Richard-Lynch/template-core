# v3 planning: status of the twelve topics (2026-12-13)

The twelve topics came from the entity-model and matrix review. Each has a brief in
[briefs/](briefs/README.md). The owner answered all twelve on 2026-12-08 and 2026-12-09; the
answers are in [entities.md §14](entities.md) (follow-ups F1–F8 included), and §15 and §16 add
later decisions. The order of work is entities.md §10.

The briefs keep their original recommendations. Where the owner chose differently, the brief
opens with an "Owner decision" note.

## The twelve topics

| #   | Topic                                   | Status  | Where it stands                                                                                                                                              |
| --- | --------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | v3 vs v4 scope line                     | decided | §14 Scope, F1: v3 = model and correctness plus building and publishing the python and web images; environments, secrets and running deploys are v4.         |
| 2   | Answers and entity shape                | decided | §14 Answers, F2: `api` derived, `queue_backend` an answer, an app with nothing is allowed, `schedule` its own capability. §16 restructures answers into the `Selection`. |
| 3   | Clients and `ui`                        | decided | §14 Clients; §15 and §16 turn the client role into "provides a client-app interface". First mobile target: native iOS.                                       |
| 4   | Web without python and API contracts    | decided | §14 Contracts: `web_api: none\|own\|external`, a committed contract, generated types, client and zod, staleness checks.                                       |
| 5   | Standalone services and deploy          | decided | §14 Services and deploy: service verbs, wiring, docs, `db-dump` and `db-restore`; v3 pushes images, environments are v4.                                    |
| 6   | Migration histories                     | decided | §14 Migrations: the runner is `alembic` or `none`; several histories are v4 (F3).                                                                            |
| 7   | External backends                       | decided | §14 External backends, F4: v3 builds hosted storage (S3 API, MinIO dev stand-in) to prove the `provider` shape.                                              |
| 8   | Isolation and composite targets         | decided | §14 Isolation: all four mechanisms plus lint enforcement; services get `layer.mk`.                                                                           |
| 9   | Skills, lifecycles and scorecards       | decided | §14 Skills and lifecycles: criteria accepted (evals v4), `out_of_band` steps, missing lifecycles, `module-deps`, self-completing updates. **Open:** F5's credential (below). |
| 10  | Static serving (#85)                    | decided | §14 Static serving: nginx, `web-smoke` plus a full-stack smoke, `web_serving` as an answer; the image is published in v3 (F1).                              |
| 11  | Adoption friction                       | decided | §14 Friction: all of #77, #80, #82, #83, #84 and #86 in v3. **Open:** F6, a plainer explanation of what that implies.                                        |
| 12  | Catalog, manifest and upgrade mechanics | decided | §14 Mechanics: matching and statuses accepted; the manifest is produced by dogfood. **Open:** the v2→v3 bootstrap, decided by a spike.                      |

## Still open

Each of these is an open question in entities.md; the decision agenda numbers them Q1–Q22.

1. **F5, the credential (agenda Q16).** CI converges repo settings, but no suitable token exists (§14, F5). v3
   needs a dedicated credential, designed with the required-check shape.
2. **F6 (agenda Q1).** What "all friction in v3, including #83" implies (§14); the owner asked for a plainer
   explanation.
3. **The bootstrap spike (agenda Q15).** How a v2 repo gets to v3 when its `make update` is the v2 one (§14
   Mechanics, brief 12.4).
4. **§15 questions (agenda Q2, Q3, Q17).** A python uses-binding for other teams' REST APIs; SSR as `web_serving: ssr`
   or the separate web-next stack (#39); one stable required check per repo.
5. **§16 questions (agenda Q1, Q7, Q8).** Does `service` stay a layer type; does `frontend` stay an entity; how the
   per-stack `Selection` maps onto copier questions.

## Decided, no questions open (tracked, not discussed)

- Workflows consolidation: the new `workflows` repo (not created yet).
- Reliability backlog: #76, #90, config-renovate#13, preset pinning, the cross-spawn revisit (2026-12-08).
- Owner housekeeping: delete `tc-live-check`, remove the leftover containers, and decide on template-core-compare.
- One release mechanism everywhere (#111): main's CI tags a merged version bump, with one version
  source; template-core, the tool repos and generated repos aligned. **Scheduled for after v3** (owner, 2026-12-05).

## Cross-repo dependencies

The fleet is on template-core v2.0.5.

1. ~~dk installed with `#subdirectory=python`~~ done: D140 (#100, v2.0.3).
2. ~~Drop template-core's local own-tools Renovate rule~~ done (#108); config-renovate#14 is merged.
3. devkit-core#20 (the v2 layout) is merged and released as v0.7.0. Its v3 leftovers:
   - the `tool` kind (#68): a library that releases by git tag only, with no PyPI; until then dk
     drops release.yml locally;
   - narrowing `api-check` to a declared public surface (devkit_core.cli), which needs a dk config
     option and a template change.
4. workflows-python#13 is closed.
5. The `Richard-Lynch/workflows` repo does not exist yet (step 4 of entities.md §10).
