# 10. Static serving (#85)

> **Owner decision (2026-12-08/09):** The owner moved image publishing into v3 (F1): building, smoking and publishing the web image to GHCR are all v3, not "publishing is v4" as 10.3 below says. Shape (nginx), smoke and `web_serving` follow the recommendation. See [entities.md §14](../entities.md).

## Question

Is the proposed production shape for web right, and how much of it is v3?

## Context

#85 says web has no production story: no image, no deploy and no full-stack smoke. entities.md §2.6 proposes `web_serving: static`, an nginx image that serves `web/dist` with SPA fallback and proxies `/api` and `/mcp` to `api`. SSR is deferred (the owner). Python apps already build a prod image and run `make python-smoke`.

## Options

- **10.1 The shape.**
  - a. **nginx unprivileged image, from `web/Dockerfile`, built from `web/dist` (recommended).**
    - SPA fallback to `index.html`.
    - The proxies exist only when `web_api=own` (topic 4).
    - For `external`, the API base is baked in at build time or injected at start; the spike picks which.
    - Security headers and caching for hashed assets.
  - b. Python serves `web/dist` as static files, with no nginx. Simpler for full-stack, but `spa` repos have no python, so it doesn't work for them.
  - c. Caddy instead of nginx. Comparable; nginx is the more common choice.
- **10.2 Smoke checks.**
  - a. **`web-smoke` builds and runs the image and checks that `/` and a deep link return 200 (recommended).** In full-stack repos, `smoke` runs both images on a shared network and checks one `/api` request through the proxy.
  - b. `web-smoke` only.
- **10.3 Publishing.** Building the image and smoking it are v3. Publishing it to GHCR is #17, in v4, together with the python image.

## Recommendation

10.1a, 10.2a, 10.3 as stated. `web_serving` stays an answer with one value, `static`, until SSR ships. That way SSR is an added value later, not a rename.

## What it changes

- New files and targets: `web/Dockerfile`, `web/nginx.conf`, `web-build-image`, `web-smoke`.
- Smoke in full-stack repos.
- Answers: `web_serving` is added.
- The catalog's `spa` profile becomes supported in full.
- e2e: the spa and full-stack profiles run smoke.

## Decide

1. Shape: **a** (nginx), b (python serves the build) or c (Caddy)?
2. Smoke: **a** (web-smoke plus full-stack) or b (web-smoke only)?
3. Should `web_serving` be an answer now, with one value? Yes or no.
