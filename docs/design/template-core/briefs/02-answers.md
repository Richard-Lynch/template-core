# 2. Answers and entity shape

> **Owner decision (2026-12-08/09):** The owner overrode 2.3: an app with nothing is allowed (b), with no special-case validator. F2 = c: `schedule` is its own capability (v3 backend `schedule_backend: queue`), not just procrastinate periodic tasks. 2.1, 2.2, 2.5 and 2.6 follow the recommendation. See [entities.md §14](../entities.md).

## Question

Is the v3 answer set in entities.md §6 right, now that apps can be CLI-only or worker-only and capabilities are separate?

## Context

v2 has three answers that each mix several things together:
- `stacks: [python, db, web]` mixes stacks with a service;
- `interfaces: [rest, mcp, cli, worker]` mixes interfaces with a workload;
- the validator at `copier.python.yml:47` requires `rest` or `mcp`.

§6 proposes these v3 answers: `stacks`, `services`, `capabilities`, `queue_backend`, `python_kind`, `python_interfaces`, `python_workloads`, `python_options`, `python_example` and `web_example`. The upgrade is `make update VERSION=v3.0.0` running `dk answers upgrade`. Renovate skips majors of template-core.

## Options

- **2.1 The `api` workload.** It exists exactly when the app serves `rest` or `mcp`.
  - a. **Derive it (recommended):** `python_workloads` holds only the workloads you choose, which is `worker` today. Nobody has to keep an answer in sync with another answer.
  - b. Keep it explicit, with a validator (what §6 says now).
- **2.2 Queue backend.**
  - a. **A `queue_backend` answer that defaults to `postgres` and has one choice (recommended).** v4's Redis is then just a new value, not a new key.
  - b. No answer until a second backend exists. The answers stay smaller now, but adding the backend later is a breaking change.
- **2.3 Combinations an app must have.**
  - a. **At least one interface or one workload (recommended).** That allows CLI-only, worker-only and API apps. Refused: an app with nothing; `worker` without `queue` (2.4); `queue` without `db` while the backend is postgres.
  - b. Allow an app with nothing, as an empty shell. That's a degenerate case and not useful.
- **2.4 Scheduling for a worker with no queue** (profile `scheduled-worker`).
  - a. **Scheduling always uses procrastinate periodic tasks, so a worker needs `queue`. A "scheduled-only" worker is a worker with a queue and no enqueuers (recommended).** There's no new scheduler, and it works.
  - b. Add a separate scheduler (APScheduler or cron in the image). That's a second runtime to support.

- **2.5 Image entrypoints (Codex round 3, finding 5).**
  - a. **One image, with one entrypoint per workload (recommended).**
    - The api runs uvicorn and the worker runs the procrastinate worker. A CLI-only app's image runs the CLI.
    - With several workloads, each prod service picks its command; the image's default is the api, or the worker when there is no api.
    - Smoke checks each workload, and runs `--help` for a CLI.
  - b. One image per workload.
- **2.6 A capability with no stack to bind (finding 6).** For example, `queue` selected without python.
  - a. **Provisioning only (recommended).** The backend's storage exists, as procrastinate's tables would, but nothing binds it. The repo's own code or another repo uses it, like an unbound service.
  - b. Refused until a stack can bind it.

## Recommendation

2.1a, 2.2a, 2.3a, 2.4a, 2.5a and 2.6a. One caveat on 2.6: python's Alembic creates procrastinate's tables today, so a queue without python needs another way to create them. If there's no good way, b is the honest answer.

2.4a is the one real compromise. It makes `worker` require `queue`, so "a worker without a queue" is impossible. The two independences the owner described still hold:
- a queue without a worker (`enqueue-only`);
- a worker without an API (worker-only).

## What it changes

- §6's answers block, and the upgrade table in `dk answers upgrade`.
- `copier.python.yml`'s validators.
- The catalog: `scheduled-worker` becomes "worker + queue, no api"; `cli-app` and `worker-app` become supported.
- Two new e2e profiles.

## Decide

1. `api`: **a** (derived) or b (explicit)?
2. `queue_backend`: **a** (an answer now) or b (only when a second backend exists)?
3. Minimum for an app: **a** or b?
4. Scheduling: **a** (procrastinate periodic tasks; the worker requires a queue) or b (a separate scheduler)?
5. Image entrypoints: **a** (one image, one command per workload) or b (an image per workload)?
6. A capability with no stack: **a** (provisioning only) or b (refused)?
