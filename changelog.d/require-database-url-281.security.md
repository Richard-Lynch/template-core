**A new app no longer starts without `DATABASE_URL`**
(https://github.com/Richard-Lynch/template-core/issues/281). The setting had a default, the
development database with its password, so a deployment that forgot the variable started normally
and failed at its first request, or reached whatever answered at that name. Now the server, the
worker and the migrations stop when they start, with an error that names the variable; `--help` and
`version` still work without it. An address that SQLAlchemy or libpq can't read, or in which they
read different passwords, stops them too, and these errors don't show it. A mistyped address that
both read alike may still show part of the password in a connection error. **In an existing repo,
change yours by hand:** `db.py` and `main.py` are yours, and the update changes nothing until you
do. First check that every deployment sets `DATABASE_URL`, with `%`, `/`, `?`, `#`, `@` and `,` in
the password percent-encoded (`%25`, `%2F`, `%3F`, `%23`, `%40`, `%2C`). Another driver
(`postgresql+asyncpg://`) and a query option only psycopg knows (`?autocommit=true`) are now
refused. Then, in `modules/common/adapters/db.py`, import `Field` from pydantic, `suppress` from
contextlib and `conninfo_to_dict` from psycopg.conninfo, change these two lines of
`DatabaseSettings`, and replace `database_url()` and `sessions()`:

```python
    model_config = SettingsConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)
    database_url: PostgresDsn = Field(validation_alias="DATABASE_URL")


def database_url(libpq_url: str) -> str:
    url = libpq_url.replace("postgresql://", "postgresql+psycopg://", 1)
    with suppress(Exception):  # its text may hold the password
        engine = make_engine(url)
        _, ours = engine.dialect.create_connect_args(engine.url)
        libpqs = conninfo_to_dict(url.replace("+psycopg", "", 1))
        if ours.get("password") == libpqs.get("password"):
            return url
    msg = "DATABASE_URL is not an address this app can use"
    raise ValueError(msg)


class AppSessions(async_sessionmaker[AsyncSession]):
    def bind_engine(self) -> None:
        if self.kw["bind"] is None:
            self.configure(bind=make_engine(DatabaseSettings().sqlalchemy_url))

    def __call__(self, **options: object) -> AsyncSession:
        self.bind_engine()
        return super().__call__(**options)


@functools.cache
def sessions() -> AppSessions:
    return AppSessions(expire_on_commit=False)
```

In `main.py`, import `sessions` from that file and make `sessions().bind_engine()` the first line of
`lifespan`. `tests/test_migrations.py` then starts the server without the variable and fails if it
runs; until you change `db.py` it is skipped.
