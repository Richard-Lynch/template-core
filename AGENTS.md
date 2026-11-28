# AGENTS.md

Rules for any agent working in template-python-app. Read [README.md](README.md) and
[DECISIONS.md](DECISIONS.md) first; DECISIONS.md outranks everything else here.

- **The gate:** `just check` and `just e2e` (both in the devcontainer) must pass before
  work is called done. A template change that is not exercised by a rendered-project test is not done:
  add the assertion to `tests/test_template.py` (fast) or `tests/test_e2e.py` (full gate).
- **Every operation is a just recipe** (`just --list`); `make <x>` forwards to it.
- **`template/` is Jinja source.** Files ending `.jinja` are rendered; everything else is copied
  verbatim. `tools/lint_jinja.py` enforces `.jinja` iff the file uses Jinja. Write template code so the
  rendered output is formatted for any package name (magic trailing commas where a line holds
  `{{ package_name }}`); the long-name combination in the fast tests checks it.
- **No `_tasks`, `_migrations` or Jinja extensions** in `copier.yml` (D23).
- **Fleet-wide values are `when: false` constants** (D22); per-repo variation is a question.
- **Dependency floors** in `pyproject.toml.jinja` are at least `cooldown_days` old (D35).
- **Dogfood:** this repo's `Dockerfile` is byte-identical to the rendered library one
  (`tests/test_repo.py`). After changing `template/Dockerfile.jinja`, re-render it into the root.
- **Scripts are Python** (stdlib where possible); shell only where clearly better (D30).
- **Suppressions** name the rule and give a reason: `# ruff: ignore[rule-name] why`.
- Conventional commits on a branch; record new decisions as new rows in DECISIONS.md.
