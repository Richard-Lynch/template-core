# Open threads (v3 planning): 2026-12-04

These are the open topics from the entity-model and matrix review, grouped into areas. We discuss
them one at a time, in the order below. When an area is settled, its outcome goes into
entities.md (and DECISIONS.md when the work lands), and its row here is marked done.

**Kind** says what an area needs from the owner:

- **decide**: there are open questions;
- **confirm**: there's a proposal ready to approve or change;
- **do**: it's already decided, so it's just execution.

| #   | Area                                 | Kind    | Open questions                                                                                                                                                                                                                                      | Status |
| --- | ------------------------------------ | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| 1   | v3 vs v4 scope line                  | decide  | Which features ship in v3 and which wait for v4. Borderline items: #81 (an app runs its own migrations), the scheduled-only worker, #68 (`tool` kind), #20 (SECURITY.md and a licence), API contracts. The other areas below then follow that line. | open   |
| 2   | Answers and entity shape             | confirm | The v3 answers: stacks, services, capabilities, workloads, interfaces, options. CLI-only and worker-only apps; queue as a capability; `QUEUE=1`. How the upgrade from v2 works.                                                                     | open   |
| 3   | Isolation and composite targets      | decide  | How composites such as `setup` and `check` discover leaf targets (glob, per-verb lists). How per-layer docs are indexed. How many conditionals are allowed in shared files.                                                                         | open   |
| 4   | Web without python and API contracts | decide  | Web on a third-party API. Where contracts live: OpenAPI and JSON Schema from pydantic, a generated TS client and zod. How contract drift is checked.                                                                                                | open   |
| 5   | Clients and the `ui` interface       | decide  | A client entity (web now; iOS and Android later). How `ui` relates to interfaces. What v3 models without implementing.                                                                                                                              | open   |
| 6   | Standalone services and deploy       | decide  | Postgres alone is first-class (B1). What "deploy a db" means, and whether deploy and environments start in v3 or v4.                                                                                                                                | open   |
| 7   | Migration histories                  | decide  | Several histories under one runner (Payload, auth). #81 (the runner is the app's own). The ordering rule.                                                                                                                                           | open   |
| 8   | External backends                    | decide  | Hosted capabilities (email, storage, payments): secret, adapter, fake, local stand-in. Probably v4, but the model may need a slot for them in v3.                                                                                                   | open   |
| 9   | Skills, lifecycles and scorecards    | confirm | Skill scorecard criteria. A `template-python` skill. The missing lifecycles. The `deps` rename. Peer gaps: web `integration` kind, `web-test-live`.                                                                                                 | open   |
| 10  | Static serving (#85)                 | confirm | nginx serves `web/dist` with SPA fallback and proxies; `web-smoke`; a full-stack smoke. SSR is deferred.                                                                                                                                            | open   |
| 11  | Workflows consolidation              | do      | Build a new `workflows` repo from workflows-python's history (first tag v4.0.0), fold in workflows-web, migrate callers, archive the old repos.                                                                                                     | open   |
| 12  | Adoption friction                    | confirm | Which of #77, #80 (with devkit-core#17), #82, #83, #84 and #86 go into v3. Then #37: app-generic-mcp is the first adoption onto v3.                                                                                                                 | open   |
| 13  | Reliability backlog                  | do      | #76, #90, config-renovate#13, preset pinning, the cross-spawn revisit (2026-12-08).                                                                                                                                                                 | open   |
| 14  | Housekeeping (owner actions)         | do      | Delete `tc-live-check`. Remove the leftover containers and volume. Decide what to do with `~/code/template-core-compare`.                                                                                                                           | open   |
