"""Shared HTTP clients for Discord, pooled so a scrape's posts reuse a connection."""
# Not shared app-wide: other services need very different timeouts. Neither client
# carries auth, so no credential can cross between callers.

from functools import cache

import httpx2

# Both callers are best-effort: a Discord outage must never stall a request or
# a scheduler job, so the timeout is short and the same for each.
TIMEOUT = 10.0


@cache
def client() -> httpx2.Client:
    """Process-wide sync client for Discord calls."""
    return httpx2.Client(timeout=TIMEOUT)


@cache
def async_client() -> httpx2.AsyncClient:
    """The async client, created on first use so it binds to the app's event loop."""
    return httpx2.AsyncClient(timeout=TIMEOUT)
