**An app has a switch that keeps its traces, metrics and logs on the machine**
(https://github.com/Richard-Lynch/template-core/issues/284). The default is unchanged: the server
sends them when its environment has a Logfire credential or an OTLP endpoint. To stop that for one
environment, set `<PACKAGE>_EXPORT_TELEMETRY=false` (your package's name in capitals): the update
brings it, with nothing to edit. **To stop it for the project, change the call in your `main.py`:**

```python
        observability.configure(service=SERVICE, level=settings.log_level, export_telemetry=False)
```

The variable wins over the code, and a value that isn't a boolean stops the app at startup.
`docs/template/python.md` lists everything that makes an app send.
