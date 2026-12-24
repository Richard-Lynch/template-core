**An app's test runs never send traces, metrics or logs**
(https://github.com/Richard-Lynch/template-core/issues/284). Until now a run with a Logfire token or an
OTLP endpoint in its environment did, and in CI a token also made Logfire's pytest plugin send a trace
of the run. The update brings it, with nothing to edit. If you look at your test runs in Logfire, this
ends that: `pytest --logfire` does nothing now, and `<PACKAGE>_EXPORT_TELEMETRY=true` doesn't change
it. A test of your own that sends to a local server through `observability.configure()` receives
nothing: use an in-memory exporter or Logfire's `capfire` fixture, which work as before.
