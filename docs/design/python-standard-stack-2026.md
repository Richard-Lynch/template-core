# Python Standard Stack (2026)

Nov 27, 2026 · @Richard Lynch

## Summary

The standard is uv + Ruff + Pyrefly + pytest + prek + just, documented with Zensical, run on GitHub Actions. Everything is configured from `pyproject.toml` (plus a `justfile` and one prek config), and CI runs exactly the same `just` recipes as your laptop.

| ID | Category | Standard | Status | Replaces |
| --- | --- | --- | --- | --- |
| S1 | Python, envs, deps, lockfile, build, publish | uv | Adopt | pip, pip-tools, poetry, pyenv, pipx, virtualenv, twine |
| S2 | Lint + format | Ruff | Adopt | flake8 (+plugins), isort, black, pyupgrade, pydocstyle, most of pylint |
| S3 | Type checking | Pyrefly | Adopt | mypy |
| S4 | Type checking (next) | ty | Watch for 1.0 | Pyrefly, if it wins on Pydantic + speed |
| S5 | Tests | pytest + xdist, coverage, hypothesis, inline-snapshot, anyio | Adopt | unittest, nose |
| S6 | Git hooks | prek | Adopt | pre-commit |
| S7 | Task runner | just | Adopt | Makefile, tox/nox for local tasks |
| S8 | Docs | Zensical + mkdocstrings | Adopt (new projects) | MkDocs + Material (end of life) |
| S9 | Dependency hygiene | uv audit / pip-audit, deptry, Renovate | Adopt | safety, manual bumps |
| S10 | CI/CD | GitHub Actions + setup-uv + Trusted Publishing | Adopt | API-token publishing |
| S11 | Runtime | Pydantic v2 + pydantic-settings, httpx2, Typer, structlog/Logfire, Polars + DuckDB | Adopt | requests, httpx, argparse/click, stdlib logging config, pandas |

TL;DR: one `pyproject.toml`, one `uv.lock`, one `justfile`. `just check` locally = `just check` in CI.

## uv

Everyone moved to uv because it is one fast binary that replaces about seven tools and makes the lockfile, the Python version and the environment a single source of truth. Current line is 0.13.x (Oct 2026).

### Why people switched

1. **Speed.** It's written in Rust and uses a global cache with hardlinks. A warm `uv sync` takes well under a second, and CI cold installs take seconds rather than minutes.
2. **One tool.** Python installs, venvs, dependency resolution, locking, running, CLI tools, building and publishing all live behind one CLI.
3. **Universal lockfile.** `uv.lock` resolves once for every OS, architecture and Python version you support. The same lock works on your Mac, Linux CI and Docker.
4. **Python is managed for you.** uv downloads standalone CPython builds on demand, so you no longer need pyenv, Homebrew Python or the system Python.
5. **Standards-based.** It uses PEP 621 `[project]`, PEP 735 dependency groups and PEP 723 inline script metadata, with no proprietary file format. Leaving uv later is cheap.
6. **Ecosystem gravity.** Ruff and ty already run through uv (`uv format`, `uv check`), and audit and malware checks are built in.

### Key features

| ID | Feature | Command / config | Use it for |
| --- | --- | --- | --- |
| U1 | Project init | `uv init --package myproj` | New package with `src/` layout + `uv_build` backend |
| U2 | Add / remove deps | `uv add httpx2`, `uv add --dev pytest`, `uv add --group docs zensical` | Edits `pyproject.toml` and `uv.lock` together |
| U3 | Sync | `uv sync` (`--locked` in CI) | Makes `.venv` match the lock exactly; removes strays |
| U4 | Run | `uv run pytest`, `uv run python -m app` | Auto-syncs first, so there's no "activate venv" step |
| U5 | Python versions | `uv python pin 3.14`, `uv python install 3.13 3.14` | `.python-version` file is the pin |
| U6 | Upgrades | `uv lock --upgrade`, `uv lock --upgrade-package pydantic` | Deliberate, reviewable lock bumps |
| U7 | Inline scripts | `uv add --script tool.py httpx`, then `uv run tool.py` | One-file scripts with their own deps, no venv |
| U8 | Global CLI tools | `uv tool install ruff`, `uvx pyrefly check` | Replaces pipx |
| U9 | Workspaces | `[tool.uv.workspace] members = ["packages/*"]` | Monorepo: many packages, one lock |
| U10 | Build + publish | `uv build`, `uv publish` | Replaces build + twine; Trusted Publishing from Actions |
| U11 | Format / type check | `uv format` (Ruff), `uv check` (ty) | Preview; convenient but pin versions |
| U12 | Audit | `uv audit` | Preview; known CVEs + deprecated/adverse packages from the lock |
| U13 | Malware gate | `UV_MALWARE_CHECK=1` | Preview; blocks a sync if a locked package has an OSV malware advisory |
| U14 | Cooldown | `exclude-newer` in `[tool.uv]` | Ignore releases newer than a date/age, as a supply-chain buffer |
| U15 | Export | `uv export --format requirements-txt` | For tools that still need requirements files |

About U11–U13: `uv audit` was announced on June 8, 2026 as a uv-native alternative to pip-audit, 4x to 10x faster on typical projects. The malware check makes commands like `uv add` and `uv sync` look up OSV malware advisories for packages in your lockfile and stop the sync before malicious code can run. It's off by default. Preview features can be enabled with `preview-features = [...]` in `uv.toml` or under `[tool.uv]`, or `UV_PREVIEW_FEATURES`.

### How to use it optimally

1. Commit `pyproject.toml`, `uv.lock` and `.python-version`. Never commit `.venv`.
2. Never `pip install` and never activate venvs. Always `uv add` / `uv run`.
3. In CI and Docker, use `uv sync --locked`. It fails if the lock is stale instead of silently re-resolving.
4. Use dependency groups for tooling, not extras: `dev` (default), `docs`, `test`. Extras are for optional features your users install.
5. Pin the uv version itself: `required-version = ">=0.13"` under `[tool.uv]`, and the same version in `setup-uv`.
6. Set a cooldown (`exclude-newer`) of a few days on apps, so a freshly hijacked release can't land in your lock the hour it's published.
7. Use PEP 723 scripts for every throwaway or ops script. It's the cleanest way to stop "which venv was this in?" problems.
8. Docker: copy `pyproject.toml` + `uv.lock` first, then run `uv sync --locked --no-install-project` with a cache mount, then copy the source and sync again. Set `UV_COMPILE_BYTECODE=1` and `UV_LINK_MODE=copy`.

### Reference `pyproject.toml` core

```toml
[project]
name = "myproj"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = ["pydantic>=2.11", "httpx2>=2.16"]

[dependency-groups]
dev = ["pytest", "pytest-xdist", "pytest-cov", "hypothesis", "inline-snapshot", "pyrefly", "ruff", "deptry"]
docs = ["zensical", "mkdocstrings[python]"]

[build-system]
requires = ["uv_build>=0.13,<0.14"]
build-backend = "uv_build"

[tool.uv]
required-version = ">=0.13"
exclude-newer = "7 days"
```

## Ruff

Ruff is the linter and the formatter: one Rust binary, \~970 rules re-implemented natively, typically 10–100x faster than the tools it replaces. Current line is 0.16.x. There is no plugin system, so custom rules come from config knobs or from a second tool (below).

### Why people switched

1. **One tool, one config.** It covers flake8 plus dozens of plugins, isort, black, pyupgrade, pydocstyle, autoflake and much of pylint, all in `[tool.ruff]`.
2. **Speed.** It's fast enough to run on every save, in hooks and in CI with no noticeable cost.
3. **Autofix.** Most rules fix themselves (`--fix`). Fixes are split into safe and unsafe, and unsafe ones need `--unsafe-fixes`.
4. **Good defaults since 0.16.** Released July 23, 2026, it enables 413 rules by default, up from 59. Zero-config Ruff is now a serious baseline.

### What changed in 0.16 (relevant to setting a standard)

| ID | Change | Implication |
| --- | --- | --- |
| R1 | 413 default rules; 18 opinionated E/F rules dropped (e.g. E402, F403) | Start from defaults + `extend-select`, not a hand-written `select` |
| R2 | `ruff format` now formats Python code blocks in Markdown | Your README and docs code samples get formatted too; exclude `*.md` to opt out |
| R3 | New `# ruff: ignore[CODE]` and `# ruff: file-ignore[CODE] reason` comments, plus `--add-ignore` | Use these instead of `noqa`. `--add-ignore` baselines a legacy codebase in one command |
| R4 | Fixes shown as diffs; `format --check` gets JSON and GitHub annotation output | Better PR annotations in Actions |
| R5 | Still 0.x: minor releases can break | Pin Ruff in `uv.lock` (and in prek). Unpinned projects saw CI go red the day 0.16 shipped |

### Baseline config (lenient; the strict profile below is the standard)

```toml
[tool.ruff]
line-length = 100
# target-version is read from requires-python; don't duplicate it

[tool.ruff.lint]
# 0.16 defaults (413 rules) + these
extend-select = [
  "I",      # isort
  "UP",     # pyupgrade: modern syntax for your min Python
  "B",      # bugbear
  "SIM",    # simplify
  "RUF",    # ruff-specific
  "ASYNC",  # async footguns (FastAPI, Prefect)
  "PT",     # pytest style
  "TC",     # move type-only imports under TYPE_CHECKING
  "S",      # bandit security
  "PL",     # pylint subset
  "TID",    # tidy imports + banned APIs (your custom rules, see below)
  "D",      # docstrings (feeds mkdocstrings)
]
ignore = ["D1"]  # don't demand a docstring on everything

[tool.ruff.lint.pydocstyle]
convention = "google"

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "D", "PLR2004"]  # asserts, no docstrings, magic numbers OK

[tool.ruff.format]
docstring-code-format = true
```

### Is Ruff extensible?

No. You can't write a Ruff rule in Python, and there is no third-party plugin API. The Ruff team's position is that rules belong upstream, written in Rust. What you can do instead, in order of effort:

1. **Configure built-in policy rules (covers most needs).**
   - `TID251` banned-api: ban any module or function with your own message, e.g. `"requests".msg = "Use httpx2"`, `"pandas".msg = "Use polars"`, `"datetime.datetime.utcnow".msg = "Use datetime.now(UTC)"`.
   - `TID253` banned-module-level-imports: force heavy imports to be lazy.
   - `ICN` import conventions: enforce `import polars as pl`.
   - Naming (`N`), complexity (`C90`, `PLR09xx` thresholds), per-file ignores.
2. **ast-grep for genuinely custom structural rules.** Write YAML pattern rules ("never call `model_validate` without `strict=True`", "every FastAPI route must declare `response_model`"). It's a Rust tool with autofix, run from prek and CI.
3. **prek `pygrep`/builtin hooks for regex-level bans.** Use them for things like no `print(`, no `breakpoint()`, no TODO without a ticket ID.
4. **Semgrep** if you also want cross-language security rules. It's heavier; use it only if your organisation already runs it.
5. **Contribute upstream.** Ruff accepts rules for widely used third-party libraries (it already has FastAPI `FAST` and Airflow `AIR` rules), so a Pydantic or Prefect rule could land there.

The standard: policy goes into `TID251` first; anything structural goes into an `astgrep/` rules folder run by prek. Never add flake8 back.

### Strict profile: `select = ["ALL"]`

For strict and opinionated, switch from "defaults + extend-select" to **`select = ["ALL"]` plus a short, commented ignore list**. Every rule is on unless you've written down why not. The trade-off is that every Ruff upgrade can enable new rules, which is fine because Ruff is pinned in `uv.lock` and upgrades arrive as a Renovate PR you review.

| ID | Family | What it enforces | Verdict |
| --- | --- | --- | --- |
| O1 | `ANN` annotations | Every function fully typed; `ANN401` bans `Any` | On. Pairs with Pyrefly |
| O2 | `FBT` boolean trap | No positional `bool` params: `load(path, True)` becomes `load(path, *, dry_run=True)` | On. Very opinionated, very good |
| O3 | `ERA` eradicate | No commented-out code | On |
| O4 | `T20` print | No `print()`; use the logger (Rich/Typer output exempt per-file) | On |
| O5 | `EM` + `TRY` | Exception messages not built inline; no `raise ... from` mistakes; no broad `try` bodies | On |
| O6 | `BLE` blind except | No `except Exception:` without re-raise | On |
| O7 | `PTH` pathlib | `os.path.*` / `open()` replaced by `Path` | On |
| O8 | `DTZ` datetimes | No naive datetimes | On (finance-critical) |
| O9 | `ARG` unused args | Unused function arguments | On |
| O10 | `SLF` private access | No `obj._private` from outside | On |
| O11 | `C90` + `PLR09xx` | Complexity / max args / branches / statements thresholds | On, with thresholds below |
| O12 | `FIX` + `TD` | TODOs must have author + issue link (`TD003`); `FIX` flags TODO/FIXME existing at all | `TD` on, `FIX` off |
| O13 | `D` + `DOC` | Docstrings present and consistent; `DOC` checks they match the signature | `D` on (Google); `DOC` via preview |
| O14 | `TID252` | Ban relative imports (`ban-relative-imports = "all"`) | On |
| O15 | `INP` | No implicit namespace packages (missing `__init__.py`) | On |
| O16 | `FAST`, `ASYNC`, `PT`, `S`, `PERF`, `FURB`, `C4`, `PIE`, `RET`, `SIM`, `N`, `A` | FastAPI, async, pytest, security, performance, modernisation, naming, builtin-shadowing | All on |
| O17 | `CPY` | Copyright header in every file (stable in 0.16) | Off unless company policy requires |
| O18 | `COM812`, `ISC001` | Trailing commas / implicit concat | Off: conflict with the formatter |

```toml
[tool.ruff]
line-length = 100

[tool.ruff.lint]
select = ["ALL"]
ignore = [
  "COM812", "ISC001",   # formatter owns these
  "D1",                 # missing-docstring rules: public API only, via per-file
  "FIX",                # TODOs allowed if TD-compliant (author + link)
  "CPY",                # no copyright headers
]
preview = true
explicit-preview-rules = true          # preview only for rules named below
extend-select = ["RUF100", "RUF103", "RUF105", "RUF106", "DOC"]

[tool.ruff.lint.pydocstyle]
convention = "google"

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"

[tool.ruff.lint.mccabe]
max-complexity = 10

[tool.ruff.lint.pylint]
max-args = 6
max-branches = 12

[tool.ruff.lint.flake8-type-checking]
strict = true
# Pydantic needs real imports at runtime: never move these under TYPE_CHECKING
runtime-evaluated-base-classes = ["pydantic.BaseModel", "pydantic_settings.BaseSettings"]

[tool.ruff.lint.flake8-bugbear]
# FastAPI's Depends()/Query() as defaults are intended (B008)
extend-immutable-calls = ["fastapi.Depends", "fastapi.Query", "fastapi.Path", "fastapi.Header"]

[tool.ruff.lint.pep8-naming]
classmethod-decorators = ["pydantic.field_validator", "pydantic.model_validator"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "D", "ANN", "PLR2004", "ARG", "SLF001", "FBT"]
"**/cli.py" = ["T20"]
```

The three FastAPI/Pydantic-specific settings (`runtime-evaluated-base-classes`, `extend-immutable-calls`, `classmethod-decorators`) are the ones people miss. Without them, `ALL` fights your stack and its autofixes can break Pydantic models.

### Walkthrough: every setting in the strict profile (tested on Ruff 0.16.9)

I ran the config above against a deliberately sloppy 45-line FastAPI/Pydantic module. It found **18 issues, 0 false positives**. Removing the three stack-specific settings added 2 false positives, and on Python 3.14 a third that would break Pydantic.

| ID | Setting | What it does | Why it's in the standard |
| --- | --- | --- | --- |
| RS1 | `select = ["ALL"]` | Every stable rule (\~970) | Strict by default; every exception is written down |
| RS2 | `ignore = ["COM812", "ISC001"]` | Off: trailing-comma / implicit-concat rules | They fight `ruff format`; Ruff warns if left on |
| RS3 | `ignore = ["D1"]` | Off: "missing docstring" family | Docstrings where they add value, not on every `__init__`; `D` style rules still apply to the ones you write |
| RS4 | `ignore = ["FIX", "CPY"]` | Off: "TODO exists" and copyright headers | `TD` still enforces TODO format; CPY is a company-policy choice |
| RS5 | `preview = true` + `explicit-preview-rules = true` | Preview rules only when named one by one | You get `RUF105/106`, `DOC` without opting into every unstable rule |
| RS6 | `RUF100` | Flags suppressions that no longer suppress anything | Dead `ruff: ignore` comments get removed (autofix) |
| RS7 | `RUF103` | Flags malformed suppression comments | A typo'd suppression silently does nothing otherwise |
| RS8 | `RUF105` | `noqa` gets replaced by `ruff: ignore` | One suppression syntax; in the test it caught `# noqa: ARG001` |
| RS9 | `RUF106` | Rule names instead of codes in suppressions | `ignore[unused-import]` is readable in review; `ignore[F401]` isn't |
| RS10 | `DOC` (pydoclint) | Docstring `Args:`/`Raises:` must match the signature | Caught `limit` documented but not a parameter, `verbose` not documented |
| RS11 | `pydocstyle.convention = "google"` | Picks the docstring style; disables contradictory D rules | Matches mkdocstrings rendering |
| RS12 | `ban-relative-imports = "all"` | `from .settings import x` becomes `from myproj.settings import x` | Greppable, refactor-safe imports |
| RS13 | `banned-api` | Your own bans with messages | Test output: `` `requests` is banned: Use httpx2 `` |
| RS14 | `mccabe.max-complexity = 10`, `pylint.max-args = 6`, `max-branches = 12` | Size/complexity ceilings | Forces extraction before functions become unreadable |
| RS15 | `flake8-type-checking.strict = true` | Moves type-only imports under `TYPE_CHECKING` even when the module is imported elsewhere at runtime | Cleaner import graphs, faster startup |
| RS16 | `runtime-evaluated-base-classes` | Tells the TC rules that Pydantic models need their annotations at runtime | **Tested:** without it on Python 3.14, Ruff says "Move standard library import `pathlib.Path` into a type-checking block" for a model field. With `--unsafe-fixes` that breaks the model at runtime |
| RS17 | `extend-immutable-calls` (FastAPI) | Treats `Depends()`/`Query()` defaults as safe | **Tested:** without it, `B008 function-call-in-default-argument` fires on every `Depends(...)` |
| RS18 | `classmethod-decorators` (Pydantic) | Validators' first arg is `cls` | **Tested:** without it, `N805` demands `self` on `@field_validator` methods |
| RS19 | `per-file-ignores` for `tests/**` | Allows `assert`, magic numbers, private access, no annotations in tests | Strict code, pragmatic tests |
| RS20 | `"**/cli.py" = ["T20"]` | `print` allowed only in CLI modules | CLIs print; everything else logs |

**What the 18 findings were, by rule name** (Ruff 0.16 prints names, not codes): `banned-api`, `relative-imports`, `missing-type-function-argument` (x4), `missing-return-type-undocumented-public-function` (x3), `boolean-default-value-positional-argument`, `unused-function-argument`, `undocumented-param`, `os-path-exists`, `call-datetime-now-without-tzinfo`, `print`, `builtin-open`, `blind-except`, `noqa-comments`. That's every real problem in the file and nothing else.

**Other settings worth knowing, not in the standard:** `lint.isort.force-single-line = true` (one import per line, minimal diffs; very opinionated), `lint.isort.required-imports` (force a line into every file), `lint.flake8-annotations.allow-star-arg-any` (relax `ANN401` for `*args: Any`), `format.docstring-code-format = true` (formats code examples inside docstrings), `lint.pylint.max-returns`, `lint.flake8-pytest-style.fixture-parentheses = false` (`@pytest.fixture` not `@pytest.fixture()`).

### Enforcing a reason on every suppression

Ruff has no rule that requires a reason, but you can get there in two layers.

1. **Ruff rules (in the config above):**
   - `RUF100` removes unused suppressions.
   - `RUF103` flags invalid suppression comments, e.g. `ruff: disable` with no codes.
   - `RUF105` replaces `noqa` with `ruff: ignore`.
   - `RUF106` uses rule names instead of codes, e.g. `# ruff: ignore[unused-import]`.
2. **One prek hook that fails if anything follows the closing bracket with no text**, covering Ruff, `noqa`, `type: ignore` and Pyrefly ignores:

```yaml
  - repo: local
    hooks:
      - id: suppression-needs-reason
        name: suppressions must state a reason
        language: pygrep
        types: [python]
        entry: '#\s*(ruff:\s*(file-)?ignore\[[^\]]*\]|noqa(:[^#]*)?|type:\s*ignore(\[[^\]]*\])?|pyrefly:\s*ignore(\[[^\]]*\])?)\s*$'
```

Passes: `import os  # ruff: ignore[unused-import] re-exported for public API`. Fails: `import os  # ruff: ignore[unused-import]`. For a legacy codebase, `ruff check --add-ignore` bulk-inserts suppressions; then add reasons, or use `ruff: file-ignore[...] reason` per file.

**Better: do it in ast-grep instead of a regex hook.** ast-grep sees comments as syntax nodes, so the same check becomes a tested rule alongside your other structural rules (see the `suppression-needs-reason` rule in the ast-grep section). Same result, but with rule tests, editor diagnostics and one tool instead of two.

### `[tool.ruff.lint.pydocstyle] convention = "google"` explained

- The `D` rules (pydocstyle) check docstrings. There are three incompatible house styles (Google, NumPy, PEP 257), so some `D` rules contradict each other (e.g. `D203` vs `D211`).
- `convention = "google"` tells Ruff which style you use. It disables the rules that conflict with it and enforces Google section layout.
- mkdocstrings parses the same style (`docstring_style = "google"`), so the convention you lint is the one your docs render. Pick it once, in the template.

```python
def load_trades(path: Path, *, limit: int = 1000) -> list[Trade]:
    """Load trades from a Parquet file.

    Args:
        path: Parquet file to read.
        limit: Maximum rows to return.

    Returns:
        Validated trades, oldest first.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
    """
```

With `DOC` (pydoclint, preview) on, Ruff also fails if `Args:` lists a parameter that no longer exists or misses one that does, or if `Raises:` is out of sync with the code.

### Docstring styles side by side

There are three mainstream styles, and the choice only matters for consistency. Google is the right default for you: Pydantic, the Ruff docs and most modern libraries use it, it reads cleanly in an editor tooltip, and both Ruff (`convention = "google"`) and mkdocstrings (`docstring_style = "google"`) support it.

**Google**: section headers with indented entries

```python
def allocate(total_pence: int, weights: list[float]) -> list[int]:
    """Split an amount across accounts in proportion to weights.

    Args:
        total_pence: Amount to split, in pence.
        weights: Relative share per account; need not sum to 1.

    Returns:
        One integer amount per account, summing exactly to ``total_pence``.

    Raises:
        ValueError: If ``weights`` is empty or sums to zero.
    """
```

**NumPy**: underlined headers, type repeated on its own line

```python
def allocate(total_pence: int, weights: list[float]) -> list[int]:
    """Split an amount across accounts in proportion to weights.

    Parameters
    ----------
    total_pence : int
        Amount to split, in pence.
    weights : list of float
        Relative share per account; need not sum to 1.

    Returns
    -------
    list of int
        One amount per account, summing exactly to ``total_pence``.

    Raises
    ------
    ValueError
        If ``weights`` is empty or sums to zero.
    """
```

**Sphinx / reST**: field lists

```python
def allocate(total_pence: int, weights: list[float]) -> list[int]:
    """Split an amount across accounts in proportion to weights.

    :param total_pence: Amount to split, in pence.
    :param weights: Relative share per account; need not sum to 1.
    :returns: One amount per account, summing exactly to ``total_pence``.
    :raises ValueError: If ``weights`` is empty or sums to zero.
    """
```

| ID | Style | Who uses it | Ruff `convention` | mkdocstrings | Verdict |
| --- | --- | --- | --- | --- | --- |
| DS1 | Google | Pydantic, Ruff, much of modern Python and Google | `google` | Yes | **Standard** |
| DS2 | NumPy | NumPy, SciPy, pandas, xarray, scikit-learn | `numpy` | Yes | Use it if you contribute to the scientific stack |
| DS3 | Sphinx/reST | Older Sphinx-autodoc projects | none (only `pep257`) | Yes | Legacy; no reason to pick it today |
| DS4 | PEP 257 only | Summary line + free prose, no sections | `pep257` | Partially | Too loose for generated API docs |

With type hints in the signature, the docstring never repeats types (Google style doesn't ask you to), so the signature stays the single source of truth for types and the docstring holds only meaning.

### ast-grep integration

ast-grep matches code by syntax-tree pattern (`httpx2.Client($$$ARGS)`), not by regex. That makes it the tool for team-specific structural rules Ruff will never ship. It's a Rust binary with autofix, rule tests and an LSP.

**Layout** (managed by the copier template, so it's identical in every repo):

```text
sgconfig.yml
astgrep/
  rules/
    httpx-client-needs-timeout.yml
  rule-tests/
    httpx-client-needs-timeout-test.yml
```

```yaml
# sgconfig.yml
ruleDirs: [astgrep/rules]
testConfigs:
  - testDir: astgrep/rule-tests
```

```yaml
# astgrep/rules/httpx-client-needs-timeout.yml
id: httpx-client-needs-timeout
language: python
severity: error
message: httpx2 clients must set an explicit timeout
note: Default timeouts hide hung upstreams. Pass timeout=httpx2.Timeout(...).
rule:
  pattern: httpx2.$CLIENT($$$ARGS)
  not:
    has:
      kind: keyword_argument
      regex: ^timeout\s*=
      stopBy: end
constraints:
  CLIENT:
    regex: ^(Async)?Client$
```

```yaml
# astgrep/rule-tests/httpx-client-needs-timeout-test.yml
id: httpx-client-needs-timeout
valid:
  - httpx2.Client(timeout=10)
  - httpx2.AsyncClient(base_url="x", timeout=httpx2.Timeout(5))
invalid:
  - httpx2.Client()
  - httpx2.AsyncClient(base_url="x")
```

**Wiring:**

1. `uv add --dev ast-grep-cli`. The version is pinned in `uv.lock` like everything else.
2. Add to `just lint`: `uv run ast-grep test` (rules have tests) then `uv run ast-grep scan`.
3. Add a prek local hook `entry: uv run ast-grep scan`, `language: system`, `types: [python]`.
4. In CI, `just lint` covers it. For inline PR comments, add `reviewdog/action-ast-grep`.
5. In the editor, the ast-grep VS Code extension shows the same diagnostics live.
6. Author a new rule with `uv run ast-grep run -p 'pattern' src/` to explore, then write the YAML and a test, and run `ast-grep test`.

**Good first rules for your stack:** httpx2 clients need a timeout; no `model_validate(..., strict=False)` in domain code; no raw `duckdb.connect()` outside the db module; every Prefect `@task` sets `retries`; no `os.environ[...]` outside the settings module.

### Can ast-grep see comments and type hints? Yes (tested, ast-grep 0.51.3)

ast-grep parses with tree-sitter, whose Python grammar keeps **comments** (`kind: comment`), **annotations** (`typed_parameter` with a `type` field), **return types** (`function_definition` with a `return_type` field), **decorators** and **docstrings** as nodes. So it can enforce things Ruff can't express, including the suppression-reason rule.

```yaml
# astgrep/rules/suppression-needs-reason.yml (replaces the regex hook)
id: suppression-needs-reason
language: python
severity: error
message: Suppression comments must state a reason after the bracket
rule:
  kind: comment
  regex: '#\s*(ruff:\s*(file-)?ignore\[[^\]]*\]|noqa(:[\sA-Z0-9,]*)?|type:\s*ignore(\[[^\]]*\])?|pyrefly:\s*ignore(\[[^\]]*\])?)\s*$'
```

```yaml
# astgrep/rules/no-any-param.yml (type hints)
id: no-any-param
language: python
severity: warning
message: Parameter annotated as Any; use a precise type or a TypeVar
rule:
  kind: typed_parameter
  has:
    field: type
    regex: ^(typing\.)?Any$
```

```yaml
# astgrep/rules/fastapi-route-needs-return-type.yml (decorators + return types)
id: fastapi-route-needs-return-type
language: python
severity: error
message: FastAPI routes must declare a return type (it becomes the response model)
rule:
  kind: function_definition
  not:
    has:
      field: return_type
      kind: type
  inside:
    kind: decorated_definition
    has:
      kind: decorator
      regex: ^@(app|router)\.(get|post|put|patch|delete)\(
```

Rule tests (`ast-grep test`):

```text
PASS httpx-client-needs-timeout  ....
PASS suppression-needs-reason  .....
test result: ok. 2 passed; 0 failed;
```

Scan of a sample FastAPI module (`ast-grep scan src`), abridged:

```text
warning[no-any-param]: Parameter annotated as Any; use a precise type or a TypeVar
11 │ def parse(payload: Any, strict: bool) -> dict:
   │           ^^^^^^^^^^^^
error[httpx-client-needs-timeout]: httpx2 clients must set an explicit timeout
8 │ client = httpx2.Client(base_url="https://api.example.com")
error[fastapi-route-needs-return-type]: FastAPI routes must declare a return type
15 │ @app.get("/trades")
16 │ def list_trades():
error[suppression-needs-reason]: Suppression comments must state a reason after the bracket
2 │ import os  # ruff: ignore[unused-import]
error[suppression-needs-reason]: Suppression comments must state a reason after the bracket
12 │     return payload  # type: ignore
Error: 4 error(s) found in code.
```

The line `import sys  # ruff: ignore[unused-import] needed for plugin discovery` passed, as intended. One gotcha found while testing: a rule needs at least one positive matcher, so `has: {field: return_type}` alone is rejected; add `kind: type`.

**What ast-grep can't do:** anything needing type *inference* ("this variable is a Trade") or cross-file analysis. That's Pyrefly's job. ast-grep sees what is written, not what types flow where.

## pytest and add-ons

pytest 9 is the runner. It now has native TOML config (`[tool.pytest]`), built-in subtests and a `strict` mode, and the add-ons below cover parallelism, coverage, property testing, snapshots and async.

### pytest 9 core features to use

- **Native TOML config.** pytest 9 (Nov 2025) added `[tool.pytest]` with real TOML types. The old `[tool.pytest.ini_options]` still works, but you can't use both.
- **`strict = true`.** It enables `strict_config`, `strict_markers`, `strict_parametrization_ids` and `strict_xfail`, so typos in markers or config fail loudly.
- **Subtests.** They are now built in (previously the pytest-subtests plugin) and are useful when cases aren't known at collection time, e.g. one subtest per file or per DuckDB table.

### Add-ons

| ID | Add-on | What it does | When to use | Key usage |
| --- | --- | --- | --- | --- |
| T1 | pytest-xdist | Runs tests across N worker processes | Suite > \~10 s, or always in CI | `-n auto`; group shared-resource tests with `--dist loadgroup` + `@pytest.mark.xdist_group("duckdb")` |
| T2 | coverage.py (via pytest-cov) | Line + branch coverage; works with xdist | Every project | `--cov --cov-branch --cov-report=term-missing`; set `fail_under` in `[tool.coverage.report]` |
| T3 | hypothesis | Property-based testing: generates hundreds of inputs and shrinks failures to a minimal case | Parsers, validators, serialisation round-trips, anything with invariants | `@given(st.builds(MyModel))` builds Pydantic models from type hints; test `Model.model_validate(m.model_dump()) == m` |
| T4 | inline-snapshot (+ dirty-equals) | Writes expected values into your test source; `--inline-snapshot=fix` updates them; dirty-equals matchers handle volatile fields | API responses, model dumps, large dicts, CLI output | `assert resp.json() == snapshot()`, run once to fill; `IsNow()`, `IsUUID`, `IsInt()` for volatile parts |
| T5 | anyio pytest plugin | Runs `async def` tests; ships with anyio (FastAPI already depends on it) | FastAPI, httpx2 async, Prefect async tasks | `@pytest.mark.anyio`, plus an `anyio_backend` fixture returning `"asyncio"` |
| T6 | respx | Mocks httpx at the transport layer (for httpx2, confirm support first; httpx2.MockTransport always works) | Any code calling external HTTP | `@respx.mock` / `respx.get(url).respond(json=...)` |
| T7 | time-machine | Freezes or moves time (fast, C-level) | Scheduling, TTLs, Prefect schedules | `@time_machine.travel("2026-01-01")` |
| T8 | pytest-randomly | Shuffles test order + seeds `random` | Catches hidden test-order coupling | Install and forget; `-p no:randomly` to debug |

### Notes on the two that change how you write tests

1. **inline-snapshot.** Pydantic's own team uses it with dirty-equals. Its founder calls it transformative for writing pytest tests. Workflow: write `assert result == snapshot()`, run `pytest --inline-snapshot=create`, review the diff it wrote into your test file, and commit. When behaviour changes intentionally, run `--inline-snapshot=fix` and review the diff again. This replaces hand-maintained expected-JSON fixtures.
2. **hypothesis.** Write a property, not examples: "for any valid `Trade`, dump then validate returns the same `Trade`". It finds edge cases you'd never type (empty strings, NaN, unicode, boundary ints) and saves failures in `.hypothesis/` so they replay. Use the `ci` profile with fewer examples and `derandomize=True` for deterministic CI.

### Config

```toml
[tool.pytest]
minversion = "9.0"
strict = true
testpaths = ["tests"]
addopts = ["-ra", "-n", "auto", "--cov", "--cov-branch", "--cov-report=term-missing"]

[tool.coverage.run]
source = ["src"]
branch = true

[tool.coverage.report]
fail_under = 85
skip_covered = true
exclude_also = ["if TYPE_CHECKING:", "raise NotImplementedError", "@overload"]
```

### Property-based testing with hypothesis, explained

An example-based test checks the cases you thought of. A property-based test states a rule that must hold for **every** input, and hypothesis generates hundreds of inputs trying to break it. When it finds a failure, it **shrinks** the input to the smallest case that still fails and remembers it.

**Example vs property:**

```python
# Example-based: 3 cases you thought of
def test_sort_examples():
    assert sort([3, 1, 2]) == [1, 2, 3]
    assert sort([]) == []
    assert sort([1]) == [1]


# Property-based: a rule for ALL lists of ints
from hypothesis import given, strategies as st


@given(st.lists(st.integers()))
def test_sort_properties(xs: list[int]) -> None:
    out = sort(xs)
    assert len(out) == len(xs)  # nothing lost or added
    assert all(a <= b for a, b in zip(out, out[1:]))  # ordered
    assert sorted(out) == sorted(xs)  # same elements
```

If `sort` breaks on duplicates of negative numbers, hypothesis won't report a random 40-element list. It shrinks to something like `xs=[-1, -1]` and prints that as the failing example.

**The five property patterns that cover most real code:**

| ID | Pattern | Rule | Your stack example |
| --- | --- | --- | --- |
| HP1 | Round-trip | `decode(encode(x)) == x` | `Trade.model_validate_json(t.model_dump_json()) == t` |
| HP2 | Invariant | Something is always true of the output | A portfolio's weights always sum to 1.0 ± 1e-9; no negative quantities after netting |
| HP3 | Idempotence | Doing it twice equals doing it once | `normalise(normalise(x)) == normalise(x)`; re-running a Prefect flow on the same data is a no-op |
| HP4 | Oracle | Fast/complex version agrees with a slow/obvious one | DuckDB aggregation == plain-Python sum over the same rows |
| HP5 | Stateful | Any sequence of operations keeps the system valid | `RuleBasedStateMachine`: random add/remove/settle calls on an order book never break its invariants |

**Pydantic makes generators free.** `st.builds(Trade)` reads your type hints and field constraints to generate valid instances. `st.from_type(...)` works for plain types.

```python
from hypothesis import given, strategies as st


@given(st.builds(Trade))
def test_trade_json_roundtrip(t: Trade) -> None:
    assert Trade.model_validate_json(t.model_dump_json()) == t
```

This single test typically finds the bugs nobody writes examples for: timezone-naive datetimes, NaN/inf floats, empty strings, unicode, `Decimal` precision, boundary ints.

**Running it well:**

1. A failing example is saved in `.hypothesis/` and replayed first next run. Gitignore that folder; CI is deterministic anyway (point 2).
2. Use profiles in `tests/conftest.py`: `settings.register_profile("ci", max_examples=200, derandomize=True)` and `settings.register_profile("dev", max_examples=50)`. Select with `HYPOTHESIS_PROFILE=ci` in CI.
3. When a bug is found, pin it as a regression with `@example(...)` above `@given`.
4. Mix both styles: 3–5 examples document intent; one property guards the edge cases.

### Worked demo: two real bugs found in 1.3 seconds (hypothesis 6.170, Pydantic 2.13)

The code under test is a plausible money-splitting function and a plain Pydantic model. Both look fine and would pass typical hand-written example tests.

```python
# money.py (version 1)
def allocate(total_pence: int, weights: list[float]) -> list[int]:
    """Split total_pence across accounts in proportion to weights."""
    s = sum(weights)
    return [round(total_pence * w / s) for w in weights]


class Trade(BaseModel):
    ticker: str
    qty: int
    price: float
    ts: datetime
```

**Step 1: write the properties.** No examples, just rules:

```python
# test_money.py
from hypothesis import given, strategies as st


@given(
    total=st.integers(min_value=0, max_value=10_000_000),
    weights=st.lists(st.floats(min_value=0.01, max_value=100), min_size=1, max_size=10),
)
def test_allocate_conserves_money(total: int, weights: list[float]) -> None:
    assert sum(allocate(total, weights)) == total  # no penny created or lost


@given(st.builds(Trade))
def test_trade_json_roundtrip(t: Trade) -> None:
    assert Trade.model_validate_json(t.model_dump_json()) == t
```

**Step 2: what hypothesis generates.** `st.builds(Trade)` reads the type hints and produces deliberately hostile values:

```text
Trade(ticker='µ\x05Þ¥ÖgÑOXs\U000e20e20\x9cR"...', qty=-7983114493, price=-5.220679496755306e+249, ts=datetime(790, 9, 30, 3, 50, 25, 30046, fold=1))
Trade(ticker="\x8c)dT\x91'", qty=-154276, price=-4.101801667831994e+18, ts=datetime(994, 3, 15, 4, 57, 36, 4140))
Trade(ticker='', qty=0, price=0.0, ts=datetime(2000, 1, 1, 0, 0))
```

That means control characters, astral-plane unicode, enormous negatives, year 790, the `fold` flag, and also the boring values. By default it runs 100 examples per test.

**Step 3: the results (real output, trimmed).**

```text
E       assert 0 == 1
E        +  where 0 = sum([0, 0])
E       Failing test case: test_allocate_conserves_money(
E           total=1,
E           weights=[1.0, 1.0],
E       )

E       pydantic_core.ValidationError: 1 validation error for Trade
E       price
E         Input should be a valid number [type=float_type, input_value=None, input_type=NoneType]
E       Failing test case: test_trade_json_roundtrip(
E           # The test always failed when commented parts were varied together.
E           t=Trade(
E               ticker='',  # or any other generated value
E               qty=0,  # or any other generated value
E               price=inf,
E               ts=datetime.datetime(2000, 1, 1, 0, 0),  # or any other generated value
E           ),
E       )
2 failed in 1.33s
```

Read the two reports:

1. **Shrinking.** The failing input it first hit was large and random. Hypothesis reduced it to the simplest case that still fails: split 1p between two equal accounts, and `round(0.5)` gives 0 twice (banker's rounding), so a penny vanishes. In a money system that's a reconciliation break.
2. **"or any other generated value".** Hypothesis explains which parts matter: only `price=inf`. Pydantic serialises `inf` to JSON `null`, and `null` doesn't validate back as a float. So any upstream feed that sends an infinite price produces records you can write but never read back.

**Step 4: fix the code, rerun.**

```python
def allocate(total_pence: int, weights: list[float]) -> list[int]:
    """Split total_pence by weight; largest-remainder so nothing is lost."""
    s = sum(weights)
    exact = [total_pence * w / s for w in weights]
    parts = [int(x) for x in exact]
    leftover = total_pence - sum(parts)
    by_remainder = sorted(range(len(exact)), key=lambda i: exact[i] - parts[i], reverse=True)
    for i in by_remainder[:leftover]:
        parts[i] += 1
    return parts


class Trade(BaseModel):
    ...
    price: FiniteFloat  # reject inf/NaN at the boundary
```

One more lesson surfaced on the rerun: `st.builds` doesn't read Pydantic's `FiniteFloat` constraint and kept generating `inf`, which the model now rejected at construction. Tell it explicitly with `st.builds(Trade, price=st.floats(allow_nan=False, allow_infinity=False))`. Final run, with `--hypothesis-show-statistics`:

```text
test_money.py::test_allocate_conserves_money:
    - 91 passing, 0 failing, and 17 invalid test cases
  - Stopped because settings.max_examples=100
test_money.py::test_trade_json_roundtrip:
    - 97 passing, 0 failing, and 0 invalid test cases
  - Stopped because settings.max_examples=100
2 passed in 0.27s
```

("Invalid" means examples hypothesis discarded itself, e.g. a float list it couldn't build within the bounds; that's normal.)

**The general shape:** write the invariant your domain already believes (money is conserved; what we write we can read), let hypothesis attack it, and fix the bug or tighten the type it finds.

## Type checking

The decision is Pyrefly now and ty when it hits 1.0. mypy is retired unless a mypy plugin is genuinely needed, and pyright stays as the correctness reference. As of late Nov 2026, Pyrefly is on 1.5 (stable release policy) and ty on 0.0.111 (no stability policy yet).

### The four checkers

| ID | Checker | Owner / language | Status | Speed | Strength | Weakness |
| --- | --- | --- | --- | --- | --- | --- |
| K1 | Pyrefly | Meta / Rust | Stable (1.0 May 2026, now 1.5) | 10–50x faster than mypy/pyright | Conformance >90%, mypy migration tooling, works inside Pylance | Ignores field-level Pydantic `Strict()` in default preset |
| K2 | ty | Astral (OpenAI) / Rust | Beta, 0.0.x | Fastest, especially incremental in the editor | First-class Pydantic support, fits uv + Ruff, `uv check` runs it | Breaking changes possible between any two versions; lower conformance today |
| K3 | pyright / basedpyright | Microsoft / TypeScript | Mature | Slow on big repos | Highest conformance (\~98%) | Speed; npm/node under the hood |
| K4 | mypy | Python community / Python | Mature (2.x) | Slowest, even with 2.0's parallelism | Plugin ecosystem | Lowest conformance of the big three; plugins are its only moat |

### Why Pyrefly wins today

1. It's stable, with a release policy, so CI won't break on a minor bump.
2. Its correctness is close to pyright's at Rust speed.
3. Migration is cheap: `pyrefly init` translates mypy config, `pyrefly infer` adds annotations, `pyrefly suppress` manages ignore comments, and `permissive-ignores` honours leftover mypy ignores.
4. Pydantic: Pyrefly and ty behave the same on lax-mode constructors, `None` for non-optional fields, `ConfigDict(strict=True)` and `extra="forbid"`. The only gap is field-level `Strict()`.

### Pyrefly support (VS Code, GitHub, other)

| ID | Surface | Support |
| --- | --- | --- |
| P1 | VS Code (standalone) | Official extension on the VS Code Marketplace and Open VSX (so Cursor/VSCodium too). It uses the Pyrefly in your project venv by default, so the editor matches CI |
| P2 | VS Code via Pylance | Since Oct 21, 2026, Pylance can use Pyrefly as its type checker via the new Type Server Protocol, keeping Pylance completions and Copilot integration. Needs Pylance 2026.4.1+ and Pyrefly 0.60.0+. Pyright remains the default, so you opt in |
| P3 | pytest in editor | Code Lens run buttons on tests, and actions to annotate fixture types (1.0) |
| P4 | Other editors | Neovim, Sublime, Jupyter Lab via LSP; notebooks in VS Code |
| P5 | GitHub Actions | No dedicated action needed: `uv run pyrefly check` after `setup-uv`. Pinned in `uv.lock`, so CI = laptop |
| P6 | PyCharm | Not verified here; check before relying on it |

**Recommended VS Code setup:** Pylance with Pyrefly as the checker (P2). You keep Copilot and Pylance's environment handling and get Pyrefly diagnostics, identical to CI.

### Config

```toml
[tool.pyrefly]
preset = "default"          # run `pyrefly init` to set this
project-includes = ["src", "tests"]
```

### ty migration watch (for your Pydantic-heavy code)

ty is the likely end state: one vendor for uv + Ruff + ty, `uv check` built in, and it already reads field-level `Strict()`. Migrate when all of these are true:

- [ ] ty reaches 1.0 with a stated stability policy
- [ ] ty passes your own codebase with ≤ the Pyrefly diagnostic count (run both in CI as non-blocking for one sprint)
- [ ] ty's VS Code extension or Pylance TSP integration is stable
- [ ] Pydantic, FastAPI and Prefect patterns you use have no open ty issues

Until then, run `uvx ty check` as a non-blocking CI job (`continue-on-error: true`) so you see the gap closing.

## prek (git hooks)

prek runs your checks automatically on `git commit` (and optionally `git push`), so broken formatting, lint errors and leaked secrets never reach a PR. It is a Rust drop-in replacement for pre-commit that reads the same config. CPython, Airflow, Ruff and Typer use it.

### What a hook manager does

1. `prek install` writes a small script into `.git/hooks/pre-commit`.
2. On each commit, Git calls it, and prek runs every configured hook against only the staged files.
3. If a hook fails or modifies files (e.g. Ruff reformats), the commit is aborted. You `git add` the fixes and commit again.
4. The same config runs in CI (`prek run --all-files`), so hooks aren't optional: skipping them locally just fails the PR.

### Why prek over pre-commit

| ID | Benefit | Detail |
| --- | --- | --- |
| K1 | No Python runtime needed | A single binary; pre-commit needs its own Python + virtualenvs |
| K2 | Faster, half the disk | Built-in Rust versions of the common hooks (trailing whitespace, YAML/TOML checks, large files) |
| K3 | Drop-in | Existing `.pre-commit-config.yaml` works unchanged; just swap the command |
| K4 | Better CLI | `prek run --directory src/`, `prek run --last-commit` |
| K5 | Monorepos | Workspace mode, a config per sub-project |
| K6 | TOML option | Native `prek.toml` as an alternative to YAML |

### The key design choice: hooks call uv, not their own envs

Classic pre-commit installs a separate copy of Ruff, Pyrefly etc. per hook, at versions pinned in the YAML. That creates a second source of truth that drifts from `uv.lock`. Instead, use `repo: local` hooks that run `uv run ...`, so every tool version comes from `uv.lock` and hooks, editor and CI all agree.

```yaml
# .pre-commit-config.yaml (read by prek)
default_install_hook_types: [pre-commit, pre-push]
repos:
  - repo: builtin          # prek's Rust-native hooks, zero setup
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-yaml
      - id: check-toml
      - id: check-added-large-files
      - id: check-merge-conflict
      - id: detect-private-key

  - repo: local            # versions come from uv.lock
    hooks:
      - id: uv-lock
        name: uv lock --check
        entry: uv lock --check
        language: system
        files: ^(pyproject\.toml|uv\.lock)$
        pass_filenames: false
      - id: ruff-format
        name: ruff format
        entry: uv run ruff format
        language: system
        types: [python]
      - id: ruff-check
        name: ruff check
        entry: uv run ruff check --fix
        language: system
        types: [python]
      - id: pyrefly
        name: pyrefly
        entry: uv run pyrefly check
        language: system
        pass_filenames: false
        stages: [pre-push]   # whole-project check: on push, not every commit
```

### Setup

1. Install once per machine: `uv tool install prek`.
2. In each repo: `prek install` (put it in `just setup`).
3. Before the first commit on an existing repo: `prek run --all-files`.
4. In CI: `j178/prek-action` or `uvx prek run --all-files`.

Rule: fast, file-local checks run on `pre-commit`. Whole-project checks (type check, tests) run on `pre-push` and in CI.

### Hooks installed automatically on clone

Git deliberately never installs or runs hooks that come from a cloned repo. If it did, `git clone` would be remote code execution. So there is no per-repo native switch. What works is a **one-time per-machine setup** that makes every future clone install prek itself.

| ID | Mechanism | Native? | Effect | Verdict |
| --- | --- | --- | --- | --- |
| G1 | `init.templateDir` + `prek init-templatedir` | Git-native template dir | Every `git clone`/`git init` copies a prek shim into `.git/hooks`. The shim runs prek if the repo has a config, and does nothing otherwise | **Use this** |
| G2 | Config-based hooks (`hook.<name>.command` + `hook.<name>.event` in git config) | Git-native (recent Git) | Hooks defined in your global gitconfig instead of `.git/hooks` | Works, but it's still your config, not the repo's; G1 is simpler with prek |
| G3 | `core.hooksPath` pointing at a committed folder | Native | Still needs a `git config` per clone | No |
| G4 | `just setup` runs `prek install` | No | Explicit first command after clone | Keep as fallback |
| G5 | CI runs `prek run --all-files` | — | Anyone who skipped hooks fails the PR anyway | **Always**. This is the real enforcement |

**One-time machine setup** (put it in your dotfiles/Ansible so every machine gets it):

```bash
uv tool install prek
mkdir -p ~/.git-template
prek init-templatedir ~/.git-template
git config --global init.templateDir ~/.git-template
```

From then on every `git clone` gets the hook. For repos you already have, re-running `git init` inside them copies missing template hooks without touching anything else, or just run `prek install`.

For the team, document it in the template README and rely on G5. Local hooks are a convenience; CI is the gate.

### How the template-dir trick works (tested, prek 0.5.12, git 2.43)

1. Git has a **template directory**. On every `git init` and `git clone`, git copies its contents into the new `.git/` folder. Normally it holds git's sample hooks (`*.sample`, inactive).
2. `prek init-templatedir ~/.git-template` writes a small `hooks/pre-commit` script there. The script just calls prek, and prek reads the repo's own config. If the repo has no prek config, the script does nothing, so it's harmless in repos that don't use prek.
3. `git config --global init.templateDir ~/.git-template` makes every future clone use that folder.
4. Result: the *mechanism* is installed by you once per machine, and the *rules* come from each repo's committed config. That's why it's safe in a way auto-running repo hooks wouldn't be: git only ever runs a script you put there, never one the remote supplied.

**Test run:** a repo with trailing-whitespace and end-of-file hooks, cloned twice.

```text
$ prek init-templatedir tmpl
Installed Git hook at `tmpl/hooks/pre-commit`

--- clone WITHOUT template:
(no hooks)
--- clone WITH template:
pre-commit

$ printf 'trailing space   \n' > b.txt && git add b.txt && git commit -m test
trim trailing whitespace.................................................Failed
- hook id: trailing-whitespace
- exit code: 1
- files were modified by this hook
  Fixing b.txt
fix end of files.........................................................Passed
$ git status --short
AM b.txt          # commit blocked; file fixed, ready to re-add
```

**Details worth knowing:**

- **Hook types.** By default the template installs `pre-commit`. Your config's `default_install_hook_types: [pre-commit, pre-push]` covers the others once prek runs `install` in that repo. For the template dir, pass `--hook-type pre-push` (and `commit-msg` if you adopt Conventional Commits) so they're present from the first clone.
- **Existing clones.** Running `git init` inside an existing repo copies only *missing* hooks from the template, so it's safe to run across all your checkouts.
- **Bypass.** `git commit --no-verify` skips hooks. That's fine for a WIP commit, and it's why CI also runs `prek run --all-files`.
- **Per-machine automation.** Put the four setup commands in your dotfiles/Ansible role, so a new laptop or VM is configured before the first clone.
- **Config-based hooks (`hook.<name>.command` in git config).** Newer git can define hooks in config instead of files. It's a cleaner way to manage *your personal* hooks across repos, but it doesn't change the security model, and the template-dir approach already works with prek today.

## Docs: Zensical + mkdocstrings

Zensical builds the docs website from Markdown files; mkdocstrings fills in API reference pages from your docstrings and type hints. Together they give you a FastAPI/Pydantic-style docs site with the API reference generated from code, so it never drifts. Caveat: Zensical is still 0.0.x (alpha), but it is where the MkDocs ecosystem has moved.

### Why not plain MkDocs + Material any more

- Material for MkDocs stopped new features at 9.7.0 (Nov 2025). Critical-fix support was promised through November 5, 2026, so it is now unsupported.
- MkDocs itself is in turmoil. 1.6.1 (Aug 2024) is the last release. The 2.0 rewrite drops plugins, and in March 2026 a maintainer dispute briefly fought over PyPI access to block it.
- There are three successors: **Zensical** (from the Material + mkdocstrings team, reads `mkdocs.yml`, \~5x faster builds, most likely to succeed), **ProperDocs** (drop-in MkDocs 1.x fork) and **MaterialX** (Material fork).

### How each piece works

| ID | Piece | What it does | How |
| --- | --- | --- | --- |
| D1 | Zensical | Static site generator: `docs/*.md` to HTML site with nav, search, dark mode, admonitions, code annotations, tabs | Rust core + Python Markdown extensions; config in `zensical.toml` (or an existing `mkdocs.yml`); `zensical serve` for live reload, `zensical build` to output `site/` |
| D2 | mkdocstrings | Turns `::: mypkg.module` in any Markdown page into rendered API docs | A plugin with language handlers; the Python handler does the work |
| D3 | mkdocstrings-python (Griffe) | Reads your package statically (it doesn't import it), extracts signatures, type hints, docstrings, Pydantic fields | Parses Google-style docstrings (matches the Ruff `D` convention), cross-links types to Python/Pydantic docs via `objects.inv` |
| D4 | Zensical modules | Plugin system replacing MkDocs plugins | Module API opened to third parties in 2026; MkDocs plugin configs are being auto-mapped |

mkdocstrings status in Zensical: preliminary support shipped in 0.0.11, cross-references in 0.0.17, `objects.inv` in 0.0.19, reaching feature parity with MkDocs for API docs. Backlinks were still listed as missing.

### Minimal setup

```toml
# zensical.toml
[project]
site_name = "myproj"
repo_url = "https://github.com/<your-gh-user>/myproj"

[project.plugins.mkdocstrings.handlers.python]
paths = ["src"]
inventories = ["https://docs.python.org/3/objects.inv", "https://docs.pydantic.dev/latest/objects.inv"]

[project.plugins.mkdocstrings.handlers.python.options]
docstring_style = "google"
show_source = false
show_signature_annotations = true
```

```markdown
<!-- docs/reference/models.md -->
# Models

::: myproj.models
```

1. `uv add --group docs zensical mkdocstrings-python`
2. `uv run --group docs zensical serve` while writing.
3. Deploy: GitHub Actions builds `site/` and publishes to GitHub Pages on every push to `main` (see CI/CD).
4. Keep code samples honest: Ruff 0.16 now formats Markdown code blocks, and `pytest-examples` can execute them.

### Decision rule

- **New projects:** Zensical.
- **Existing MkDocs + Material sites:** point Zensical at the existing `mkdocs.yml` first. If a plugin you depend on isn't mapped yet, stay put (or use ProperDocs) and re-check quarterly.
- **If the docs are business-critical or internal to a company** and alpha status is unacceptable, Sphinx + MyST is the conservative fallback.

### Companion tools that round out the docs stack

Zensical renders and mkdocstrings documents the API. These add versioning, API-stability checks, executable examples and quality gates.

| ID | Tool | Role | How it fits | Adopt |
| --- | --- | --- | --- | --- |
| DC1 | Griffe | The engine under mkdocstrings-python; also `griffe check` | `griffe check mypkg` compares current code to the latest Git tag and fails on breaking API changes (removed params, changed kinds). `-f github` gives PR annotations | **Yes** for libraries: pairs with the deprecation procedure |
| DC2 | mike (Zensical fork) | Versioned docs (`/1.2/`, `/latest/`) on GitHub Pages | Zensical has no native versioning yet; its fork of mike bridges until it does: `pip install git+https://github.com/squidfunk/mike.git`, `[project.extra.version] provider = "mike"` | Libraries with users on old versions |
| DC3 | pytest-examples | Runs and formats code blocks in docs/docstrings as tests | Pydantic built it so its examples never go stale. Add to `just test` | **Yes** |
| DC4 | pymdown-extensions | Tabs, admonitions, snippets (include files), task lists, highlighting | Zensical uses Python Markdown extensions, so these come along; `--8<--` snippets let docs include real source files | Yes (via config) |
| DC5 | Mermaid | Diagrams as code in fenced blocks | Rendered by the theme; diagrams live next to prose and diff in PRs | Yes |
| DC6 | lychee | Fast link checker (Rust) for built site or Markdown | `lychee site/` in docs CI; schedule weekly for link rot | Yes |
| DC7 | Vale | Prose linter: style guide rules (terminology, passive voice, banned words) | Your own vocabulary file enforces product names and banned terms | Team docs |
| DC8 | typos | Spell-check Markdown + code | Already in the hygiene list | Yes |
| DC9 | mkdocs-llmstxt equivalent | `llms.txt` for AI agents reading your docs | Not available for Zensical yet; post-build script for now | Later |

The docs CI job becomes: `zensical build` (treat warnings as errors) then `lychee site/`, then the pytest-examples tests (part of `just test`), then `griffe check` (libraries only), then deploy (or `mike deploy --push --update-aliases X.Y latest`).

### Mermaid in Zensical

Mermaid is built in: add one block to `zensical.toml`, and any ```` ```mermaid ```` code block renders as a diagram. The runtime loads only on pages that use it, and diagrams follow the site's fonts and light/dark colours.

```toml
# zensical.toml (template-owned)
[project.markdown_extensions]
pymdownx.superfences.custom_fences = [
  { name = "mermaid", class = "mermaid", format = "pymdownx.superfences.fence_code_format" },
]
```

````markdown
```mermaid
flowchart LR
  A[Template tag] --> B[Renovate PR] --> C{CI green?}
  C -->|yes| D[Merge]
  C -->|no| E[Fix in template]
```
````

| ID | Diagram type | Zensical support | Use for |
| --- | --- | --- | --- |
| MM1 | Flowchart | Official, themed | Pipelines, request flows, decision logic |
| MM2 | Sequence | Official, themed | API calls between services, auth flows |
| MM3 | State | Official, themed | Order/trade lifecycles, Prefect flow states |
| MM4 | Class | Official, themed | Pydantic model relationships |
| MM5 | Entity-relationship | Official, themed | DuckDB schemas |
| MM6 | Gantt, pie, git graph, user journey, requirement | Renders, but not officially supported or themed; poor on mobile | Avoid in docs; fine in a README |

**Rules for the standard:**

1. Diagrams are code: they live in the Markdown next to the prose, diff in PRs and never go stale as exported PNGs.
2. Keep to the five official types so theming and dark mode work.
3. For custom colours, use Mermaid frontmatter inside the block with the `base` theme, and pick colours that read in both light and dark mode.
4. The same ```` ```mermaid ```` blocks also render on GitHub (READMEs, PRs) and in Obsidian, so one syntax works everywhere you write.

## Task runner: just

`just` is the single entry point for every project command. You type `just` and see the menu, and CI calls the same recipes, so there is one definition of "lint", "test" and "release". uv has no built-in task runner (a long-standing open request), so `just` fills that gap.

### Why just

| ID | Property | Why it matters |
| --- | --- | --- |
| J1 | Command runner, not a build system | None of make's `.PHONY`, tab or timestamp weirdness |
| J2 | `just` with no args lists every recipe with its doc comment | Self-documenting; you never need to remember commands |
| J3 | Single Rust binary, any language | Works for Python, Docker, Terraform and Ansible in one file, so it suits your homelab and IaC repos too |
| J4 | Stable since 1.0 | Backwards compatibility promised; unstable features are opt-in |
| J5 | Arguments, defaults, variadics, env vars, `.env` loading | Recipes act like a tiny CLI |
| J6 | `import` and `mod` | Share one standard justfile across all repos (single source of truth) |
| J7 | Shebang recipes | A recipe can be a Python script run by `uv run --script` |
| J8 | Attributes: `[group]`, `[confirm]`, `[private]`, `[no-cd]`, `[doc]` | Grouped menus, guard rails on destructive recipes |

### Standard justfile

```just
# justfile
set dotenv-load
set shell := ["bash", "-euo", "pipefail", "-c"]

# list recipes
default:
    @just --list --unsorted

# one-time setup after clone
[group('setup')]
setup:
    uv sync --all-groups
    prek install

# format + autofix
[group('dev')]
fix:
    uv run ruff format
    uv run ruff check --fix

# everything CI runs, in CI's order
[group('dev')]
check: lint types test

[group('dev')]
lint:
    uv lock --check
    uv run ruff format --check
    uv run ruff check

[group('dev')]
types:
    uv run pyrefly check

# run tests; pass extra args, e.g. `just test -k trades -x`
[group('dev')]
test *args:
    uv run pytest {{args}}

[group('deps')]
audit:
    uv audit  # preview: prints an experimental warning
    uv run deptry src

# bump all deps within constraints
[group('deps')]
upgrade:
    uv lock --upgrade
    just check

[group('docs')]
docs:
    uv run --group docs zensical serve

[group('release')]
[confirm('Tag and publish v{{version}}?')]
release version:
    uv version {{version}}
    git commit -am "release: v{{version}}"
    git tag v{{version}}
    git push --follow-tags
```

### Optimal use

1. Every repo has a justfile with at least: `setup`, `fix`, `check`, `test`. The muscle memory is the same everywhere.
2. CI calls `just check`, never raw tool commands. If CI fails, `just check` locally reproduces it exactly.
3. Put the shared recipes in a template repo and `import` them, or copy them in via your project template. Per-repo justfiles only add project-specific recipes (`just serve`, `just flow-deploy` for Prefect, `just db-shell` for DuckDB).
4. Use shebang recipes for anything beyond \~3 lines of shell: `#!/usr/bin/env -S uv run --script` plus PEP 723 deps keeps logic in Python.
5. Install once per machine with `uv tool install rust-just` (or Homebrew). In Actions use `extractions/setup-just` or `taiki-e/install-action@just`.

### Alternative: poethepoet

Use poethepoet only when tasks must live inside `pyproject.toml` (e.g. a library where contributors shouldn't need another binary). It's Python-only, configured in `[tool.poe.tasks]` and run with `uv run poe <task>`. For you, `just` wins because the same tool covers your non-Python repos.

### just vs make

`just` is a language-agnostic command runner used in Rust, Go, infra and Python repos alike, not a Python tool. It's a full replacement for make **when your Makefiles are lists of commands**, which most are. Keep make only where you use it as a real build system (file targets rebuilt when inputs change).

| ID | Need | make | just |
| --- | --- | --- | --- |
| M1 | Pass arguments | `make test ARGS="-k foo"`, clunky | `just test -k foo`, real parameters with defaults and variadics |
| M2 | See available commands | Hand-written `help` target with grep hacks | `just` (or `just --list`), auto-generated from doc comments, grouped |
| M3 | Commands vs files | Every command target needs `.PHONY` or it silently skips if a file of that name exists | No file semantics at all; recipes always run |
| M4 | Multi-line logic | Each line runs in a separate shell; `$$` escaping; `\` continuations | `set shell` once; shebang recipes run a whole block in bash, Python (`uv run --script`) or anything |
| M5 | Whitespace | Tabs required; spaces give a cryptic error | Any consistent indentation |
| M6 | `.env` files | Manual include + export tricks | `set dotenv-load` |
| M7 | Errors | `*** missing separator. Stop.` | Points at the line and says what's wrong; `just --fmt --check` formats justfiles |
| M8 | Composition | `include` | `import` (merge) and `mod` (namespaced: `just docs build`) |
| M9 | Safety | — | `[confirm]` on destructive recipes; `[private]` helpers |
| M10 | Incremental builds from file timestamps | **Yes, its core strength** | No. Not a build system |
| M11 | Pre-installed everywhere | **Yes** (macOS, Linux, CI images) | No: one binary (`uv tool install rust-just`, `brew`, `extractions/setup-just`) |

**Recommendation for you:**

1. Standardise on `just` as the entry point everywhere: Python, homelab, Ansible, Docker repos. That gives you one muscle memory across every repo, which is the same benefit you value in make.
2. Keep muscle memory and compatibility with a two-line `Makefile` shim in the template, so `make test` still works for colleagues and tools that expect make:

```makefile
# Makefile — forwards everything to just
%:
	@just $@
```

3. Where you generate derived artifacts from declarative config (true file-dependency builds), keep make for that job, called from a just recipe. Or use a purpose-built tool, but don't force just to be a build system.

### Side by side: same three commands in make and just (real run: GNU Make 4.3, just 1.59)

```makefile
# Makefile
test:
	@echo "running pytest $(ARGS)"

lint:
	@echo "running ruff"

release:
	VERSION=$(V); echo "tagging $$VERSION"
	echo "pushing $$VERSION"
```

```just
# justfile
# list recipes
default:
    @just --list

# run tests; extra args go to pytest
[group('dev')]
test *args:
    @echo "running pytest {{args}}"

# lint everything
[group('dev')]
lint:
    @echo "running ruff"

# tag and push a release
[group('release')]
[confirm('Release v{{version}}?')]
release version:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "tagging v{{version}}"
    echo "pushing v{{version}}"
```

**1. "What can I run here?"**

```text
$ make
running pytest                 ← ran the first target (the tests!) instead of listing
$ just
Available recipes:
    default         # list recipes
    [dev]
    lint            # lint everything
    test *args      # run tests; extra args go to pytest
    [release]
    release version # tag and push a release
```

**2. Passing arguments**

```text
$ make test ARGS="-k trades -x"     ← you must know the variable name
running pytest -k trades -x
$ just test -k trades -x            ← like any CLI
running pytest -k trades -x
```

**3. A file called `test` appears in the repo** (a test output, a folder):

```text
$ make test
make: 'test' is up to date.        ← silently skipped; tests never ran
$ just test
running pytest
```

**4. A variable used across lines**

```text
$ make release V=1.2.0
tagging 1.2.0
pushing                             ← empty: each make line is a new shell, VERSION is gone
$ just --yes release 1.2.0
tagging v1.2.0
pushing v1.2.0
```

That make bug is silent. It exits 0 and would "push" nothing.

**5. Forgetting an argument / typos**

```text
$ just release
error: recipe `release` got 0 positional arguments but takes 1
usage:
    just release version
$ just tset
error: justfile does not contain recipe `tset`
Did you mean `test`?
$ make tset
make: *** No rule to make target 'tset'.  Stop.
```

**Verdict:** make's semantics are built for files ("rebuild X if Y is newer"). For command menus, which is what almost every Makefile in a Python repo is, those semantics produce silent wrong behaviour (cases 3 and 4). just removes that whole class of bug and adds discoverability. The `Makefile` shim keeps `make test` working, so nobody's habits break.

## Dependency hygiene and quality-of-life tooling

The goal is that dependencies update themselves through reviewed PRs, nothing unused or undeclared survives, and supply-chain attacks hit a time buffer and a malware check before they hit your code. Five tools plus two uv settings do it.

| ID | Tool | Job | Runs | Effort to adopt |
| --- | --- | --- | --- | --- |
| H1 | Renovate | Opens PRs for dependency, Actions and uv-version bumps; refreshes `uv.lock` on a schedule | GitHub App, weekly | 10 min, one JSON file |
| H2 | `exclude-newer` cooldown | uv ignores releases younger than N days | Every lock | One line |
| H3 | `UV_MALWARE_CHECK=1` | Blocks a sync if a locked package has an OSV malware advisory | CI + local env | One env var |
| H4 | `uv audit` (pip-audit as fallback) | Known CVEs + deprecated/adverse packages in the lock | CI, daily schedule | One recipe |
| H5 | deptry | Finds missing (DEP001), unused (DEP002), transitive (DEP003) and misplaced-dev (DEP004) deps | CI | `uv add --dev deptry` |
| H6 | zizmor | Security linter for your GitHub Actions workflows: template injection, leaked credentials, excessive permissions, unpinned actions | CI on workflow changes | `zizmorcore/zizmor-action` |
| H7 | typos | Fast spell-checker for code, comments and docs (low false positives) | prek hook | One hook |

### How they fit together

1. **Cooldown + Renovate must agree.** Renovate supports uv: it reads `uv.lock`, updates both `pyproject.toml` and the lock, and `lockFileMaintenance` refreshes transitive deps. The uv docs recommend matching Renovate's `minimumReleaseAge` to your `exclude-newer`, otherwise Renovate opens PRs that uv can't lock.
2. **Malware check + cooldown cover different windows.** The malware check only knows about published advisories, so brand-new compromises slip through. The cooldown covers that window. Real 2026 incidents show why: in March, a compromised GitHub Action was used to steal secrets and backdoor LiteLLM on PyPI.
3. **Audit runs on a schedule, not only on PRs.** CVEs get published against versions you already locked, so a daily cron job catches them with no code change.
4. **deptry runs per PR.** It catches `import polars` added without `uv add polars` (works locally because of a transitive dep, breaks in prod later).

### Renovate config

```json5
// renovate.json5
{
  $schema: "https://docs.renovatebot.com/renovate-schema.json",
  extends: ["config:recommended", ":semanticCommits", "helpers:pinGitHubActionDigests"],
  minimumReleaseAge: "7 days",          // = exclude-newer
  lockFileMaintenance: { enabled: true, schedule: ["before 6am on monday"] },
  schedule: ["before 6am on monday"],
  packageRules: [
    { matchUpdateTypes: ["patch", "minor"], matchDepTypes: ["dependency-groups"], automerge: true },
    { matchPackageNames: ["ruff", "pyrefly", "ty"], groupName: "python tooling" },
  ],
}
```

Rule: dev tooling patch/minor auto-merges if `just check` passes. Runtime deps always get a human review. One Monday batch per week, not a constant drip of PRs.

### deptry config

```toml
[tool.deptry.per_rule_ignores]
DEP002 = ["uvicorn"]   # used via CLI, not imported
```

Dependabot also supports `uv.lock`, but Renovate is more configurable (grouping, cooldown, lock maintenance, Actions digest pinning). Pick Renovate.

### H1 Renovate in depth

Renovate is a bot that reads every dependency declaration in a repo, checks for newer versions, and opens PRs that update both the declaration and the lockfile. It covers your whole repo, not just Python.

**What it manages in your repos:**

| ID | Manager | Updates |
| --- | --- | --- |
| RV1 | `pep621` / uv | `pyproject.toml` + `uv.lock` (direct deps, groups) |
| RV2 | `lockFileMaintenance` | Transitive deps in `uv.lock` on a schedule |
| RV3 | `github-actions` | `uses:` versions, pinned to commit SHAs with `helpers:pinGitHubActionDigests` |
| RV4 | `pre-commit` | Hook `rev:` pins in the prek config (for any non-local hooks) |
| RV5 | `dockerfile` / `docker-compose` | Base images, e.g. `python:3.14-slim` and the `ghcr.io/astral-sh/uv` image |
| RV6 | `copier` | Bumps `.copier-answers.yml` to a new template tag and runs `copier update`, so template changes roll out as PRs (see the config-sync section) |
| RV7 | `regex` / custom managers | Anything else: versions in a justfile, `required-version` for uv, tool versions in docs |

**How to run it:**

1. Install the Renovate GitHub App on your account/org (free). Mend-hosted, no infra.
2. First run opens an **onboarding PR** with a `renovate.json5`; merge it.
3. Renovate keeps a **Dependency Dashboard** issue per repo: every pending update, rate-limited ones, errors, and checkboxes to trigger an update on demand. This is your weekly review surface.
4. Put shared config in one repo and have every repo just say `extends: ["github><your-gh-user>/renovate-config"]`. Change policy once, apply everywhere.

**Policy knobs that matter:** `schedule` (batch weekly), `groupName` (one PR for related bumps), `automerge` + `platformAutomerge` (merges only when required checks pass; needs branch protection), `minimumReleaseAge` (cooldown), `rangeStrategy` (`bump` for apps, `widen` for libraries), `vulnerabilityAlerts` (security fixes bypass the schedule).

### H2 Cooldown in depth

Most malicious package releases are detected and yanked within hours to days. A cooldown means you never resolve a version younger than N days, so the ecosystem's detection runs before the release can reach you.

- **uv:** `exclude-newer = "7 days"` (relative durations since uv 0.9.17). The window is recorded in `uv.lock`, so a teammate's lock matches CI.
- **Exemptions:** `exclude-newer-package = { cryptography = false }` for packages where fast security patches matter more than the cooldown.
- **Emergency override:** for a CVE fix released today, temporarily exempt that one package, lock, then remove the exemption once the window passes.
- **Renovate must match:** `minimumReleaseAge: "7 days"`. Otherwise Renovate opens PRs for versions uv refuses to lock.
- **Known gap:** Renovate's `lockFileMaintenance` doesn't apply `minimumReleaseAge` to transitive deps. uv's `exclude-newer` does, because it's applied at resolution, which is why the cooldown lives in uv, not only in Renovate.

### More tools in the deptry / zizmor / typos class

Grouped by what they protect. **Tier 1** = every repo via the template; **Tier 2** = services/apps; **Tier 3** = published libraries.

**Supply chain and CI security (H5/H6 class)**

| ID | Tool | What it catches | Tier |
| --- | --- | --- | --- |
| X1 | actionlint | Workflow syntax/type errors, bad expressions, shellcheck on `run:` steps. It's the correctness complement to zizmor (security) | 1 |
| X2 | GitHub secret scanning + push protection | Blocks pushes containing credentials. Built in, turn it on | 1 |
| X3 | gitleaks | Secrets in history and diffs, locally and in CI; catches what push protection doesn't (other forges, history) | 1 |
| X4 | OpenSSF Scorecard | Scores repo security posture (branch protection, pinned deps, token permissions), runs as an Action | 1 |
| X5 | StepSecurity harden-runner | Restricts network egress from Actions runners: a compromised step can't phone home | 2 |
| X6 | osv-scanner | Vulnerabilities across every lockfile type in a repo (Python, npm, Go, containers): broader than `uv audit` | 2 |
| X7 | Trivy / Grype | CVEs in built container images | 2 (pin the action by SHA: `trivy-action` itself was abused in a March 2026 supply-chain attack) |
| X8 | pip-licenses (via `uvx`) | Licence inventory of deps; fail on GPL/AGPL in proprietary code | 2 |

**Code structure and API health (deptry class)**

| ID | Tool | What it catches | Tier |
| --- | --- | --- | --- |
| X9 | import-linter | Architecture contracts: "`domain` must not import `api`", "layers: api > services > domain > infra" | 2 |
| X10 | tach | Module boundaries + declared public interfaces between modules (Rust, fast) | 2 (pick import-linter or tach, not both) |
| X11 | vulture | Dead code (unused functions/classes) across modules, which Ruff can't see | 2 |
| X12 | griffe check | Breaking public-API changes vs last tag | 3 |
| X13 | validate-pyproject | `pyproject.toml` schema errors | 1 |
| X14 | check-wheel-contents | Packaging mistakes in the built wheel (stray files, missing modules) | 3 |

**Non-Python files (H7 class)**

| ID | Tool | Files | Tier |
| --- | --- | --- | --- |
| X15 | typos | Spelling in code, comments, docs; low false positives; `_typos.toml` for project words; `typos -w` fixes | 1 |
| X16 | check-jsonschema | Validates GitHub workflows, Renovate config, Dependabot, any JSON/YAML against SchemaStore schemas | 1 |
| X17 | taplo | TOML formatter + schema-aware linter (`pyproject.toml`, `zensical.toml`) | 1 |
| X18 | yamllint / yamlfmt | YAML style + correctness | 1 |
| X19 | shellcheck + shfmt | Shell scripts (including justfile shebang recipes extracted as files) | 1 |
| X20 | markdownlint-cli2 or mdformat | Markdown consistency | 1 |
| X21 | hadolint | Dockerfile best practices | 2 |
| X22 | sqlfluff (`dialect = duckdb`) | SQL files: lint + format, DuckDB dialect supported | 2 (if you keep SQL in files) |
| X23 | lychee | Broken links in Markdown/docs | 1 |
| X24 | editorconfig-checker | `.editorconfig` compliance for every file type | 1 |

**Release hygiene (libraries)**

| ID | Tool | Role |
| --- | --- | --- |
| X25 | commitizen or conventional-pre-commit | Enforce Conventional Commits in a `commit-msg` hook |
| X26 | git-cliff | Changelog generated from Conventional Commits |
| X27 | python-semantic-release or release-please | Computes the next version from commits, tags, releases |

All Tier 1 tools run from the template's prek config + `just lint`, so adopting one means changing the template once (config-sync section).

## CI/CD on GitHub Actions

CI is a thin wrapper around `just`. Each job installs uv with `astral-sh/setup-uv` (now v9), runs `uv sync --locked`, then runs a `just` recipe. Tests run across every supported Python version, and releases go to PyPI by Trusted Publishing with attestations, with no stored tokens.

### Workflow layout

| ID | Workflow | Trigger | Jobs |
| --- | --- | --- | --- |
| W1 | `ci.yml` | PR, push to `main` | `check` (lint + types + deptry), `test` matrix over supported Pythons, `audit` |
| W2 | `scheduled.yml` | Daily cron | `uv audit` against current lock; `ty` shadow check (non-blocking) |
| W3 | `release.yml` | Tag `v*` | build, publish to PyPI (Trusted Publishing + attestations), GitHub Release |
| W4 | `docs.yml` | Push to `main` | `zensical build`, deploy to GitHub Pages |
| W5 | `zizmor.yml` | Changes under `.github/` | Workflow security lint |

### `ci.yml`

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
env:
  UV_MALWARE_CHECK: "1"
  FORCE_COLOR: "1"
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with: { persist-credentials: false }
      - uses: astral-sh/setup-uv@v9         # Renovate pins this to a SHA
        with: { enable-cache: true }
      - uses: extractions/setup-just@v3
      - run: uv sync --locked
      - run: just lint types
      - run: uv run deptry src
      - uses: j178/prek-action@v1          # hooks = same as local

  test:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        python: ["3.13", "3.14", "3.15"]    # libraries: SPEC 0 window; apps: only the pinned version
    steps:
      - uses: actions/checkout@v5
        with: { persist-credentials: false }
      - uses: astral-sh/setup-uv@v9
        with: { enable-cache: true, python-version: "${{ matrix.python }}" }
      - uses: extractions/setup-just@v3
      - run: uv sync --locked
      - run: just test
```

### `release.yml` (libraries only)

```yaml
name: release
on:
  push:
    tags: ["v*"]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with: { persist-credentials: false }
      - uses: astral-sh/setup-uv@v9
      - run: uv build
      - uses: actions/upload-artifact@v5
        with: { name: dist, path: dist/ }
  publish:
    needs: build
    runs-on: ubuntu-latest
    environment: pypi                       # add a required reviewer here
    permissions:
      id-token: write                       # Trusted Publishing
    steps:
      - uses: actions/download-artifact@v5
        with: { name: dist, path: dist/ }
      - uses: pypa/gh-action-pypi-publish@release/v1
```

### Rules

1. Every job calls `just` recipes. The YAML contains no tool flags, so local and CI can't drift.
2. Always `uv sync --locked`. A stale lock fails the build.
3. Set least privilege: `permissions: contents: read` at the top, and grant `id-token: write` only on the publish job.
4. Pin actions to commit SHAs (Renovate's `helpers:pinGitHubActionDigests` maintains them), and set `persist-credentials: false` on checkout. zizmor enforces both.
5. Publish with `pypa/gh-action-pypi-publish` rather than `uv publish`. Both do Trusted Publishing, but `uv publish` doesn't generate PEP 740 attestations, while the PyPA action does by default.
6. Releases are gated by a GitHub `environment` with a required reviewer. A tag alone can't ship to PyPI.
7. For apps (not libraries), replace `release.yml` with a Docker build using the uv pattern in the uv section, push to GHCR, and deploy.

## Python version policy

Apps run one pinned Python: the newest minor once it reaches x.y.2, adopted by end of April each year. Libraries support every Python released in the last 3 years (SPEC 0). As of Nov 2026, that means apps run 3.14 (moving to 3.15 by April 2027) and libraries support 3.13–3.15.

### Inputs the policy is built on

- CPython ships a new minor every October. Each gets 2 years of bugfixes, then security-only fixes, and reaches end of life 5 years after release.
- SPEC 0 (endorsed by NumPy, SciPy, xarray and others) drops a Python version 3 years after its initial release and a core dependency 2 years after release.

### Current state (Nov 2026)

| ID | Python | Released | CPython phase | End of life | Apps | Libraries |
| --- | --- | --- | --- | --- | --- | --- |
| V1 | 3.15 | 2026-10-09 | Bugfix | 2031-10 | Canary in CI; adopt by Apr 2027 | Supported (CI non-blocking until 3.15.2) |
| V2 | 3.14 | 2025-10-07 | Bugfix | 2030-10 | **Pinned** | Supported |
| V3 | 3.13 | 2024-10-07 | Security | 2029-10 | Not allowed | Supported (floor) until Oct 2027 |
| V4 | 3.12 | 2023-10-02 | Security | 2028-10 | Not allowed | Dropped (SPEC 0, Oct 2026) |
| V5 | 3.11 and older | — | Security / EOL | — | Not allowed | Dropped |

### Rules

1. **Apps and services** (FastAPI, Prefect flows, CLIs) pin one version in `.python-version` and set `requires-python = "==3.14.*"`. One version means one test target and no compatibility code.
2. **Apps must run a version in the bugfix phase.** Security-only versions don't get regular bugfix releases.
3. **Libraries** set `requires-python = ">=<floor>"` with no upper cap. The floor is the oldest Python released within 3 years. CI tests every supported version.
4. **Ruff and Pyrefly read `requires-python`.** Raising the floor automatically unlocks newer syntax (`UP` rules) and type features, so never set `target-version` separately.
5. **Dependency floors (libraries):** use `>=` lower bounds only and no upper caps unless a breaking major is known. CI runs once with `uv sync --resolution lowest-direct` to prove the lower bounds actually work.

### Annual cycle

1. **October (x.y.0 ships):** add x.y to the library CI matrix as non-blocking (`continue-on-error`), and add an app canary job. `uv python install` gets it immediately.
2. **October (same week): drop the Python that just turned 3 in libraries.** Follow the deprecation procedure below.
3. **December–February (x.y.1, x.y.2):** make x.y blocking in library CI. File issues for any dependency without x.y wheels.
4. **By end of April: apps move to x.y.** Bump `.python-version` and `requires-python`, run `uv lock`, `just check`, deploy to staging, run for a week, then production. One PR per app, with no other changes in it.
5. **Ongoing:** `.python-version` pins the minor only (`3.14`), so patch releases arrive automatically: CI installs the latest 3.14.x, and locally you run `uv python upgrade`

### Deprecation procedure: dropping a Python version (libraries)

1. **One release ahead:** add a CHANGELOG entry: "vX.Y is the last release supporting Python 3.N".
2. **Drop PR:** raise the `requires-python` floor, remove the version from the CI matrix, run `uv lock`, then `uv run ruff check --fix --unsafe-fixes --select UP` to modernise syntax and delete outdated `sys.version_info` branches (`UP036`). Review the diff.
3. **Version bump:** minor (not patch). Old releases stay installable on the old Python because uv/pip honour `requires-python` and pick the last compatible release.
4. **Never drop a Python version in a patch release.**

### Deprecation procedure: your own APIs

1. Mark the old API with `@warnings.deprecated("Use new_thing() instead; removal in 3.0")`. It's in the stdlib from 3.13, and type checkers flag every call site at check time.
2. Keep it working for at least 2 minor releases or until the next major, whichever is later.
3. Turn `DeprecationWarning` into an error in your own test suite (`filterwarnings = ["error"]` in `[tool.pytest]`), so you never depend on your own deprecated APIs.
4. Remove it in the announced release and list it under "Removed" in the CHANGELOG.

## Runtime libraries

The runtime standard is Pydantic v2 + pydantic-settings for data and config, **httpx2** (not httpx) for HTTP, Typer for CLIs, structlog for logs with Logfire/OpenTelemetry for traces, and Polars alongside DuckDB for dataframes. The one material change in 2026 is httpx: it stalled, and Pydantic's fork httpx2 is now the maintained line.

| ID | Need | Standard | Version (Nov 2026) | Replaces | Watch-outs |
| --- | --- | --- | --- | --- | --- |
| L1 | Data models + validation | Pydantic v2 | 2.14 (Oct 2026) | dataclasses + manual checks, marshmallow, attrs for I/O | Read the "Changes" list on each minor; 2.13 changed subclass serialization behaviour |
| L2 | Config / secrets | pydantic-settings | follows Pydantic | python-dotenv + os.environ, dynaconf | One `Settings` class per app; never read `os.environ` elsewhere |
| L3 | HTTP client | httpx2 | 2.16 | requests, httpx | Same API as httpx; rename only. Check mocking libs (below) |
| L4 | CLI | Typer | 0.26 | argparse, click | Still 0.x. Cyclopts if you need unions/Literal-heavy signatures |
| L5 | Logging | structlog | stable | stdlib logging config | Render JSON in prod, pretty console locally |
| L6 | Tracing / observability | Logfire SDK (OpenTelemetry) | — | ad-hoc timing logs | OTel underneath, so traces can go to any OTel backend |
| L7 | DataFrames | Polars (+ DuckDB) | 1.x | pandas | Zero-copy via Arrow between DuckDB and Polars |

### L1–L2 Pydantic + pydantic-settings

Pydantic is the boundary layer. Everything entering the process (HTTP bodies, files, env, DuckDB rows) becomes a validated model, so the inside of your code works only with typed, trusted objects.

- **2.13 (Apr 2026):** polymorphic serialization, `exclude_if` for computed fields, private-attribute factories that can see validated data.
- **2.14 (Oct 2026):** Python 3.15 support (lazy imports, `TypeForm`), a stabilised `MISSING` sentinel, faster schema builds, and `TypeAdapter` results that type checkers can now see (`int | str` rather than `Unknown`). That matters for Pyrefly and ty.
- **Patterns to standardise:**
  1. `model_config = ConfigDict(strict=True, extra="forbid", frozen=True)` for internal domain models. Lax mode only at the edges where coercion is wanted (query params, CSV).
  2. `TypeAdapter` for validating non-model types (`list[Trade]`) instead of wrapper models.
  3. `model_validate_json()` directly on bytes. It skips `json.loads` and is much faster.
  4. Settings: `class Settings(BaseSettings)` with `SettingsConfigDict(env_prefix="MYAPP_", env_file=".env")`, `SecretStr` for secrets, instantiated once and injected (FastAPI `Depends`, Prefect block or parameter).

### L3 httpx2 (replaces httpx)

httpx's last stable release was 0.28.1 (Dec 2024), and 1.0 work moved to a private repository. Pydantic forked it as httpx2 in May 2026. The OpenAI SDK (3.0, Aug 2026) and the Anthropic SDK (1.0, Aug 2026) both moved to it, and Starlette's TestClient supports it.

- **What changed:** only names. The package/import, transport (`httpcore` to `httpcore2`), CLI, logger name and User-Agent were renamed; no other public API changed.
- **Migration:**
  1. `uv remove httpx && uv add httpx2`
  2. `import httpx` becomes `import httpx2`. Use `import httpx2 as httpx` for a minimal diff.
  3. If a dependency still imports `httpx`, call `httpx2.alias_httpx()` at the very top of the app entrypoint (apps only, not libraries).
  4. Logging config: logger name `httpx` becomes `httpx2`.
  5. Certificates: on Linux it loads OpenSSL's CA paths, so slim Docker images may need `ca-certificates` or `SSL_CERT_FILE`.
  6. Enforce it: Ruff `TID251` banned-api with `"httpx".msg = "Use httpx2"` and `"requests".msg = "Use httpx2"`.
- **Testing:** respx and pytest-httpx were written for httpx. Confirm httpx2 support before relying on them; `httpx2.MockTransport` (inherited from httpx) works regardless.
- **Usage rules:** always use a long-lived `Client`/`AsyncClient` (connection pooling), set explicit `timeout=`, and set `base_url` per upstream service.

### L4 Typer

Typer turns a typed function into a CLI. It comes from the same author and design family as FastAPI, so it gives you the same mental model.

- Use `Annotated[str, typer.Option(help=...)]` style everywhere (not default-value style).
- One `app = typer.Typer()` per project, sub-apps via `app.add_typer()`, entry point in `[project.scripts]` so `uv run myproj ...` and `uv tool install` both work.
- Alternative: **Cyclopts** reads help from docstrings, supports unions, and has its own parser rather than Click. Pick it for new standalone CLIs if Typer's limits bite. Don't mix both in one codebase.

### L5–L6 structlog + Logfire/OpenTelemetry

- **structlog** gives structured key-value logs: `log.info("trade_loaded", trade_id=t.id, rows=n)`. They're JSON in production, coloured console locally, with context binding (`log = log.bind(request_id=...)`) so every line carries IDs.
- **Logfire** is Pydantic's OpenTelemetry-based SDK. `logfire.instrument_fastapi()`, `instrument_httpx()` (works with httpx2), `instrument_pydantic()` and DuckDB/SQL instrumentation give you traces of where time goes with one line each. The backend is commercial, but the data is OTel, so it can be pointed elsewhere.
- **Rule:** logs answer "what happened", traces answer "where did the time go". Use structlog everywhere. Add Logfire/OTel to services (FastAPI, Prefect workers), not to libraries.

### L7 Polars + DuckDB

- **DuckDB** is the SQL engine and storage (files, Parquet, joins, aggregations). **Polars** is the in-process dataframe API for transformations that read better as method chains.
- They interoperate zero-copy via Arrow: `duckdb.sql("select ...").pl()` returns a Polars DataFrame, and DuckDB can query a Polars DataFrame variable by name directly.
- Use Polars **lazy** mode (`pl.scan_parquet(...)...collect()`) so the query optimiser sees the whole pipeline.
- Enforce with Ruff: `TID251` `"pandas".msg = "Use polars"` and `ICN` for `import polars as pl`. Pandas is allowed only at the boundary with libraries that demand it.

### Suggested Ruff banned-API block (ties the above together)

```toml
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"requests".msg = "Use httpx2"
"httpx".msg = "Use httpx2 (httpx is unmaintained)"
"pandas".msg = "Use polars (pandas only at library boundaries)"
"os.getenv".msg = "Read config via Settings (pydantic-settings)"
"datetime.datetime.utcnow".msg = "Use datetime.now(UTC)"
```

### L4 in depth: Typer, coming from click

Typer is a CLI framework by the author of FastAPI, **built on top of click**. You write a normal typed Python function; Typer reads the signature (types, defaults, `Annotated` metadata) and generates the click command, help text, validation, shell completion and Rich-formatted errors. It's the FastAPI idea ("the function signature is the interface") applied to CLIs.

**Same command, both ways:**

```python
# click
@click.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--limit", type=int, default=1000, show_default=True, help="Max rows")
@click.option("--dry-run", is_flag=True)
def load(path: Path, limit: int, dry_run: bool) -> None: ...


# Typer
app = typer.Typer(no_args_is_help=True)


@app.command()
def load(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    limit: Annotated[int, typer.Option(min=1, help="Max rows")] = 1000,
    *,
    dry_run: bool = False,
) -> None:
    """Load trades into DuckDB."""  # becomes the --help text
```

In the click version, types are declared twice (decorator and signature) and can drift. In Typer the signature is the single source of truth, so Pyrefly checks the same types your CLI enforces.

**click to Typer mapping:**

| ID | click | Typer |
| --- | --- | --- |
| TY1 | `@click.group()` | `app = typer.Typer()` |
| TY2 | `@group.command()` | `@app.command()` |
| TY3 | `group.add_command(sub)` | `app.add_typer(sub_app, name="db")` |
| TY4 | `@click.option("--x", type=int, default=1)` | `x: Annotated[int, typer.Option()] = 1` |
| TY5 | `@click.argument("x")` | `x: Annotated[str, typer.Argument()]` (or plain `x: str`) |
| TY6 | `click.Choice([...])` | an `Enum` type |
| TY7 | `envvar="MYAPP_TOKEN"` | `typer.Option(envvar="MYAPP_TOKEN")` |
| TY8 | `@click.pass_context` | `ctx: typer.Context` parameter |
| TY9 | group callback for global options | `@app.callback()` with the shared options |
| TY10 | `click.echo` | `typer.echo` or `rich.print` |
| TY11 | `click.testing.CliRunner` | `typer.testing.CliRunner` |

**Migration without a rewrite:** Typer apps *are* click apps underneath. `typer.main.get_command(app)` returns a click command, so you can add a new Typer sub-app into an existing click group with `cli.add_command(typer.main.get_command(sub_app), "sub")` and convert one command at a time.

**FastAPI-style patterns to standardise:**

1. **Settings as the dependency:** `@app.callback()` builds `Settings()` once (pydantic-settings) and stores it on `ctx.obj`. Commands read it from the context, just as FastAPI routes get it from `Depends(get_settings)`.
2. **Thin commands:** a command parses arguments, builds a Pydantic model, and calls a service function. No business logic in the CLI layer, so the same service is called from FastAPI, Prefect and the CLI.
3. **Entry point in `pyproject.toml`:** `[project.scripts] myproj = "myproj.cli:app"`, so `uv run myproj load x.parquet` works in-repo and `uv tool install` works globally.
4. **Tests:** `CliRunner().invoke(app, ["load", str(path)])` plus inline-snapshot on `result.output`.
5. **Keyword-only flags** (`*,` before booleans): satisfies Ruff `FBT` and reads better.

**Where Typer stops:** it doesn't validate with Pydantic natively and has limited support for union types. If a CLI takes rich structured input (a Pydantic model as parameters), Cyclopts handles that directly. Choose per project; don't mix.

### L5–L6 standard: one `observability.py` in every service

One module, generated by the template, configures structlog and Logfire identically everywhere. Local runs get pretty console logs. Production gets JSON logs plus traces. Tests and CI send nothing.

```python
# src/myproj/observability.py
import logging
import sys

import logfire
import structlog

# An error's local variables can hold secrets, and structlog prints them by default.
TRACEBACKS = structlog.processors.ExceptionRenderer(
    structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
)
CONSOLE = structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback)


def configure(*, service: str, level: str = "INFO", json: bool | None = None) -> None:
    """Configure logging + tracing. Call once, first thing in the entrypoint."""
    json = (not sys.stderr.isatty()) if json is None else json

    logfire.configure(
        service_name=service,
        send_to_logfire="if-token-present",  # no LOGFIRE_TOKEN (tests, CI, laptop) = nothing sent
        console=False,  # structlog owns console output
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,  # request_id etc. bound per request/flow
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            TRACEBACKS if json else structlog.dev.set_exc_info,
            logfire.StructlogProcessor(),  # must come before the renderer
            structlog.processors.JSONRenderer() if json else CONSOLE,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )
```

```python
# FastAPI service entrypoint
observability.configure(service="trades-api")
app = FastAPI()
logfire.instrument_fastapi(app)
logfire.instrument_httpx()  # traces outgoing httpx2 calls
```

**Logging conventions (put these in the template README):**

1. `log = structlog.get_logger()` at module level. Never `print`, never stdlib `logging.getLogger` in your own code.
2. Event names are snake\_case past-tense facts with data as keys: `log.info("trades_loaded", rows=n, source=str(path))`. No f-strings, so logs stay queryable.
3. Bind context once: `structlog.contextvars.bind_contextvars(request_id=..., flow_run_id=...)` in middleware or at flow start, and every line after carries it.
4. Levels: `debug` = developer detail; `info` = business events; `warning` = degraded but handled; `error` = failed operation (with `exc_info`); never log-and-raise.
5. Never log secrets or full payloads. Use `SecretStr` in settings and log IDs and counts.
6. Logs answer "what happened"; traces (Logfire spans: `with logfire.span("load_trades"):`) answer "where did the time go". Libraries only get `structlog.get_logger()`. Only applications call `configure()`.
7. Third-party stdlib loggers (uvicorn, Prefect): send them to Logfire with `logfire.LogfireLoggingHandler()`, or render them through structlog's `ProcessorFormatter` if you want one console format.

## Keeping config in sync across repos

Use a **copier template repo** as the single source of truth for every shared file, with Renovate rolling template releases out to each repo as PRs. Add **reusable GitHub workflows** for CI logic and a **shared Renovate preset** for update policy. Edit once, tag, and every repo gets a reviewable PR.

**Full write-up:** [Repo Template & Config Sync](https://claude.ai/artifact/DwK8pgW6D3qrXipTFeSYHX) covers the architecture diagram, copier with real command output, alternatives, the template layout, automation, template tests and rollout. One finding from testing changes the advice below: **fleet-wide values (cooldown days, Python window) must be `when: false` constants in `copier.yml`, not questions**. Copier remembers answers, so changing a question's default never reaches existing repos.

### The options

| ID | Tool | How it syncs | Handles per-repo differences? | Role |
| --- | --- | --- | --- | --- |
| CS1 | **copier** | Jinja template + `.copier-answers.yml` in each repo; `copier update` does a 3-way merge from the old template version to the new one, keeping your local edits | **Yes**: questions (package name, app vs library, Python version) plus smart merge; conflicts surface as inline markers | **Core**: owns the files |
| CS2 | Renovate `copier` manager | Watches the template's git tags; when you tag v1.5.0 it opens a PR in each repo running `copier update` | — | **Core**: the rollout mechanism |
| CS3 | Reusable workflows (`on: workflow_call`) | Repos call `uses: <you>/ci/.github/workflows/python.yml@v1`; the logic lives once | Inputs/parameters | **Core**: CI logic out of every repo |
| CS4 | Renovate shared preset | `extends: ["github><you>/renovate-config"]` | Per-repo overrides | **Core**: update policy |
| CS5 | cruft | Same idea as copier for cookiecutter templates | Yes | Only if already on cookiecutter |
| CS6 | repo-file-sync-action | Pushes identical files from a central repo to N repos via PR | No; overwrites | Only for truly identical files |
| CS7 | Internal package (e.g. `myorg-common`) | Shared *runtime* code (`observability.py`, settings base classes) as a versioned dependency | Via its API | When template-copied code starts drifting |

### What lives where

| ID | File / config | Owner |
| --- | --- | --- |
| W1 | `.gitignore`, `.editorconfig`, `.gitattributes`, `_typos.toml`, `.python-version` | copier (templated) |
| W2 | `[tool.ruff]`, `[tool.pyrefly]`, `[tool.pytest]`, `[tool.coverage]`, `[tool.uv]` sections of `pyproject.toml` | copier (merged; project's own `[project]` deps stay local) |
| W3 | `.pre-commit-config.yaml` (prek), `sgconfig.yml` + `astgrep/` rules | copier |
| W4 | `justfile` | copier owns `just/shared.just`; the repo's `justfile` does `import "just/shared.just"` and adds local recipes |
| W5 | `.github/workflows/*.yml` | copier writes 10-line callers; logic in reusable workflows (CS3) |
| W6 | `renovate.json5` | copier writes a 3-line `extends` of the preset (CS4) |
| W7 | `src/<pkg>/observability.py` | copier at first, then CS7 once more than \~3 services use it |
| W8 | Ruff/Pyrefly config inheritance | Ruff `extend` and Pyrefly config only take local paths, not URLs, so copier is the mechanism |

### The loop

1. Change the template repo, e.g. add `typos` to the prek config.
2. Test it: CI in the template repo renders a sample project with `copier copy` and runs `just check` on it.
3. Tag a release: `v1.5.0` (semver; a major bump means the update needs manual steps).
4. Renovate's copier manager opens "Update template to v1.5.0" in every repo, running `copier update --skip-answered --defaults`.
5. Each repo's CI runs; merge, or fix conflicts the PR shows.
6. New repos: `uvx copier copy gh:<you>/template-python-app myproj`, answer \~6 questions, and you're fully configured: hooks, CI, docs, Renovate, linters.

### Rules

1. Never hand-edit a template-owned file in a repo. Change the template instead, or the next update fights you. Put a `# managed by template-python-app` header on owned files.
2. Never edit `.copier-answers.yml` manually; use `copier update` to change answers.
3. Add a prek hook that fails on leftover `*.rej` files from a conflicted update.
4. `copier check-update` in the scheduled workflow flags any repo that has fallen behind, e.g. if Renovate isn't installed on it.

## Sources

- [uv audit + malware check announcement (Astral, Jun 2026)](https://astral.sh/blog/uv-audit)
- [uv preview features](https://docs.astral.sh/uv/concepts/preview/)
- [uv + Renovate integration](https://docs.astral.sh/uv/guides/integration/renovate/)
- [Package managers need to cool down (exclude-newer history)](https://nesbitt.io/2026/03/04/package-managers-need-to-cool-down.html)
- [Ruff v0.16.0 release (Astral, Jul 2026)](https://astral.sh/blog/ruff-v0.16.0)
- [Ruff rules reference](https://docs.astral.sh/ruff/rules/)
- [pytest 9.0.0 released (LWN)](https://lwn.net/Articles/1045923/)
- [Better Python tests with inline-snapshot (Pydantic)](https://pydantic.dev/articles/inline-snapshot)
- [ty vs Pyrefly (Python Developer Tooling Handbook)](https://pydevtools.com/handbook/explanation/ty-vs-pyrefly/)
- [How do Python type checkers compare?](https://pydevtools.com/handbook/explanation/how-do-mypy-pyright-and-ty-compare/)
- [Pyrefly in Pylance via Type Server Protocol (Visual Studio Magazine)](https://visualstudiomagazine.com/articles/2026/10/27/microsoft-and-meta-bring-pyrefly-type-checking-to-pylance.aspx)
- [Pyrefly IDE docs](https://pyrefly.org/en/docs/IDE/)
- [ty beta announcement (Astral)](https://astral.sh/blog/ty)
- [prek on PyPI](https://pypi.org/project/prek)
- [Material for MkDocs maintenance notice](https://github.com/squidfunk/mkdocs-material/issues/8523)
- [The slow collapse of MkDocs](https://fpgmaas.com/blog/collapse-of-mkdocs/)
- [Zensical mkdocstrings support](https://zensical.org/docs/setup/extensions/mkdocstrings/)
- [Zensical Monthly, Jan 2026](https://mail.zensical.org/monthly/2026/01/)
- [just README](https://cdn.jsdelivr.net/gh/casey/just@master/README.md)
- [deptry](https://github.com/osprey-oss/deptry)
- [zizmor](https://docs.zizmor.sh/integrations/)
- [setup-uv](https://github.com/astral-sh/setup-uv)
- [Publishing with attestations (pydevtools)](https://pydevtools.com/handbook/how-to/how-to-publish-python-packages-with-digital-attestations/)
- [Python versions and lifecycle (devguide)](https://devguide.python.org/versions/)
- [SPEC 0 — Minimum Supported Dependencies](https://scientific-python.org/specs/spec-0000/)
- [Pydantic v2.13 release](https://pydantic.dev/articles/pydantic-v2-13-release)
- [Pydantic v2.14 release](https://pydantic.dev/articles/pydantic-v2-14-release)
- [httpx2 docs](https://httpx2.pydantic.dev/)
- [httpx2 migration guide](https://httpx2.pydantic.dev/migration/)
- [httpx vs aiohttp, 2026 status](https://www.danilchenko.dev/posts/httpx-vs-aiohttp/)
- [Cyclopts vs Typer](https://cyclopts.readthedocs.io/en/latest/vs_typer/README.html)

* [Ruff v0.16 suppression comments](https://astral.sh/blog/ruff-v0.16.0)
* [Ruff RUF103 invalid-suppression-comment](https://docs.astral.sh/ruff/rules/invalid-suppression-comment)
* [ast-grep project config](https://ast-grep.github.io/guide/project/project-config.html)
* [ast-grep rule tests](https://ast-grep.github.io/guide/test-rule.html)
* [git-hook: config-based hooks](https://git-scm.com/docs/git-hook.html)
* [prek command reference](https://linuxcommandlibrary.com/man/prek)
* [Griffe: checking for API breakages](https://mkdocstrings.github.io/griffe/checking/)
* [Zensical versioning (mike fork)](https://zensical.org/docs/setup/versioning/)
* [Logfire structlog integration](https://logfire.pydantic.dev/docs/integrations/structlog)
* [Logfire write tokens / if-token-present](https://logfire.pydantic.dev/docs/how-to-guides/create-write-tokens)
* [Renovate copier manager](https://docs.renovatebot.com/modules/manager/copier/)
* [Copier: updating a project](https://copier.readthedocs.io/en/latest/updating/)
* [zizmor-related Trivy action incident (Trail of Bits)](https://blog.trailofbits.com/2026/05/22/we-hardened-zizmors-github-actions-static-analyzer/)

Not verified here: Pyrefly support in PyCharm, and whether respx or pytest-httpx support httpx2. Check these before relying on them.
