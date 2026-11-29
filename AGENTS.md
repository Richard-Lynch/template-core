# AGENTS.md

Rules for any agent working in template-python-app. Read [README.md](README.md) and
[DECISIONS.md](DECISIONS.md) first; DECISIONS.md outranks everything else here.

- **Where things run:** README "Where things run" is the contract. From the host, run recipes
  with `make <recipe>` (it runs them in this checkout's devcontainer); push and `gh` from the host.
- **The gate:** `make check` and `make e2e` must pass before
  work is called done. A template change that is not exercised by a rendered-project test is not done:
  add the assertion to `tests/test_template.py` (fast) or `tests/test_e2e.py` (full gate).
- **`make <target>` is the only entrypoint** (`make` lists them), on the host and in the
  devcontainer alike (D63). Never introduce another runner or document a raw tool command.
- **`template/` is Jinja source.** Files ending `.jinja` are rendered; everything else is copied
  verbatim. `tools/lint_jinja.py` enforces `.jinja` iff the file uses Jinja. Write template code so the
  rendered output is formatted for any package name (magic trailing commas where a line holds
  `{{ package_name }}`); the long-name combination in the fast tests checks it.
- **No `_tasks`, `_migrations` or Jinja extensions** in `copier.yml` (D23).
- **Fleet-wide values are `when: false` constants** (D22); per-repo variation is a question.
- **Dependency floors** in `pyproject.toml.jinja` are at least `cooldown_days` old (D35).
- **Dogfood:** files this repo shares with generated repos are byte-identical to a rendered
  library (`tests/test_repo.py`); after changing one in `template/`, run `make dogfood`.
- **The module template** (`template/{% if kind == 'app' %}scaffold{% endif %}/module/`) is a copier
  template in its own dialect: `[[ ]]` / `[% %]`, `.tmpl` iff it uses Jinja (D64). The seeded `hello`
  module is generated from it: never edit `modules/hello/` in `template/`; change the scaffold and
  run `make dogfood`.
- **Scripts are Python** (stdlib where possible); shell only where clearly better (D30).
- **Suppressions** name the rule and give a reason: `# ruff: ignore[rule-name] why`.
- Conventional commits on a branch, landed by squash-merged PR (main is protected); record new
  decisions as new rows in DECISIONS.md.
