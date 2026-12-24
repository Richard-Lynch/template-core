**A new app no longer starts without `DATABASE_URL`**
(https://github.com/Richard-Lynch/template-core/issues/281). The setting had a default, the
development database with its password, so a deployment that forgot the variable started normally
and failed at its first request, or reached whatever answered at that name. Now the server, the
worker and the migrations stop when they start, with an error that names the variable; `--help` and
`version` still work without it. An invalid address is no longer printed with its password. **In an
existing repo, change yours by hand:** `db.py` and `main.py` are yours, and the update changes
nothing until you do. First check that every deployment sets `DATABASE_URL`. Then, in
`modules/common/adapters/db.py`, import `Field` from pydantic, change these two lines of
`DatabaseSettings` (the first keeps the password out of errors), rename your `sessions()` to
`app_sessions()`, and add the rest below it:

```python
    model_config = SettingsConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)
    database_url: PostgresDsn = Field(validation_alias="DATABASE_URL")

class LazySessions(async_sessionmaker[AsyncSession]):
    def __call__(self, **options: object) -> AsyncSession:
        return app_sessions()(**options)

@functools.cache
def sessions() -> async_sessionmaker[AsyncSession]:
    return LazySessions()
```

In `main.py`, import `app_sessions` from that file and make `app_sessions()` the first line of
`lifespan`. `tests/test_migrations.py` then starts the server without the variable and fails if it
runs; until you change `db.py` it is skipped.
