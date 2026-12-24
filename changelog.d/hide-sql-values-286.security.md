**A database error no longer lists the values the statement was run with**
(https://github.com/Richard-Lynch/template-core/issues/286): SQLAlchemy added them to the error's
text (`[parameters: ...]`), so a log line or an answer that showed the error showed them too. The
engines the template makes now set `hide_parameters=True`. **In an existing repo, change yours by
hand:** `modules/common/adapters/db.py` is yours, so the update brings only the migrations' and the
tests' engines. In its `make_engine`, write
`create_async_engine(url, pool_pre_ping=True, hide_parameters=True)`. Postgres's own message can
still quote a value (a unique violation's `DETAIL` line, say): `docs/template/db.md` lists where.
