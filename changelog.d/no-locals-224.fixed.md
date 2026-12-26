**An app's log no longer shows local variables when it logs an error**
(https://github.com/Richard-Lynch/template-core/issues/224). Until now a logged error listed the
value of every local variable in every frame of its trace, in the JSON log, on the console and in
what went to Logfire, for the app, its commands and the worker. A password, token or personal data
held in a local variable was written there in clear, and `raise ... from None` did not prevent it.
**Take this update if your app logs errors, and treat the logs you already have as holding
secrets:** the update does not clean them. Find out who can read them, delete what you don't need,
and replace any credential that appears in them. The trace keeps its files, lines, functions and
message. The update does this for an existing repo (`observability.py`, `module.py`, `worker.py`).
structlog you configure yourself is left as it is: pass `show_locals=False` to your own formatter,
and use `structlog.configure()`, since `configure_once()` now only warns. A script or migration that
logs errors should import `observability` first. **One optional line by hand:** `cli.py` is yours,
and a command that crashes already hides them with Typer 0.23 or later (the template asks for 0.29).
To say so whatever the version, write
`app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)`.
`docs/template/python.md` lists what can still show a value.
