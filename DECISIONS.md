# Decision log

Status key: ADOPT = standard; WATCH = re-evaluate on trigger; REJECT = not used; SUPERSEDED = replaced (see the
row that replaces it). D1–D24 come from the design handover (`docs/design/`, 2026-11-28); D25 onwards were taken
while building this repo. Change a decision by adding a row, not by editing history.

| ID | Area | Decision | Status | Why / trigger |
| --- | --- | --- | --- | --- |
| D1 | Packaging/envs | uv (0.13.x); `uv_build` backend; commit `uv.lock` + `.python-version`; `uv sync --locked` in CI | ADOPT | One tool, universal lock, managed Python |
| D2 | Supply chain | Cooldown `exclude-newer = "N days"` + Renovate `minimumReleaseAge` equal, both rendered from ONE copier constant; `UV_MALWARE_CHECK=1` in CI | ADOPT | Tested: one constant updates both files |
| D3 | Lint/format | Ruff 0.17, strict profile `select=["ALL"]` + short commented ignore list; FastAPI `extend-immutable-calls`, Pydantic `classmethod-decorators`. The TC part is superseded by D25 | ADOPT | Tested: rendered projects pass with zero suppressions beyond the commented ones |
| D4 | Suppressions | `ruff: ignore[...]` (RUF105), rule names (RUF106), reason REQUIRED via ast-grep rule `suppression-needs-reason` | ADOPT | Ruff has no native reason rule |
| D5 | Custom rules | ast-grep (YAML rules + tests) for structural/team rules; Ruff TID251 banned-api for import/API bans; no flake8 | ADOPT | Ruff has no plugin API |
| D6 | Docstrings | Google convention (Ruff `pydocstyle.convention`, mkdocstrings `docstring_style`) + DOC (pydoclint, preview) | ADOPT | Matches Pydantic/Ruff ecosystem |
| D7 | Type checking | Pyrefly (stable, 1.5); Pylance+Pyrefly via TSP in VS Code | ADOPT | Stable + fast + good conformance |
| D8 | Type checking next | ty: migrate when 1.0 + stability policy + passes codebase; run as non-blocking CI job meanwhile | WATCH | Better Pydantic support (field-level Strict) |
| D9 | mypy | Only if a mypy plugin is truly needed | REJECT | Slow, lower conformance |
| D10 | Tests | pytest 9 (`[tool.pytest]`, `strict=true`) + xdist, coverage, hypothesis, inline-snapshot(+dirty-equals), anyio plugin, respx*, time-machine, pytest-randomly | ADOPT | *respx/httpx2 compatibility unverified |
| D11 | Git hooks | prek; local hooks call `uv run` (versions from uv.lock); auto-install via `init.templateDir` + `prek init-templatedir` | ADOPT | Tested on clone |
| D12 | Task runner | just everywhere + Makefile shim; the shim declares every goal `.PHONY` so a same-named file can't shadow it (V8/TRAP-0017). just, make, prek and copier are pinned in the dev image | ADOPT | Owner choice over STD-018 (make-only), 2026-11-28 |
| D13 | Docs | Zensical (alpha 0.0.x) + mkdocstrings-python; Mermaid via superfences (5 official diagram types); mike fork for versioning; griffe check for API breaks | ADOPT (new) | Material for MkDocs EOL Nov 2026 |
| D14 | Dependency hygiene | Renovate (shared preset), uv audit (preview) / pip-audit, deptry, zizmor, actionlint, typos, check-jsonschema | ADOPT | |
| D15 | CI/CD | GitHub Actions; reusable workflow repo called by tag `@v1`; Trusted Publishing via pypa/gh-action-pypi-publish (attestations) | ADOPT | |
| D16 | Python versions | Apps: one pinned minor (3.14 now → 3.15 by end Apr 2027). Libraries: SPEC 0 (last 3 years: 3.13–3.15). Annual October cycle | ADOPT | |
| D17 | HTTP client | httpx2 (Pydantic fork) replaces httpx/requests; ban via TID251 | ADOPT | httpx unmaintained since Dec 2024 |
| D18 | CLI | Typer (Annotated style, keyword-only bools); Cyclopts if Pydantic-model params needed; migrate from click incrementally via `typer.main.get_command` | ADOPT | Same mental model as FastAPI |
| D19 | Logging/obs | structlog + Logfire (OTel) via one `observability.py`; `send_to_logfire="if-token-present"` | ADOPT | |
| D20 | DataFrames | Polars + DuckDB (Arrow zero-copy); pandas only at boundaries | ADOPT | |
| D21 | Config sync | copier template repo (owned vs seeded files) + Renovate copier manager + reusable workflows + Renovate preset + drift checks | ADOPT | Tested end to end locally |
| D22 | Copier constants | Fleet-wide values are `when: false` constants, NOT questions | ADOPT | Tested: answers are sticky; changing a question default never reaches existing repos |
| D23 | Copier trust | Keep template free of `_tasks`/`_migrations`/Jinja extensions so Mend-hosted Renovate works without `--trust` | ADOPT | |
| D24 | Shared runtime code | Start template-owned; move to `myorg-common` package when it has logic/tweaks/outside use/>~100 lines | WATCH | |
| D25 | Lint | Ruff `TC` family ignored. On 3.14 (lazy annotations) TC moves FastAPI/FastMCP/Pydantic imports under `TYPE_CHECKING`, which those frameworks then fail to resolve at runtime | ADOPT | Found in the first rendered app: 19 TC findings, all would break the app. Matches app-generic-mcp |
| D26 | Environment | Devcontainer-first. `Dockerfile` stage `dev` is the devcontainer, and CI runs every gate step inside it through `devcontainers/ci` (same `devcontainer up`, postCreate included). Host needs only docker | ADOPT | Owner choice; RULE-0077. Tested with the devcontainer CLI in `just e2e` |
| D27 | CI lock discipline | CI sets `UV_LOCKED=1` in the container, so `just setup` (postCreate) and every `uv run` fail on a stale `uv.lock` instead of rewriting it | ADOPT | TRAP-0018: `uv sync` silently re-resolves |
| D28 | Interpreter | uv installs the interpreter named by `.python-version` into the image (`uv python install`); no Python base-image tag to drift | ADOPT | RULE-0078: one file per toolchain version |
| D29 | App seed | kind=app seeds the app-generic-mcp shape: hexagonal domain/ports/adapters, one composition root, REST + FastMCP (stateless HTTP at `/mcp`) over one use-case port, pydantic-settings, observability, a prod image stage and a host smoke test | ADOPT | Owner choice, 2026-11-28 |
| D30 | Scripts | Python (stdlib where possible); shell only where clearly more ergonomic or required by a dependency | ADOPT | Owner rule, 2026-11-28 |
| D31 | Naming | Repos are `<type>-<slug>`: this one is `template-python-app` | ADOPT | Owner rule, 2026-11-28. `ci` / `renovate-config` not yet renamed (O14) |
| D32 | Renovate in projects | Projects extend `renovate-config:project`, which adds `ignorePaths` for template-owned files; those change only via the copier PR | ADOPT | Otherwise Renovate edits owned files and every copier update conflicts |
| D33 | Observability | `observability.py` is app-only and template-owned; libraries never configure logging | ADOPT | A library that configures logging overrides its host app |
| D34 | Host-side jobs | The app smoke test and this repo's e2e run on the host (RULE-0077 exception): each drives docker itself | SUPERSEDED (D41) | Nested devcontainers/bind mounts don't resolve from inside a container |
| D35 | Dependency floors | Floors in `pyproject.toml.jinja` must be at least `cooldown_days` old, or a new repo can't resolve | ADOPT | Found: `uvicorn>=0.55` (published that day) was unsatisfiable under the 7-day cooldown |
| D36 | Template linting | Jinja sources are linted (`tools/lint_jinja.py`: syntax; `.jinja` iff it uses Jinja); every answer combination is rendered and linted (Ruff, typos, ast-grep, parsers, text hygiene) in the fast tests; the full gate runs on rendered app + library in `just e2e`, which also fails on any warning line | ADOPT | Owner requirement, 2026-11-28 |
| D37 | Warnings | A green gate is a quiet gate: pytest `filterwarnings = ["error"]`, Pyrefly `deprecated = "error"`, and the e2e fails on any warning in `just check` output | ADOPT | Pyrefly exits 0 on warnings |
| D38 | Dogfooding | This repo uses the same Dockerfile (byte-identical to the rendered library one, tested), devcontainer, just + make shim, prek hooks, strict Ruff/Pyrefly config, Renovate preset and reusable CI as the repos it generates | ADOPT | Owner requirement, 2026-11-28 |
| D39 | Claude Code | Generated repos ship `.claude/settings.json` (allow the just/uv/git workflow, deny `.env`); apps also ship `.mcp.json` registering their own dev server (`http://localhost:8000/mcp`, named after the project) and pre-approve it via `enabledMcpjsonServers`. This repo uses the same settings file (tested identical) | ADOPT | Owner request, 2026-11-28 |
| D40 | Workflow pins | Third-party actions are SHA-pinned with the version in a comment (zizmor `hash-pin`); our own reusable workflows are called by moving major tag (`ref-pin` for `Richard-Lynch/*`, AU2). actionlint + zizmor run as prek hooks in every repo | ADOPT | zizmor blanket policy; D14 |
| D41 | CI environment | Every CI job of every repo, this one included, runs in that repo's devcontainer via `devcontainers/ci`: the gate, the interpreter matrix, the app smoke test, the library build, drift, and this repo's e2e. Jobs that drive docker (smoke, e2e) reach the runner's daemon through the docker-outside-of-docker feature; the smoke test probes with `docker exec`, so it needs no published port. This repo mounts its checkout at the host path, so nested devcontainers' bind mounts resolve | ADOPT | Owner requirement, 2026-11-28 |
| D42 | Dev image sudo | The `dev` stage has passwordless sudo for `dev`, as the stock devcontainer images do: docker-outside-of-docker's socket proxy needs it. Dev image only; prod has none | ADOPT | Found: without it the feature can't give `dev` the socket |
| D43 | Render lint | The fast tests run each rendered project's own `just lint` (its prek hooks, ast-grep rule tests, deptry) with this repo's tool venv (`UV_NO_SYNC`). The checks come from the project's files, so they can't drift from what the project runs; only `uv lock --check` is skipped (no lock offline). Pyrefly, pytest and the lock run in the e2e | ADOPT | Replaces hand-picked checks, which could drift from the real ones |
| D44 | Node for the e2e | node/npx (for the devcontainer CLI) come from PyPI `nodejs-wheel`, pinned in uv.lock like every other tool | ADOPT | The nvm-based node feature fails on the slim base |
| D45 | zizmor online | The hook runs zizmor without `--offline`: offline without a token, online audits in CI where the gate passes the job's read-only `GH_TOKEN` into the devcontainer | ADOPT | Owner (O11), 2026-11-28 |
| D46 | Visibility | `ci` and `renovate-config` are public (generic config, no secrets); `template-python-app` is private | ADOPT | Owner, 2026-11-28: callers' online zizmor audits must resolve `ci@v1` with their own read-only token |
