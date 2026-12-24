**A new app no longer starts without `DATABASE_URL`**
(https://github.com/Richard-Lynch/template-core/issues/281). The setting had a default, the
development database with its password, so a deployment that forgot the variable started normally
and failed at its first request, or reached whatever answered at that name. Now the server, the
worker and the migrations stop when they start, with an error that names the variable; `--help` and
`version` still work without it. **In an existing repo, change yours by hand:** both files are
yours, and the update changes nothing until you do. First check that every deployment sets
`DATABASE_URL`. Then, in `modules/common/adapters/db.py`, import `Field` from pydantic, give the
field no default, and let `sessions()` read it when the first session opens (this class replaces
`make_session_factory`, if nothing of yours calls that):

  ```python
      database_url: PostgresDsn = Field(validation_alias="DATABASE_URL")

  class AppSessions(async_sessionmaker[AsyncSession]):
      def __call__(self, **options: object) -> AsyncSession:
          if self.kw["bind"] is None:
              self.configure(bind=make_engine(DatabaseSettings().sqlalchemy_url))
          return super().__call__(**options)

  # in sessions():
      return AppSessions(expire_on_commit=False)
  ```

  In `main.py`, import `DatabaseSettings` from that file and make `DatabaseSettings()` the first
  line of `lifespan`. `tests/test_migrations.py` then starts the server without the variable and
  fails if it runs; until you change `db.py` it is skipped.
