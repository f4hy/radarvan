"""Webhook reporting for authorization decisions."""
# Separate from dependencies.py so main.py's exception handler can import it cheaply.

from fastapi import Request

from .middleware import client_key, is_crawler
from .notify import notify_throttled

API_KEY_HEADER = "X-API-Key"


def _session_user_id(request: Request) -> int | None:
    """The logged-in user id from the signed cookie, if any."""
    # Off the scope: `request.session` asserts its middleware is installed.
    session = request.scope.get("session") or {}
    user_id: int | None = session.get("user_id")
    return user_id


def notify_auth_event(request: Request, status: int | None, detail: str) -> None:
    """Report an auth decision to the webhook, throttled per client and route."""
    # `status` None means ENFORCE_AUTH is unset and the request was let through.
    # Crawlers following /api URLs they found in the page are expected, not news.
    if is_crawler(request):
        return
    outcome = f"rejected {status}" if status is not None else "allowed"
    client = client_key(request)
    method, path = request.method, request.scope["path"]
    notify_throttled(
        f"{client}|{method}|{path}|{outcome}",
        f"Auth {outcome}: {method} {path} from {client} "
        f"(key_present={API_KEY_HEADER in request.headers}, "
        f"user_id={_session_user_id(request)}) - {detail}",
    )
