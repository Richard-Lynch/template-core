# template-core compared with the `copier-*` templates

Review date 2026-11-30. Compared: this repo (template-core, published as
`gh:Richard-Lynch/template-python-app`, v1.2.2) against the earlier copier templates in
`~/code/templates/`:

| Repo                       | Commits | Dates      | State                                                                    |
| -------------------------- | ------- | ---------- | ------------------------------------------------------------------------ |
| `copier-python-library`    | 12      | 2026-04-13 | v1, hand-written. The most finished of the set                           |
| `copier-python-service`    | 9       | 2026-04-13 | v1, hand-written FastAPI service                                         |
| `copier-base-python`       | 16      | 2026-04-13 | Meta-template: renders the two v2 child templates from `_base/` partials |
| `copier-python-library-v2` | 1       | 2026-04-13 | Rendered from the base; never iterated                                   |
| `copier-python-service-v2` | 1       | 2026-04-13 | Rendered from the base; never iterated                                   |

> **Finding 0: none of the `copier-*` repos is on GitHub.** `Richard-Lynch/copier-python-library`
> does not exist, and none of the five local repos has a remote. They are local git repos only, and
> no repo in `~/code` was generated from them: every `.copier-answers.yml` points at
> template-python-app / template-core. Their own audit (`~/code/templates/docs/audit/00-summary.md`)
> lists five unfixed P0s in the v2 line (broken Docker semver tags, duplicate `jobs:` keys, L2
> conditionals stuck inside `{% raw %}`, service docs showing library content, a stray
> `.copier-answers.yml`).

## 1. Summary

template-core is a successor to the `copier-*` set, not a sibling. It does almost everything they
did, and does it more strictly: tested renders, a devcontainer-first environment, CI that runs in that
devcontainer, repo settings as code, and template updates sent as Renovate PRs. Its scope is
narrower in a few places. The older templates had features that template-core dropped or never had:
**package metadata (license, authors), secret scanning (gitleaks), automated versioning
(commitizen), service infrastructure (Postgres/Alembic, worker, compose), a container publish
step, and VS Code/ADR/SECURITY scaffolding**. Some of those drops were deliberate (§5). Others look
like gaps (§6).

The `copier-base-python` meta-template idea (one shared base that renders child templates, with updates
cascading base → template → project) is the main _architectural_ difference. template-core solves the
same problem (sharing between library and app) another way: **one template with a `kind`
question**, plus `workflows-python` and `config-renovate` as separate shared repos. On the evidence
here (the 2-hop cascade shipped 5 P0 bugs on its first render), the one-template approach works better.

## 2. How each one works

### copier-python-library / -service (v1)

- `copier copy gh:your-org/copier-python-library` (the org name is still the placeholder `your-org`).
- **`_tasks` do the setup**: `git init`, `uv sync`, Ruff format/fix, `pre-commit install`, the full
  check, then `gh repo create --public --push`, `make setup-github` (branch protection over the REST
  API), and `make setup-pypi` (reads tokens from env or prompts, then `gh secret set`). This needs
  `--trust`.
- Tools run on the host through `uv run`. The devcontainer (`mcr.microsoft.com/devcontainers/python`
  - curl-installed uv) is optional, and CI does not use it.
- CI: separate jobs for Ruff, mypy and pytest (matrix `min_python` + 3.13) on `ubuntu-latest`.
  `bump.yml` runs `cz bump` on every push to main and pushes the tag; `release.yml` on a `v*` tag
  publishes preflight → build → TestPyPI → PyPI → GitHub release (API token by default, OIDC
  optional). Service: GHCR multi-platform image.
- Template updates: a weekly `template-update.yml` runs `copier update --defaults --skip-tasks
--conflict rej` and opens a PR. Renovate (`config:recommended`, weekly) handles dependencies.

### copier-base-python (v2 line)

- A copier template whose output is a copier template. `_base/{core,github,pypi,docker,docs}/`
  holds Jinja partials. The child template files are `*.jinja.jinja` and `{% include %}` the partials
  at render level 1, leaving level-2 Jinja for the end project.
- It is meant to cascade: base tag → child template PR → child tag → project PR. Only the first hop
  was ever rendered. The double escaping is where every P0 came from.

### template-core

- `uvx copier copy gh:Richard-Lynch/template-python-app my-service`, then `make up` (devcontainer;
  postCreate runs `make setup`), `gh repo create`, `make repo-apply`. **No `_tasks`** (D23), so
  Renovate's hosted copier manager can update repos without `--trust`.
- One template, `kind: app | library`, plus `features` (http, cli, data) and `has_docs`. Fleet-wide
  values are `when: false` constants (D22), so changing one reaches every repo on its next update.
  The v1 templates asked for these as questions (coverage threshold, min Python), and answers to
  questions stick in each repo.
- **Environment = the checkout's devcontainer** (D26, D41, D51): `make <target>` on the host re-runs
  the target inside it; hooks and CI run there too. Per-checkout containers, Docker-assigned ports
  and venv volumes keep worktrees from colliding (D53).
- Owned files carry a `managed by` header; seeded files are `_skip_if_exists`. `[tool.*]` in
  `pyproject.toml` is the template's, `[project]` the repo's.
- CI is a thin caller of `workflows-python@v2` (gate, matrix, smoke, audit, image cache, docs,
  drift). Renovate extends `config-renovate:project`, which ignores template-owned files, so only
  the copier PR changes them (D32). Template tags reach repos as Renovate copier-manager PRs, and a
  weekly `drift.yml` catches a missed one.
- **The template itself is tested**: `make check` renders every answer combination plus
  hypothesis-generated ones and runs each project's own `make lint`. `make e2e` builds the app and
  library devcontainers and runs their full gate, smoke test, MCP bridge, worktree, matrix, build,
  versioned docs and API-break check. Shared files are byte-identical to a rendered library
  (`make dogfood`, `tests/test_repo.py`).

## 3. Feature matrix

✅ = has it, ◐ = partial or different approach, ✗ = absent. "v1" = copier-python-library/-service.
v2 matches v1 in features, with the bugs listed above.

| Area                            | v1 library / service                                             | template-core                                                                                                                |
| ------------------------------- | ---------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Template shape                  | 2 repos (+ base meta-template in v2)                             | 1 repo, `kind` question                                                                                                      |
| Published / used                | ✗ local only, no generated repos                                 | ✅ public, tags v1.1.3–v1.2.2, repos generated (app-any-deck, devkit-core)                                                   |
| Template tests                  | ✗ manual `copier copy … && make check`                           | ✅ render matrix + hypothesis + per-project lint; full e2e; dogfood byte-check                                               |
| Post-gen automation             | ✅ `_tasks`: sync, check, repo create, protection, PyPI secrets  | ◐ documented 6-command sequence; no `_tasks` on purpose (D23)                                                                |
| Questions                       | 11–13, incl. author, email, license, coverage, version           | 7; fleet values are constants                                                                                                |
| Package metadata                | ✅ license, authors, classifiers, URLs                           | ✗ `[project]` has name/version/description/readme only                                                                       |
| Build backend                   | hatchling                                                        | `uv_build`                                                                                                                   |
| Type checker                    | mypy strict                                                      | Pyrefly (ty on watch, D8)                                                                                                    |
| Ruff                            | curated `select` list, line 120                                  | `select=["ALL"]` + commented ignores; suppressions need a reason (ast-grep)                                                  |
| Custom lint rules               | ✗                                                                | ✅ ast-grep rules with tests; TID251 bans (e.g. httpx → httpx2)                                                              |
| Hooks                           | pre-commit: Ruff, file fixers, commitizen, **gitleaks**          | prek: Ruff, ast-grep, typos, actionlint, zizmor, hadolint, check-jsonschema, uv-lock, detect-private-key, Pyrefly (pre-push) |
| Secret scanning                 | ✅ gitleaks                                                      | ◐ `detect-private-key` only                                                                                                  |
| Supply chain                    | pip-audit; actions SHA-pinned                                    | `uv audit` required; 7-day cooldown in uv + Renovate from one constant; SHA pins enforced by zizmor                          |
| Dev environment                 | optional devcontainer; host-first                                | ✅ devcontainer is the environment; host bridge; per-checkout isolation                                                      |
| CI                              | inline jobs per repo                                             | reusable `workflows-python@v2`, all jobs inside the devcontainer, ghcr image cache                                           |
| Repo settings                   | ◐ `make setup-github` imperative REST calls (classic protection) | ✅ rulesets + settings + environments + Pages as JSON; `repo-check` / `repo-apply`                                           |
| Versioning                      | ✅ commitizen auto-bump on main, changelog generated             | ◐ manual: bump `[project].version` + CHANGELOG section in a PR                                                               |
| Library release                 | ✅ TestPyPI → PyPI, tokens or OIDC                               | ✅ TestPyPI → PyPI by OIDC only, protected environments, attestations                                                        |
| API break check                 | ✗                                                                | ✅ griffe vs newest tag                                                                                                      |
| Docs                            | MkDocs Material + mkdocstrings                                   | Zensical (strict) + mkdocstrings + mike versions, deployed by CI                                                             |
| Python versions                 | `min_python` + 3.13 matrix                                       | apps: one pin; libraries: SPEC 0 window (3.13–3.15)                                                                          |
| App framework                   | FastAPI, routes, `/healthz` + `/readyz`                          | FastAPI + FastMCP over one use-case port, hexagonal modules, `/healthz`                                                      |
| Module generator                | ✗                                                                | ✅ `make module NAME=…` (nested copier template)                                                                             |
| Config / logging                | pydantic-settings, structlog                                     | pydantic-settings, structlog + Logfire (OTel)                                                                                |
| Database                        | ✅ Postgres + SQLAlchemy + Alembic (option)                      | ✗ (Polars + DuckDB for data work)                                                                                            |
| Background worker               | ✅ ARQ + Redis (option)                                          | ✗                                                                                                                            |
| docker-compose / `.env.example` | ✅                                                               | ✗                                                                                                                            |
| Prod image                      | multi-stage, non-root, Docker HEALTHCHECK                        | multi-stage, non-root, digest-pinned bases, hadolint, smoke test in CI                                                       |
| Image publish / deploy          | ✅ GHCR multi-platform on tag (broken in v2)                     | ✗ built and smoke-tested, never pushed                                                                                       |
| CLI                             | click (library option)                                           | Typer (feature, both kinds)                                                                                                  |
| Test stack                      | pytest, cov, xdist, hypothesis                                   | + inline-snapshot, dirty-equals, time-machine, anyio, randomly; warnings are errors                                          |
| Claude Code                     | `.claude/settings.json` allow list, `CLAUDE.md`                  | settings allow/deny (`.env`), `AGENTS.md`, app MCP server via `.mcp.json` stdio bridge                                       |
| VS Code                         | ✅ settings, extensions, `launch.json`                           | ◐ extensions/settings via devcontainer only; no launch configs                                                               |
| CODEOWNERS / SECURITY.md / ADRs | ✅                                                               | ✗ (decisions live in `DECISIONS.md` here, not in generated repos)                                                            |
| Decision record                 | ◐ PLAN/SUGGESTIONS/audit docs                                    | ✅ 68 numbered decisions with status and reason                                                                              |

## 4. What template-core does better

1. **It is tested.** The v1/v2 templates were never rendered by a test, which is how the v2 line
   shipped invalid YAML. Here every combination is rendered and linted on each change, and the e2e runs
   the generated repos' real gate.
2. **Updates reach repos without trust or a per-repo cron.** No `_tasks` means Renovate can run
   `copier update` itself; ignoring owned paths stops dependency PRs from conflicting with template
   PRs; `drift.yml` catches a missed update.
3. **Constants do not drift.** Coverage floor, Python window and cooldown are `when: false`
   constants. In v1 they were sticky answers, so changing a default never reached existing repos (D22).
4. **Dev, hooks and CI run the same commands in the same image.** The v1 CI installed tools with
   `setup-uv` and could differ from local runs.
5. **Repo settings are declarative and checkable** (rulesets, not classic branch protection;
   `repo-check` shows drift).
6. **Tighter supply chain**: cooldown, enforced SHA pins, zizmor/actionlint, OIDC only, required
   audit job, digest-pinned base images.
7. **A usable app skeleton**: modules, REST + MCP on one port, contract snapshot, smoke-tested image.

## 5. Dropped on purpose (with the decision that dropped it)

| Old feature                           | Why it's gone                                                               |
| ------------------------------------- | --------------------------------------------------------------------------- |
| `_tasks` post-gen automation          | D23: keeps hosted Renovate working without `--trust`                        |
| Weekly `template-update.yml` workflow | D21/A13: Renovate copier manager + `drift.yml`                              |
| mypy                                  | D7/D9: Pyrefly; mypy only if a plugin is needed                             |
| MkDocs Material                       | D13: Material EOL Nov 2026 → Zensical                                       |
| click                                 | D18: Typer                                                                  |
| pre-commit                            | D11/D52: prek, run in the devcontainer                                      |
| PyPI API tokens                       | D15/D58: Trusted Publishing only                                            |
| Coverage / Python as questions        | D22: fleet constants                                                        |
| Separate library/service templates    | D29/D64: one template, `kind` question (implicit)                           |
| commitizen auto-bump                  | D58 picks "merge a version bump" release; no row rejects commitizen by name |

## 6. Gaps worth considering

Ordered by how much they matter, my view. None of these is decided; each would be a new DECISIONS row.

1. **Library `[project]` metadata (license, authors, classifiers, URLs).** Gap for anything going to
   PyPI: no license field means PyPI shows none, and there are no project URLs. Cheap: `license` as a
   question, `authors` and URLs from the `github_owner` constant. Add a render-test assertion.
2. **Secret scanning.** gitleaks was in v1's hooks; template-core only has `detect-private-key`,
   which misses tokens and API keys. A gitleaks (or `trufflehog`) prek hook is a few lines, and
   cheap insurance with Claude Code editing files.
3. **App image publishing.** The prod image is built and smoke-tested but never pushed, so apps have
   no path to a running deployment. v1's GHCR release job (fixed, with `{% raw %}`) is the pattern; it
   could live in `workflows-python` as a `release-image.yml`.
4. **Service infrastructure (DB, worker, compose).** v1 had Postgres + Alembic, ARQ + Redis and
   compose as options. If apps will need persistence, a `postgres` feature (settings field, Alembic,
   a compose/devcontainer service, a test fixture) fits the `features` mechanism. Otherwise
   record it as out of scope.
5. **Versioning automation.** Bumping by hand plus a CHANGELOG section works but is error-prone.
   Something like commitizen `cz bump` behind a `make bump` target (run by a person, so no bot
   pushes to main) would keep the merge-to-release model of D58.
6. **Repo hygiene files**: CODEOWNERS (useful for required reviews and Renovate), SECURITY.md for
   public libraries.
7. **VS Code launch configs**: low value given the devcontainer; skip unless you debug in VS Code
   often.
8. **Docs drift in this repo**: README/AGENTS.md still say `template-python-app`, while the repo is
   `template-core` (GitHub redirects). The GitHub repo description still lists `just`, which D63
   removed.

## 7. What to do with the `copier-*` repos

They have no remote and no dependants, and template-core supersedes them. Their docs
(`PLAN.md`, `SUGGESTIONS.md`, `audit/`) are the only parts worth keeping as history. Options: archive
`~/code/templates/` (tarball or a private `archive-copier-templates` repo), or delete it. Before that,
carry over items 1–4 in §6 if you want them; the v1 files that do each are
`copier-python-library/template/pyproject.toml.jinja` (metadata),
`.pre-commit-config.yaml` (gitleaks), `copier-python-service/template/.github/workflows/release.yml.jinja`
(GHCR), and `copier-python-service/template/{{pkg_name}}/config.py.jinja` + `docker-compose.yml.jinja`
(Postgres/Redis).

Related but out of scope: `~/code/template-core-v2` (the devkit-core `dk` line) and
`ansible-devkit`'s copier template were not compared.
