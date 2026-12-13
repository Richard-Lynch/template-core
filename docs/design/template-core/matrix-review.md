# Matrix review (#95, step 2): 2026-12-04

The review was done in three passes, and this file records what they found. Decisions on each item are made with the owner and recorded in entities.md and DECISIONS.md.

## Passes

1. **Empirical sweep** (matrix-sweep agent). The sweep covered 25 combinations that v2 can express:
   - 22 were accepted, and each passed bootstrap, `make check`, `make audit`, `make smoke` (apps), `worker-ping` (jobs) and `build` (libraries), warning-free, with a clean tree, run one at a time;
   - 3 were refused, as expected.
2. **Static matrix review** (Codex). It covered combinations, completeness gaps, duplication and conflict, and stale docs.
3. **Missing-entity scan.** Codex compared each entity type against the hand-built repos: app-generic-mcp, sav, stack-demo, ansible-mac, the April templates and devkit-core. A peer-symmetry pass compared each type's existing entries with each other.

The conclusion: everything v2 accepts works, but several accepted combinations are wrong or misleading. Those are listed below.

## Defects in v2 (accepted, gate green, but wrong)

| #   | Finding                                                                                                                                                                                                                                                                                                                        | Where                                                                                                                     |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------- |
| P1  | **Web without a python app** (spa, web + db, library + web) proxies `/api` and `/mcp` to a `dev:8000` that never exists, and its hello example calls `/api/hello/echo`. As a result the example page fails at runtime and `make urls` claims a proxy to "the app". Nothing supports "a frontend on a third-party API".         | `template/web/services.yaml` (`WEB_API_URL` always set), `vite.base.ts`, `web/src/modules/hello/adapters/httpHelloApi.ts` |
| P2  | **Interface text ignores the chosen interfaces.** REST-only and MCP-only apps are told about "REST /api, OpenAPI /docs, MCP /mcp" by the serve help, the README and `make urls`. Smoke probes only `/healthz` for REST-only apps and never a REST route.                                                                       | `python/stack.mk.jinja` (serve), README template, `make urls`, `devkit_core/python/smoke.py`                              |
| P3  | **db without a python app** (db-only, web + db, library + db) runs Postgres that the repo never mentions. README and AGENTS don't name it, and `db.md` is static and mostly about the app case. There are no db targets. The web container gets no `DATABASE_URL`, and a library gets no driver and no fixture.                | `template/db/`, `docs/template/db.md`, `web/services.yaml`                                                                |
| P4  | `web.md` says `make module` "renders both halves" in every repo. Without a python app it renders only the web half.                                                                                                                                                                                                            | `docs/template/web.md`                                                                                                    |
| P5  | **The example-off targets remain after the example is gone.** `example-off` (with `python_example=false`) and `web-example-off` (with `web_example=false`) are still listed.                                                                                                                                                   | `python/stack.mk.jinja`, `web/stack.mk`                                                                                   |
| P6  | `AGENTS.md` describes MODULE.md under `python/src/<pkg>/modules/` in every repo. That is wrong for bare, db-only, spa and library repos, and web modules have no MODULE.md.                                                                                                                                                    | `template/AGENTS.md.jinja:6,15`                                                                                           |
| P7  | **Apps with docs** never publish `latest`: `docs.yml` relies on a `release.yml` that apps don't have. Libraries list `test-live`, which can never find a test.                                                                                                                                                                 | `docs.yml.jinja`, `python/stack.mk.jinja`                                                                                 |
| P8  | The web lifecycle L2b still says to create `index.tsx` (the scaffold uses `module.tsx`) and has `web-test` as its target. The README's questions table omits web and `web_example`, the README still calls db, worker and web "later" (intro, O1), and L6 requires `copier.<l>.yml` and `stack.mk` from db, which has neither. | `template/web/lifecycles.toml`, `README.md`, `lifecycles.toml` (L6)                                                       |

### Fixed by (v3 plan, 2026-12-13)

Phases are entities.md §10's; topics are the briefs (decisions in entities.md §12).

| #   | Fixed in v3 by                                                                                                              |
| --- | --------------------------------------------------------------------------------------------------------------------------- |
| P1  | web's rest backend (`web_rest_backend`, none\|own\|external) and the proxy only for own (topic 4): phase 4, "Ports, bindings and contracts", on phase 1's `exports` wiring |
| P2  | Interface-aware docs, help and smoke (topic 8): phase 1, "Isolation", with manifest-driven text in phase 2, "The model in the template" |
| P3  | A standalone service's verbs, wiring and docs (topic 5): phase 4, "Ports, bindings and contracts", on phase 1's `layer.mk` and docs index |
| P4  | Per-layer docs, discovered and indexed (topic 8): phase 1, "Isolation"                                                      |
| P5  | Verbs that carry a `when`, so example-off exists only while the example does: phase 2, "The model in the template"          |
| P6  | Per-layer docs instead of Jinja conditionals in shared files (topic 8): phase 1, "Isolation"                                |
| P7  | The docs-site release path and the peer gaps (topic 9): phase 6, "Operations"                                               |
| P8  | The L2 merge and lifecycle fixes: phase 2, "The model in the template"; the questions table: phase 3, "Answers and upgrade" |

## Refusals that are wrong (owner, 2026-12-04)

- **CLI-only app and worker-only app.** v2 refuses these ("an app serves rest, mcp or both"). In v3 both are supported. A worker that runs only on a schedule needs a queue: F2 = c (entities.md §14) makes `schedule` its own capability, and in v3 its only backend is `schedule_backend: queue` (procrastinate periodic tasks), so a scheduled worker needs queue and db. A `standalone` backend comes later.

## Model gaps (for v3 unless marked)

- **Entity types**
  - _External backend._ A capability may be served by a managed provider such as Resend or Vercel Blob instead of a checkout service.
  - _Migration history._ There can be several ordered histories under one runner. stack-demo's Payload and auth histories are an example, and the one-runner rule must allow for them.
  - _Deployment target / environment_: later.
  - _Internal package_: later.
- **Interfaces:** `ui`, the web interface for people.
- **Lifecycles that are missing although their targets exist**
  - upgrading dependencies;
  - developing locally (`serve`, `urls`, `up`, `down`);
  - changing an answer after creation (interfaces, options);
  - the worker (`worker-ping`);
  - releasing a generated library;
  - adding or removing a service or capability;
  - fleet: adding a tool repo, and retiring a repo.
- **Peer asymmetries**
  - There is no `template-python` skill: python's lifecycles are spread over three skills.
  - web has no `integration` module kind (stack-demo's ports are web integrations) and no `test-live`.
  - `web-smoke` arrives with static serving (#85).
- **Words:** `deps` means module dependencies (`make deps`, `template-deps`) and also package dependencies (`python-add`/`-upgrade`). Rename the module meaning.
- **Module flags:** `QUEUE=1` (enqueue from this module) is separate from running a worker.
- **Duplication:** L5 and F1 both describe releasing a tool repo. The runner action is duplicated across the workflows repos; the `workflows` consolidation removes this.
- **Later or catalog only:**
  - services: Redis, object-storage and mail-capture dev services;
  - capabilities: email, storage, payments, cache, auth, config and secrets, observability;
  - interfaces: GraphQL and webhooks;
  - options: Playwright e2e and a CMS (Payload);
  - stacks: the Next.js stack (#39, deferred) and Ansible (#45);
  - more: the `tool` package kind (#68), a TypeScript library package kind, multiple databases or queues, and deploy and image publication (#17, #85).

## Environment notes (not template bugs)

- The devcontainer CLI is not parallel-safe: its shared `/tmp/devcontainercli-dev` collides when run with `-n 3`.
- The Docker host ran out of network address pools. Leftover worktree devcontainers held them.
