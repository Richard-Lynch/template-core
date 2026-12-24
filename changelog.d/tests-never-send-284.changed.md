**An app's tests never send traces, metrics or logs**
(https://github.com/Richard-Lynch/template-core/issues/284). Until now a test run with a Logfire token
or an OTLP endpoint in its environment did, and in CI a token also made Logfire's pytest plugin send
a trace of the run. Both stop, and `pytest --logfire` no longer works. If you look at your test runs
in Logfire, this ends that.
