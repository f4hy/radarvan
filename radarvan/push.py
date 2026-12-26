"""Web push to every browser that turned notifications on; best-effort like `notify`."""

import json
import os
import time
from typing import Final, NamedTuple
from urllib.parse import urlsplit

import http_ece
import httpx2
import structlog
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid02
from py_vapid.utils import b64urldecode, b64urlencode

from .db_utils import DatabaseManager
from .repositories import PushSubscriptionRepo, PushTarget
from .seo import SITE_URL

logger = structlog.get_logger(__name__)

# Signs every push. Browsers subscribe against its public half, so changing
# whichever one is in use silently cuts off everyone already subscribed.
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY")
# Read here, not from `dependencies`: its random fallback changes on each restart.
SESSION_SECRET = os.environ.get("SESSION_SECRET")

# How long a push service holds a message for a phone that is off.
TTL_S: Final = 12 * 60 * 60
TIMEOUT_S: Final = 10.0

_P256_ORDER: Final = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


class PushMessage(NamedTuple):
    """Plain text: phones render no markdown. `path` is the page a tap opens."""

    title: str
    body: str
    path: str


def _derived_key(secret: str) -> ec.EllipticCurvePrivateKey:
    """The same signing key every time for one secret, and no way back to it."""
    # `info` keeps this independent of anything else derived from the secret, and
    # of the cookie signature itself. Changing it changes the key.
    seed = HKDF(hashes.SHA256(), length=48, salt=None, info=b"radarvan vapid").derive(
        secret.encode()
    )
    return ec.derive_private_key(
        int.from_bytes(seed) % (_P256_ORDER - 1) + 1, ec.SECP256R1()
    )


def _vapid() -> Vapid02 | None:
    if VAPID_PRIVATE_KEY:
        return Vapid02.from_raw(VAPID_PRIVATE_KEY.encode())
    if SESSION_SECRET:
        return Vapid02(_derived_key(SESSION_SECRET))
    return None


def public_key() -> str | None:
    """The `applicationServerKey` browsers subscribe with; None if push is off."""
    vapid = _vapid()
    if vapid is None:
        return None
    raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return str(b64urlencode(raw))


def _encrypt(target: PushTarget, payload: bytes) -> bytes:
    encrypted: bytes = http_ece.encrypt(
        payload,
        # A fresh key per message, as RFC 8291 requires.
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=b64urldecode(target.p256dh.encode()),
        auth_secret=b64urldecode(target.auth.encode()),
        version="aes128gcm",
    )
    return encrypted


def _send(
    client: httpx2.Client, vapid: Vapid02, target: PushTarget, payload: bytes
) -> bool:
    """Push to one browser; False if it has unsubscribed."""
    service = urlsplit(target.endpoint)
    claims = {
        "aud": f"{service.scheme}://{service.netloc}",
        "exp": int(time.time()) + TTL_S,
        "sub": SITE_URL,
    }
    response = client.post(
        target.endpoint,
        content=_encrypt(target, payload),
        headers={
            **vapid.sign(claims),
            "Content-Encoding": "aes128gcm",
            "TTL": str(TTL_S),
            "Urgency": "high",
        },
    )
    if response.status_code in (404, 410):
        return False
    if response.is_error:
        logger.warning(
            "push rejected",
            service=service.netloc,
            status=response.status_code,
            body=response.text[:200],
        )
    return True


def _broadcast(db_manager: DatabaseManager, message: PushMessage) -> None:
    vapid = _vapid()
    if vapid is None:
        logger.warning(
            "no VAPID_PRIVATE_KEY or SESSION_SECRET, skipping push", title=message.title
        )
        return
    with db_manager.get_session() as session:
        targets = PushSubscriptionRepo(session).targets()
    payload = json.dumps(message._asdict()).encode()
    gone = []
    with httpx2.Client(timeout=TIMEOUT_S) as client:
        for target in targets:
            try:
                if not _send(client, vapid, target, payload):
                    gone.append(target.endpoint)
            except Exception:
                logger.exception("push failed")
    if gone:
        with db_manager.get_session() as session:
            PushSubscriptionRepo(session).remove(gone)
    logger.info("push sent", title=message.title, to=len(targets), gone=len(gone))


def broadcast(db_manager: DatabaseManager, message: PushMessage) -> None:
    """Push to every subscribed browser, and forget the ones that unsubscribed."""
    try:
        _broadcast(db_manager, message)
    except Exception:
        logger.exception("push broadcast failed", title=message.title)
