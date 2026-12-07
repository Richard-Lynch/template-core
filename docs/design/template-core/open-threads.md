# Open questions (v3 planning): 2026-12-04

These are the open questions from the entity-model and matrix review, grouped into topics. Each topic has a brief in [briefs/](briefs/README.md). We
discuss the topics one at a time, in the order below. This order is for answering the questions,
not for doing the work; the order of work is entities.md §10.

When a topic is settled, its answer goes into entities.md and its row here is marked done.

| #   | Topic                                | Questions                                                                                                                                                                          | Status |
| --- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| 1   | v3 vs v4 scope line                  | Which themes go into v3 and which into v4. Borderline items are settled inside their own topic.                                                                                    | open   |
| 2   | Answers and entity shape             | The v3 questions: stacks, services, capabilities, workloads, interfaces, options. CLI-only and worker-only apps. Queue as a capability and `QUEUE=1`. How the v2→v3 upgrade works. Image entrypoints per workload. A capability with no stack to bind. | open   |
| 3   | Clients and `ui`                     | A client entity: web now, iOS and Android later. How `ui` relates to interfaces.                                                                                                   | open   |
| 4   | Web without python and API contracts | A frontend on a third-party API. Where contracts live: OpenAPI and JSON Schema from pydantic, generated TS client and zod. How contract drift is checked.                          | open   |
| 5   | Standalone services and deploy       | What "deploy a db" means. Whether deploy and environments start in v3.                                                                                                             | open   |
| 6   | Migration histories                  | Several histories under one runner. #81: the app is the runner. The ordering rule.                                                                                                 | open   |
| 7   | External backends                    | Hosted capabilities: email, storage, payments. In v3, as a slot in the model only, or later?                                                                                       | open   |
| 8   | Isolation and composite targets      | How composites find layer targets: a glob or per-verb lists. How per-layer docs are indexed. Which conditionals are allowed in shared files.                                       | open   |
| 9   | Skills, lifecycles and scorecards    | Skill scorecard criteria. A `template-python` skill. The missing lifecycles. The `deps` rename. The web `integration` kind and `web-test-live`. A "Release a library" lifecycle that makes the steps outside the repo explicit (registering PyPI and TestPyPI trusted publishers): should lifecycles declare such steps (an `out_of_band` field), and how does make guide them? Self-completing template updates: CI handles every step an update implies (setup, dogfood, repo-apply), and a Renovate update PR fails while one is outstanding (owner, 2026-12-07; v2.0.5's one-time `make setup` is the example).                                    | open   |
| 10  | Static serving (#85)                 | Confirm the shape: nginx serves `web/dist` with SPA fallback and proxies; `web-smoke`; a full-stack smoke. SSR is deferred.                                                        | open   |
| 11  | Adoption friction                    | Which of #77, #80, #82, #83, #84 and #86 go into v3.                                                                                                                               | open   |
| 12  | Catalog, manifest and upgrade mechanics | Profile matching and statuses; how `.template/model.json` is produced; how a v2 repo bootstraps the v3 upgrade (Codex round 3). | open   |

## Decided, no questions open (tracked, not discussed)

- Workflows consolidation: the new `workflows` repo.
- Reliability backlog: #76, #90, config-renovate#13, preset pinning, the cross-spawn revisit (2026-12-08).
- Owner housekeeping: delete `tc-live-check`, remove the leftover containers, and decide on template-core-compare.

- devkit-core moves its package into `python/` (template v2 layout). template-core v3 must install dk with `#subdirectory=python` in the Dockerfile and tools/dev.py, and no devkit-core release after that migration can be consumed before then.
- After config-renovate#14 merges: drop template-core's local own-tools rule (from #91) and point `test_own_tool_pins_skip_the_cooldown` at the preset, or drop it.
- devkit-core#20 (the v2 layout for devkit-core) depends on v3 questions:
  - a library kind that releases by git tag only, with no PyPI. This is #68's `tool` kind; until then dk drops release.yml locally;
  - narrowing `api-check` to a declared public surface (devkit_core.cli), which needs a dk config option and a template change.
- One release mechanism everywhere (#111): main's CI tags a merged version bump, with one version source; template-core, the tool repos and generated repos aligned. **Scheduled for after v3** (owner, 2026-12-05).
