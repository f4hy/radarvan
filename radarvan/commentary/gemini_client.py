"""Gemini client for LLM content; mirrors ``anthropic_client.py``. Uses the Interactions API."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from functools import cache
from typing import Final, Protocol

import structlog
from google import genai
from google.genai import types

from ..notify import notify

logger = structlog.get_logger(__name__)

API_KEY_ENV = "GEMINI_API_KEY"

# Every request counts against the daily quota (20/day on the free tier), even
# a 503. So SDK retries are off - it also sleeps any server Retry-After as-is,
# which on a quota 429 is hours - and `call_with_retries` makes a few attempts.
RETRY_OPTIONS: Final = types.HttpRetryOptions(attempts=1)

# Waits before each retry. A 429 is never retried: at 20/day it is the daily
# quota, and a retry only spends tomorrow's.
RETRY_DELAYS_S: Final = (60.0, 300.0)
RETRYABLE_STATUS: Final = frozenset({408, 500, 502, 503, 504})

# Single place to change which model generates commentary. Final so mypy
# infers the precise Literal type interactions.create()'s overloads need to
# resolve to the non-streaming Interaction return type (a plain `str`
# annotation doesn't match the SDK's closed model-ID Literal union, and
# overload resolution falls back to the broader Interaction | Stream[...]).
MODEL: Final = "gemini-4-hydrogen"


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


def alert_failure(what: str, error: BaseException, retry_in_s: float | None) -> None:
    """Post a failed Gemini call to the ops webhook, retried attempts included."""
    status = getattr(error, "status_code", None)
    next_step = f"retrying in {retry_in_s:.0f}s" if retry_in_s else "giving up"
    notify(
        f"⚠️ Gemini call failed: {what} ({MODEL}, status={status}, {next_step})\n"
        f"{type(error).__name__}: {error}"
    )


def call_with_retries[T](call: Callable[[], T], what: str) -> T:
    """Run ``call``, retrying overload-type HTTP errors after ``RETRY_DELAYS_S``.

    ``what`` names the call in the failure alert.
    """
    delays = iter(RETRY_DELAYS_S)
    while True:
        try:
            return call()
        except Exception as e:
            retryable = getattr(e, "status_code", None) in RETRYABLE_STATUS
            delay = next(delays, None) if retryable else None
            alert_failure(what, e, delay)
            if delay is None:
                raise
            time.sleep(delay)


@cache
def gemini_client() -> genai.Client:
    """Process-wide Gemini client; reused for the life of the process."""
    logger.info("Building Gemini client", model=MODEL)
    return genai.Client(
        api_key=os.environ[API_KEY_ENV],
        http_options=types.HttpOptions(
            retry_options=RETRY_OPTIONS,
            client_args={"event_hooks": {"response": [_log_attempt]}},
        ),
    )
