"""Phone and browser notifications."""

from __future__ import annotations

import base64
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, Field

# Every browser subscribes through its vendor's service: Chrome, Safari, Firefox, Edge.
_PUSH_HOSTS = ("fcm.googleapis.com",)
_PUSH_HOST_SUFFIXES = (
    ".push.apple.com",
    ".push.services.mozilla.com",
    ".notify.windows.com",
)


def _push_service_url(value: str) -> str:
    """Accept only a push service, because the server POSTs to whatever is stored."""
    # netloc rather than hostname, so a port or credentials fail too.
    url = urlsplit(value)
    if url.scheme != "https" or not (
        url.netloc in _PUSH_HOSTS or url.netloc.endswith(_PUSH_HOST_SUFFIXES)
    ):
        raise ValueError("not a known push service")
    return value


def _decodes_to(value: str, size: int) -> str:
    padded = value + "=" * (-len(value) % 4)
    if len(base64.urlsafe_b64decode(padded)) != size:
        raise ValueError(f"must be {size} bytes, base64url encoded")
    return value


def _public_key(value: str) -> str:
    return _decodes_to(value, 65)


def _auth_secret(value: str) -> str:
    return _decodes_to(value, 16)


class PushConfig(BaseModel):
    # None when the server has no key to sign with, so nothing can be sent.
    public_key: str | None


class PushSubscribeRequest(BaseModel):
    """A browser's `PushSubscription`."""

    endpoint: Annotated[str, Field(max_length=2048), AfterValidator(_push_service_url)]
    p256dh: Annotated[str, Field(max_length=100), AfterValidator(_public_key)]
    auth: Annotated[str, Field(max_length=32), AfterValidator(_auth_secret)]


class PushUnsubscribeRequest(BaseModel):
    endpoint: str
