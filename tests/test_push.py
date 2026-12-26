"""Push notifications: who may subscribe, what is sent, and who is forgotten."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import http_ece
import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode, num_to_bytes
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from radarvan import announcements, notify, push
from radarvan.announcements import Announcement
from radarvan.api_types import PushSubscribeRequest
from radarvan.db import PushSubscription
from radarvan.dependencies import get_push_subscription_repo
from radarvan.main import app
from radarvan.repositories import PushSubscriptionRepo, PushTarget

MESSAGE = push.PushMessage(title="Teams", body="Skip vs Neo", path="/tonight")
AUTH = b"0123456789abcdef"


def _private_key() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return b64urlencode(num_to_bytes(key.private_numbers().private_value, 32))


def _public(key: ec.EllipticCurvePrivateKey) -> str:
    raw = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


BROWSER_KEY = ec.generate_private_key(ec.SECP256R1())


def _target(name: str) -> PushTarget:
    return PushTarget(
        f"https://fcm.googleapis.com/fcm/send/{name}",
        _public(BROWSER_KEY),
        b64urlencode(AUTH),
    )


class _Db:
    """Stands in for DatabaseManager, over one in-memory database."""

    def __init__(self) -> None:
        # StaticPool: every thread shares the one in-memory database.
        self.engine = create_engine(
            "sqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        PushSubscription.__table__.create(self.engine)

    @contextmanager
    def get_session(self) -> Iterator[Session]:
        with Session(self.engine) as session:
            yield session

    def save(self, *targets: PushTarget) -> None:
        with self.get_session() as session:
            for target in targets:
                PushSubscriptionRepo(session).save(target)

    def endpoints(self) -> list[str]:
        with self.get_session() as session:
            return [t.endpoint for t in PushSubscriptionRepo(session).targets()]


@pytest.fixture
def db() -> _Db:
    return _Db()


@pytest.fixture
def vapid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(push, "VAPID_PRIVATE_KEY", _private_key())


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx2.Request]:
    """What reached the push services. A `gone` endpoint is a 410, `down` raises."""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.url.path.endswith("down"):
            raise httpx2.ConnectError("down")
        return httpx2.Response(410 if request.url.path.endswith("gone") else 201)

    real_client = httpx2.Client

    def client(**kwargs: Any) -> httpx2.Client:
        return real_client(transport=httpx2.MockTransport(handler), **kwargs)

    monkeypatch.setattr(push.httpx2, "Client", client)
    return seen


@pytest.fixture
def client(db: _Db) -> Iterator[TestClient]:
    def repo() -> Iterator[PushSubscriptionRepo]:
        with db.get_session() as session:
            yield PushSubscriptionRepo(session)

    app.dependency_overrides[get_push_subscription_repo] = repo
    # Not a context manager: that would run the lifespan, which dials S3.
    yield TestClient(app)
    del app.dependency_overrides[get_push_subscription_repo]


def test_a_browser_can_decrypt_what_it_is_sent(
    db: _Db, vapid: None, requests: list[httpx2.Request]
) -> None:
    db.save(_target("phone"))
    push.broadcast(db, MESSAGE)  # type: ignore[arg-type]

    (request,) = requests
    plain = http_ece.decrypt(
        request.content, private_key=BROWSER_KEY, auth_secret=AUTH, version="aes128gcm"
    )
    assert json.loads(plain) == MESSAGE._asdict()
    assert Vapid02.verify(request.headers["Authorization"])
    # The key that signs must be the one browsers subscribed with.
    assert request.headers["Authorization"].endswith(f"k={push.public_key()}")


def test_one_dead_browser_does_not_stop_the_rest(
    db: _Db, vapid: None, requests: list[httpx2.Request]
) -> None:
    db.save(_target("gone"), _target("down"), _target("phone"))
    push.broadcast(db, MESSAGE)  # type: ignore[arg-type]
    assert len(requests) == 3
    # An unsubscribed browser is forgotten; an unreachable service is not its fault.
    assert db.endpoints() == [_target("down").endpoint, _target("phone").endpoint]


def test_nothing_is_sent_without_a_key(
    db: _Db, monkeypatch: pytest.MonkeyPatch, requests: list[httpx2.Request]
) -> None:
    monkeypatch.setattr(push, "VAPID_PRIVATE_KEY", None)
    monkeypatch.setattr(push, "SESSION_SECRET", None)
    db.save(_target("phone"))
    push.broadcast(db, MESSAGE)  # type: ignore[arg-type]
    assert requests == []


def test_the_key_defaults_to_one_derived_from_the_session_secret(
    db: _Db, monkeypatch: pytest.MonkeyPatch, requests: list[httpx2.Request]
) -> None:
    monkeypatch.setattr(push, "VAPID_PRIVATE_KEY", None)
    monkeypatch.setattr(push, "SESSION_SECRET", "secret")
    # Pinned: a different key here cuts off every device already subscribed.
    assert (
        push.public_key()
        == "BM9v97f4zrFSHekvfVYKPRggK82enPM6sbd226tttGm_MH0q5taxRuE_II9Bet3PrivnZDSeu-mNT5cbGP9OWP4"
    )
    db.save(_target("phone"))
    push.broadcast(db, MESSAGE)  # type: ignore[arg-type]
    assert Vapid02.verify(requests[0].headers["Authorization"])

    monkeypatch.setattr(push, "SESSION_SECRET", "another")
    assert (
        push.public_key()
        != "BM9v97f4zrFSHekvfVYKPRggK82enPM6sbd226tttGm_MH0q5taxRuE_II9Bet3PrivnZDSeu-mNT5cbGP9OWP4"
    )


def test_an_explicit_key_wins_over_the_derived_one(
    vapid: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    explicit = push.public_key()
    monkeypatch.setattr(push, "SESSION_SECRET", "secret")
    assert push.public_key() == explicit


def test_a_database_outage_does_not_reach_the_caller(vapid: None) -> None:
    push.broadcast(object(), MESSAGE)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://web.push.apple.com/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://wns2-by3p.notify.windows.com/w/?token=abc",
    ],
)
def test_every_browser_vendor_is_accepted(endpoint: str) -> None:
    target = _target("x")
    PushSubscribeRequest(endpoint=endpoint, p256dh=target.p256dh, auth=target.auth)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://localhost:8000/api/scrape/1",
        "https://169.254.169.254/latest/meta-data",
        "https://evilpush.apple.com.example.com/",
        "https://fcm.googleapis.com@example.com/",
        "https://fcm.googleapis.com:8000/",
        "https://example.com/?x=.push.apple.com",
    ],
)
def test_the_server_cannot_be_pointed_at_another_host(endpoint: str) -> None:
    target = _target("x")
    with pytest.raises(ValidationError, match="not a known push service"):
        PushSubscribeRequest(endpoint=endpoint, p256dh=target.p256dh, auth=target.auth)


@pytest.mark.parametrize("bad", [{"p256dh": "AAAA"}, {"auth": "AAAA"}, {"auth": "A"}])
def test_malformed_keys_are_rejected(bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        PushSubscribeRequest(**{**_target("x")._asdict(), **bad})


def test_subscribing_twice_keeps_one_row_and_unsubscribing_removes_it(
    client: TestClient, db: _Db, vapid: None
) -> None:
    body = _target("phone")._asdict()
    for _ in range(2):
        assert client.post("/api/push/subscribe", json=body).status_code == 204
    assert db.endpoints() == [body["endpoint"]]

    gone = {"endpoint": body["endpoint"]}
    assert client.post("/api/push/unsubscribe", json=gone).status_code == 204
    assert db.endpoints() == []


def test_without_a_key_browsers_are_told_push_is_off(
    client: TestClient, db: _Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(push, "VAPID_PRIVATE_KEY", None)
    monkeypatch.setattr(push, "SESSION_SECRET", None)
    assert client.get("/api/push/config").json() == {"public_key": None}
    body = _target("phone")._asdict()
    assert client.post("/api/push/subscribe", json=body).status_code == 503
    assert db.endpoints() == []


@pytest.mark.parametrize(
    ("announce_hook", "announced_to"),
    [
        ("https://example.invalid/players", "https://example.invalid/players"),
        (None, "https://example.invalid/ops"),
        ("", "https://example.invalid/ops"),
    ],
)
def test_an_announcement_goes_to_discord_and_to_phones(
    monkeypatch: pytest.MonkeyPatch, announce_hook: str | None, announced_to: str
) -> None:
    sent: list[tuple[object, object]] = []
    monkeypatch.setattr(notify, "WEB_HOOK", "https://example.invalid/ops")
    monkeypatch.setattr(announcements, "ANNOUNCE_WEB_HOOK", announce_hook)
    monkeypatch.setattr(notify, "_post", lambda url, text: sent.append((url, text)))
    monkeypatch.setattr(push, "broadcast", lambda _db, msg: sent.append(("push", msg)))

    announcement = Announcement(discord="**teams**", push=MESSAGE)
    announcements.announce(object(), announcement).result(timeout=5)  # type: ignore[arg-type]

    assert sent == [(announced_to, "**teams**"), ("push", MESSAGE)]
