"""Gemini client for LLM content; mirrors ``anthropic_client.py``. Uses the Interactions API."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from functools import cache
from typing import Final, Literal, Protocol

import structlog
from google import genai
from google.genai import types

from ..notify import notify

logger = structlog.get_logger(__name__)

API_KEY_ENV = "GEMINI_API_KEY"

# Every request counts against the daily quota (20/day on the free tier), even
# a 503. So SDK retries are off - it also sleeps any server Retry-After as-is,
# which on a quota 429 is hours - and `call_with_fallback` makes a few attempts.
RETRY_OPTIONS: Final = types.HttpRetryOptions(attempts=1)

# Waits before each retry, once every model has failed. A 429 is never retried:
# at 20/day it is the daily quota, and a retry only spends tomorrow's.
RETRY_DELAYS_S: Final = (60.0, 300.0)
RETRYABLE_STATUS: Final = frozenset({408, 500, 502, 503, 504})

# A Literal because interactions.create()'s overloads don't accept a plain `str`.
type Model = Literal["gemini-4-hydrogen", "gemini-3.8-flash"]

# Tried in order; each is the fallback for the one before it.
MODELS: Final[tuple[Model, ...]] = ("gemini-4-hydrogen", "gemini-3.8-flash")


def commentary_available() -> bool:
    """True if a Gemini API key is configured on this server."""
    return bool(os.environ.get(API_KEY_ENV))


class _Response(Protocol):
    @property
    def status_code(self) -> int: ...
    @property
    def headers(self) -> Mapping[str, str]: ...


def _log_attempt(response: _Response) -> None:
    # The SDK's Interactions retry loop is silent; this hook sees every attempt.
    if response.status_code < 400:
        logger.info("gemini http response", status=response.status_code)
    else:
        logger.warning(
            "gemini http error, may retry",
            status=response.status_code,
            retry_after=response.headers.get("retry-after"),
        )


def _alert_failure(what: str, model: Model, error: Exception, next_step: str) -> None:
    status = getattr(error, "status_code", None)
    notify(
        f"⚠️ Gemini call failed: {what} ({model}, status={status}, {next_step})\n"
        f"{type(error).__name__}: {error}"
    )


def call_with_fallback[T](call: Callable[[Model], T], what: str) -> T:
    """Return the first success from ``MODELS``, retrying overloaded ones after ``RETRY_DELAYS_S``."""
    models = list(MODELS)
    delays = iter(RETRY_DELAYS_S)
    while True:
        overloaded: list[Model] = []
        for model, fallback in zip(models, [*models[1:], None], strict=True):
            try:
                return call(model)
            except Exception as e:
                if getattr(e, "status_code", None) in RETRYABLE_STATUS:
                    overloaded.append(model)
                if fallback:
                    _alert_failure(what, model, e, f"trying {fallback}")
                    continue
                delay = next(delays, None) if overloaded else None
                next_step = f"retrying in {delay:.0f}s" if delay else "giving up"
                _alert_failure(what, model, e, next_step)
                if delay is None:
                    raise
                time.sleep(delay)
        models = overloaded


@cache
def gemini_client() -> genai.Client:
    """Process-wide Gemini client; reused for the life of the process."""
    logger.info("Building Gemini client", models=MODELS)
    return genai.Client(
        api_key=os.environ[API_KEY_ENV],
        http_options=types.HttpOptions(
            retry_options=RETRY_OPTIONS,
            client_args={"event_hooks": {"response": [_log_attempt]}},
        ),
    )
