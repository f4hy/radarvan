"""Best-effort messages to Discord webhooks; an outage never breaks the caller."""
# `notify*` is for whoever runs the site, `announce*` for the players.

import asyncio
import contextvars
import os
from concurrent.futures import Future, ThreadPoolExecutor

import httpx2
import structlog

from .discord_http import async_client, client
from .rate_limit import InMemoryRateLimitStore, RateLimitStore

logger = structlog.get_logger(__name__)
WEB_HOOK_ENV = "NOTIFY_WEB_HOOK"

WEB_HOOK = os.environ.get(WEB_HOOK_ENV)
ANNOUNCE_WEB_HOOK = os.environ.get("ANNOUNCE_WEB_HOOK")

# Discord rejects longer content with a 400.
DISCORD_CONTENT_LIMIT = 2000


def _payload(message: str) -> dict[str, str]:
    if len(message) > DISCORD_CONTENT_LIMIT:
        message = message[: DISCORD_CONTENT_LIMIT - 1] + "…"
    return {"content": message}


def _log_rejection(resp: httpx2.Response) -> None:
    if resp.is_error:
        logger.warning(
            "notify webhook rejected", status=resp.status_code, body=resp.text[:200]
        )


# One worker keeps messages in order. Its thread is joined at interpreter exit,
# so a short-lived script's queued messages still go out.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notify")


def _post(url: str, message: str) -> None:
    try:
        _log_rejection(client().post(url, json=_payload(message)))
    except Exception:
        logger.exception("notify webhook failed", message=message)


def _announce_url() -> str | None:
    return ANNOUNCE_WEB_HOOK or WEB_HOOK


def _queue(url: str | None, message: str) -> Future[None] | None:
    if not url:
        logger.warning("web hook not set, skipping notify", message=message)
        return None
    # copy_context keeps the post's span inside the caller's trace.
    return _executor.submit(contextvars.copy_context().run, _post, url, message)


async def _send(url: str | None, message: str) -> None:
    if not url:
        logger.warning("web hook not set, skipping notify", message=message)
        return
    try:
        _log_rejection(await async_client().post(url, json=_payload(message)))
    except Exception:
        logger.exception("notify webhook failed", message=message)


def notify(message: str) -> Future[None] | None:
    """Queue a post without delaying the caller."""
    # Returns it, for a caller about to exit the process.
    return _queue(WEB_HOOK, message)


def announce(message: str) -> Future[None] | None:
    """``notify``, but to the players' channel."""
    return _queue(_announce_url(), message)


async def notify_async(message: str) -> None:
    """Async ``notify``: same best-effort contract, awaitable on the event loop."""
    await _send(WEB_HOOK, message)


async def announce_async(message: str) -> None:
    """``notify_async``, but to the players' channel."""
    await _send(_announce_url(), message)


# Strong refs to in-flight fire-and-forget tasks: asyncio only holds a weak
# reference to a running task, so without this the webhook call can be garbage
# collected mid-await.
_background_tasks: set[asyncio.Task[None]] = set()


def notify_background(message: str) -> None:
    """Schedule `notify_async` on the running loop without awaiting it."""
    # Without a running loop it logs and drops the message.
    try:
        task = asyncio.create_task(notify_async(message))
    except RuntimeError:
        logger.warning("no running event loop, skipping notify", message=message)
        return
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


# One message per key per window, plus a ceiling across all keys. The ceiling matters
# most: a scanner makes every URL a fresh key.
THROTTLE_WINDOW_SECONDS = 60.0
THROTTLE_BUDGET_PER_WINDOW = 20
# "\x00" can't occur in a caller-built key, so these can't collide with one.
_BUDGET_KEY = "\x00budget"
_BUDGET_LOG_KEY = "\x00budget-log"
_throttle_store: RateLimitStore = InMemoryRateLimitStore()


def notify_throttled(key: str, message: str) -> None:
    """`notify_background`, once per `key` and within a global budget."""
    if not _throttle_store.check(key, 1, THROTTLE_WINDOW_SECONDS).allowed:
        return
    if not _throttle_store.check(
        _BUDGET_KEY, THROTTLE_BUDGET_PER_WINDOW, THROTTLE_WINDOW_SECONDS
    ).allowed:
        # Throttle the "we're throttling" line too: it fires on every dropped
        # message, which is precisely when volume is the problem.
        if _throttle_store.check(_BUDGET_LOG_KEY, 1, THROTTLE_WINDOW_SECONDS).allowed:
            logger.warning("notify budget exhausted, dropping messages", key=key)
        return
    notify_background(message)
