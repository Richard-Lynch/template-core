**An app's error traces no longer show local variables**
(https://github.com/Richard-Lynch/template-core/issues/224), which can hold tokens and personal
data. A logged error listed every frame's, in the JSON log, on the console and in what went to
Logfire; commands and the worker did it too. The trace keeps its files, lines, functions and
message. The update does this for an existing repo (`observability.py`, `module.py`, `worker.py`).
structlog you configure yourself is left as it is: pass `show_locals=False` to your own formatter,
and use `structlog.configure()`, since `configure_once()` now only warns. A script or migration that
logs errors should import `observability` first. **One optional line by hand:** `cli.py` is yours,
and a command that crashes already hides them with Typer 0.23 or later (the template asks for 0.29).
To say so whatever the version, write
`app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)`.
`docs/template/python.md` lists what can still show a value.
