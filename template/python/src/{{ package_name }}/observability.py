"""Logging + tracing setup. Call configure() once, in the entrypoint.

managed by template-core.
"""

import importlib.util
import logging
import sys

import logfire
import structlog
from structlog import dev
from structlog.typing import Processor

# An error's local variables can hold tokens and personal data: no log prints them.
TRACEBACKS = structlog.processors.ExceptionRenderer(
    structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
)


def console_like(default: dev.ConsoleRenderer) -> dev.ConsoleRenderer:
    """A console renderer in ``default``'s colours, whose errors have no local variables."""
    formatter = dev.plain_traceback
    if importlib.util.find_spec("rich") is not None:
        color_system = "truecolor" if default.colors else None
        formatter = dev.RichTracebackFormatter(show_locals=False, color_system=color_system)
    return dev.ConsoleRenderer(colors=default.colors, exception_formatter=formatter)


# For a command and the worker, which never call configure(): structlog's defaults, made safe.
if not structlog.is_configured():  # never the project's own configuration
    defaults = structlog.get_config()["processors"]
    structlog.configure(
        processors=[console_like(p) if isinstance(p, dev.ConsoleRenderer) else p for p in defaults]
    )


def configure(*, service: str, level: str = "INFO", json: bool | None = None) -> None:
    """Configure structlog + Logfire identically in every service (D19).

    Args:
        service: Service name reported in traces.
        level: Minimum log level name, e.g. ``"INFO"``.
        json: Force JSON output; defaults to JSON when stderr is not a TTY.
    """
    json = (not sys.stderr.isatty()) if json is None else json
    logfire.configure(service_name=service, send_to_logfire="if-token-present", console=False)
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        TRACEBACKS if json else dev.set_exc_info,
        logfire.StructlogProcessor(),  # must come before the renderer
        structlog.processors.JSONRenderer() if json else console_like(dev.ConsoleRenderer()),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        cache_logger_on_first_use=True,
    )
