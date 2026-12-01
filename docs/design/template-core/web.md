# The web stack (#34)

`web/` is React + TypeScript + Vite as a template-core stack. The owner reviewed the layout on
2026-12-03 and decided the five questions in [Decisions](#decisions). DECISIONS.md D133–D137 record
the outcome; this file is the design behind them.

## A generated repo with python + web

```
.devcontainer/Dockerfile        core, owned: python, node 26 LTS and pnpm 12 (one pin each), dk
compose.yaml                    core, owned: dev; include: web/services.yaml (and db/…)
.github/workflows/web.yml       web, owned: workflows-web@vX.Y.Z with stack: web
.github/rulesets/ci-web.json    web, owned: its five required checks
.claude/skills/template-web/    web, owned (lifecycles L2b, L9e)
docs/template/web.md            web, owned notes
python/ …                       unchanged; `make module` renders both halves
web/
  PURPOSE.md stack.mk services.yaml .gitignore .pre-commit-config.yaml   owned
  package.json                  owned, 3-way merged: its dependencies are the project's
  pnpm-workspace.yaml           owned: cooldown, exact saves, build scripts, audit ignore list
  pnpm-lock.yaml                project: made by `make setup`, committed (as uv.lock)
  tsconfig.base.json eslint.base.js vite.base.ts .prettierrc.json .prettierignore   owned bases
  tsconfig.json eslint.config.js vite.config.ts                                   seeded overlays
  index.html README.md src/main.tsx src/App.tsx src/App.test.tsx                   seeded
  src/common/{http,errors,module}.ts (+ tests)  src/test/setup.ts                  owned
  scaffold/feature/             owned: the module kind (copier, [[ ]] dialect)
  src/modules/hello/            example while web_example is on (the kind rendered)
  src/modules/<name>/           project
  node_modules/                 gitignored, in the checkout (pnpm copies from the shared store)
```

A repo with web and no python gets the same `web/`. Its stack.mk then defines `make module`
itself (`--stack web`).

## Toolchain

- **The dev image.** Node is copied from a pinned `node:<lts>-trixie-slim@sha256` stage, and pnpm
  is a `# renovate:` ARG. Every repo carries them, so the one image stays stack-agnostic (D73).
- **pnpm.** It was chosen over npm because:
  - `minimumReleaseAge` (from `cooldown_days`) is the install-time cooldown, as uv's
    `exclude-newer` is;
  - `node_modules` is strict;
  - install scripts are off unless listed;
  - saves are exact.

  The store is the shared `pnpm-store` volume, like `uv-cache`.

- **node_modules.** It lives in the checkout, not in a volume:
  - the compose dev server reads it;
  - editors see the types;
  - a named volume at that path would be root-owned on Linux CI.

## Compose and the proxy

```
browser ─127.0.0.1:<docker-assigned>─▶ web:5173 (Vite) ─/api, /mcp─▶ dev:8000 (python `make serve`)
```

- **The `web` service** runs on the Dockerfile's `node` stage, so the dev image isn't built twice.
- **It writes nothing in the checkout,** which is mounted read-only:
  - Vite's config loader is `runner`;
  - its cache is in /tmp.
- **It starts with the devcontainer** and waits for `make setup`'s dependencies.
- **`make urls`** lists every service's ports.
- **With no python app,** requests to `/api` fail until something serves on dev:8000.

## Modules: hex, like python's

```
web/src/modules/<name>/
  domain/schemas.ts          zod schemas: the module's types, one source (imports zod only)
  ports/<Name>Api.ts         what the UI needs from the app            (domain)
  adapters/http<Name>Api.ts  the port over /api/<name>, via common/http (domain, ports, common)
  ui/<Name>Page.tsx          React, given the port                     (domain, ports, common)
  test/fake<Name>Api.ts      the port's fake: tests only               (domain, ports)
  module.tsx                 wires adapter → page as a WebModule       (its layers, common)
  **/*.test.ts(x)            beside what they test                     (anything of its module)
```

- **The layer order** is python's `domain < ports < application < adapters`, minus `application`.
  A page's use cases are the python half's, reached through the port. A web application layer would
  only forward calls, so there is none.
- **ESLint enforces it** with `eslint-plugin-boundaries` in `eslint.base.js`:
  - a module reaches only its own layers and `src/common`;
  - fakes are imported only from test files;
  - React stays out of domain, ports and adapters.
- **`src/common/` is owned:** the HTTP client (zod-parsed answers), the error classes with
  `describe`, and `WebModule`. Updates reach every repo.
- **Discovery.** `App.tsx` finds `modules/*/module.tsx` with `import.meta.glob`, so there are no
  markers. Adding or deleting a module's directory is the whole change, and
  `make web-example-off` edits no seed.
- **The kind.** `web/scaffold/feature/` is a copier template in D120's dialect. `make module NAME=x`
  runs `dk module new`, which renders every stack's `feature`: python's half (REST `/api/x/echo`,
  MCP, CLI) and web's half, which calls it. `STACK=` limits it to one stack. The `hello` example is
  the kind rendered by `make dogfood`.

## CI

- **The caller.** `.github/workflows/web.yml` calls workflows-web's `web.yml` with `stack: web` and
  `image: false`. The core's caller owns the image cache (D92).
- **Jobs:** `make web-lint`, `web-types`, `web-test`, `web-build` and `web-audit`, each in the
  devcontainer.
- **Required checks:** the jobs are required as `web / make web-<verb> (devcontainer)` in
  `ci-web.json`.

## Decisions

The owner's calls, 2026-12-03:

1. **web-next (#39) is deferred.** Its built branch (`feat/web-next-layer`) is kept untouched.
   workflows-web keeps its `stack` input.
2. **Hex modules are built in #34:** the layers above, fakes in tests only, an owned `src/common`,
   ESLint-enforced, glob discovery, and `make module` rendering beside python's half.
3. **Audit everything.** `pnpm audit` covers every locked dependency. Accepted advisories go in
   `pnpm-workspace.yaml` `auditConfig.ignoreGhsas`, each with a reason and a revisit date.
4. **No decision needed:**
   - a `require_serial` ESLint hook;
   - template-core's tests capped at 8 xdist workers;
   - `STACK_PREK` / `web-check` per #35;
   - `make web-example-off`, since `example-off` is python's.
5. **Node and pnpm are in every repo's dev image** (about 150 MB), not built conditionally.
