"""Logging + tracing setup. Call configure() once, in the entrypoint.

managed by template-core.
"""

import logging
import sys
from dataclasses import replace

import logfire
import structlog
from structlog import dev
from structlog.typing import Processor

# An error's local variables can hold tokens and personal data: no log prints them.
TRACEBACKS = structlog.processors.ExceptionRenderer(
    structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
)


def hide_locals() -> None:
    """Keep local variables out of the errors structlog's console renderer prints.

    configure() calls it; so do ``module.py`` and ``worker.py``, for the processes that log with
    structlog's defaults (a command, the worker). An ``exception_formatter`` you chose stays.
    """
    defaults = (dev.default_exception_formatter, dev.default_monochrome_exception_formatter)
    for renderer in structlog.get_config()["processors"]:
        if not isinstance(renderer, dev.ConsoleRenderer):
            continue
        formatter = renderer.exception_formatter
        is_default = any(formatter is default for default in defaults)
        if is_default and isinstance(formatter, dev.RichTracebackFormatter):
            renderer.exception_formatter = replace(formatter, show_locals=False)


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
        structlog.processors.JSONRenderer() if json else dev.ConsoleRenderer(),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        cache_logger_on_first_use=True,
    )
    hide_locals()
