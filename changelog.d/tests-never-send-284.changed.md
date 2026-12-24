**An app's test runs never send traces, metrics or logs**
(https://github.com/Richard-Lynch/template-core/issues/284). Until now a run with a Logfire token or an
OTLP endpoint in its environment did, and in CI a token also made Logfire's pytest plugin send a trace
of the run. `python/conftest.py` stops both. It is the template's and was there only with a database;
now every app has it. **If your app has no database and a `python/conftest.py` of its own, the update
shows a conflict there: keep both parts.** Otherwise there is nothing to edit.

If you look at your test runs in Logfire, this ends that: `pytest --logfire` does nothing now, and
`<PACKAGE>_EXPORT_TELEMETRY=true` doesn't change it. In-memory exporters and Logfire's `capfire`
fixture work as before. What still sends is told to, in code or on the command line (`--noconftest`,
`--confcutdir`, tests outside `python/`, `opentelemetry-instrument`), except that pytest started in
the repo's root without a path still sends a trace of the run, with `--logfire` or a Logfire token in
CI. `docs/template/python.md` has the list.
