# 4. Web without python, and API contracts

## Questions

1. How does web choose its API: the repo's own python app, a third-party API, or none?
2. What is the contract between web and that API, and how do we stop the two drifting apart?

## Context

**P1** ([matrix-review.md](../matrix-review.md)): web always proxies `/api` and `/mcp` to `dev:8000` (`template/web/services.yaml`, `vite.base.ts`), so with no python app the hello example fails.

The owner's decisions (§13, A1, B2):
- web on a third-party API, with or without python;
- types defined once, through OpenAPI, JSON Schema and pydantic.

FastAPI already publishes OpenAPI from the pydantic models, and web already depends on `zod`.

## Options

- **4.1 Where web's API comes from.**
  - a. **A `web_api` answer: `none | own | external` (recommended).** The default is `own` when the python app serves `rest`, and `none` otherwise.
    - `own` keeps the proxy.
    - `external` sets the API base from config, `web/.env` (`VITE_API_BASE`), with no proxy.
    - `none` means no API client at all.

    The hello example uses a local fake adapter unless the answer is `own`.
  - b. Derive it from whether python is present, and make "external" a manual config change. There's no new answer, but web on a third-party API plus a python app (for MCP only) can't be expressed.
- **4.2 Where the contract lives.**
  - a. **A committed file (recommended).**
    - `make python-contract` writes `python/contracts/openapi.json`. If the app serves `mcp`, it also writes `mcp-tools.json`, the tools' JSON Schemas.
    - For `external`, the vendor's spec is committed at `web/contracts/<name>.openapi.json`.

    Web generates from these files, so the web gate never needs python running.
  - b. Fetch `/openapi.json` from a running app at generation time. There's no committed file, but the gates become coupled and CI gets slower.
- **4.3 What web generates.**
  - a. **Types plus a typed fetch client (`openapi-typescript` and `openapi-fetch`), plus zod schemas for runtime validation at the adapter boundary.** The spike (step 3) picks the zod generator, candidates `@hey-api/openapi-ts` or `orval`. Recommended.
  - b. Types only, with zod written by hand. Less tooling, but types and validation can drift apart.
- **4.4 Checking for drift.**
  - a. **`python-check` fails when the committed contract is stale, and `web-check` fails when the generated client is stale (recommended).** Breaking-change detection between versions, such as `oasdiff`, waits for v4.
  - b. Both drift checks plus breaking-change detection in v3.

## Recommendation

4.1a, 4.2a, 4.3a, 4.4a. This also fixes P1 completely: `none` and `external` repos don't get the proxy, the example works on a fake, and `make urls` stops claiming there is a proxy.

## What it changes

- New targets: `python-contract`, `web-contract`. Both are leaf targets, picked up by `check`.
- Answers: `web_api` is added.
- Catalog: the `spa` profile becomes `web_api=external` or `none`, and a new `spa-own-api` profile covers the `full-stack` case.
- The scorecard gains an expectation: a client that consumes an API has a contract.
- All of this is v3.

## Decide

1. Choosing the API: **a** (a `web_api` answer) or b?
2. The contract: **a** (a committed file) or b?
3. Generation: **a** (types, client and zod, with the tool picked by the spike) or b?
4. Drift checks: **a** (staleness checks only in v3) or b (breaking-change detection too)?
