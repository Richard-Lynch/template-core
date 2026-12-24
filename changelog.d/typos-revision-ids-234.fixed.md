**A migration made by `make db-revision` no longer fails the spelling check**
(https://github.com/Richard-Lynch/template-core/issues/234): typos read a misspelling in about 1 in
40 of Alembic's random revision ids. `typos.base.toml` now skips a 12-hex-digit id, alone or at the
start of a file name; the words around it are still checked. If your `_typos.toml` has its own
pattern for these ids, you can delete it.
