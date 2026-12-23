"""``log_time`` context manager that logs an event and its elapsed wall-clock time, as a trace span too."""

import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import structlog
from opentelemetry import trace
from structlog.stdlib import BoundLogger

tracer = trace.get_tracer(__name__)


@contextmanager
def log_time(
    message: str, logger: BoundLogger | None = None, **kwargs: Any
) -> Generator[None]:
    """Log an event with its elapsed time; extra kwargs are bound onto the line."""
    if logger is None:
        logger = structlog.get_logger()
    start_time = time.perf_counter()
    attributes = {
        k: v if isinstance(v, str | int | float | bool) else str(v)
        for k, v in kwargs.items()
    }
    try:
        with tracer.start_as_current_span(message, attributes=attributes):
            yield
    finally:
        elapsed = time.perf_counter() - start_time
        logger.info(message, elapsed_s=round(elapsed, 4), **kwargs)
