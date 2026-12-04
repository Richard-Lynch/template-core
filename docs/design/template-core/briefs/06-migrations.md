# 6. Migration histories

## Questions

1. Who runs migrations when the app doesn't use Alembic (#81)?
2. How do several histories share one database?

## Context

§2.5 has one rule: **one runner per database, and one author per table namespace**. Alembic is the runner today. The app branch and procrastinate's branch are two authors in Alembic format (`pyproject.toml.jinja:103`).

- **#81:** an app with its own migrations (raw SQL, or a library's) still carries an unused Alembic history.
- **stack-demo** runs the migrations of Payload (the CMS) and of the auth library against one Postgres. Their formats aren't Alembic.

## Options

- **6.1 Choosing the runner (#81).**
  - a. **A declared runner choice: `alembic` (the default) or `none` (the app runs its own) (recommended).** With `none`:
    - there's no Alembic history, `env.py` or autogeneration;
    - `db-migrate` dispatches to a `project.mk` target named in config;
    - the scorecard expects that target to exist.
  - b. A list of runners: Alembic, sqlx, Payload and so on. That's premature, since only Alembic is in use.
- **6.2 Several histories in different formats.**
  - a. **v4 (recommended).** They arrive with a CMS or an auth library (#44). The rule then becomes: one **orchestrator** per database, which runs each author's history in a declared order. Formats can differ, and each author owns its namespace.
  - b. Design it now. Without a real second format to test against, the design would be guesswork.

## Recommendation

6.1a in v3: it fixes #81 and unblocks #37. 6.2a in v4. "Runner" already means "applies every history", so v4 adds formats without a rename.

## What it changes

- `[bindings.db] runner` becomes a choice.
- `db-*` dispatch follows the runner.
- `migrations/` is rendered only when the runner is Alembic.
- The catalog gains a `crud-own-migrations` profile.
- Test: `test_one_runner_one_author_per_namespace` covers `none`.

## Decide

1. #81: **a** (runner `alembic` or `none`) or b (a list of runners)?
2. Several histories: **a** (v4, with the CMS) or b (now)?
