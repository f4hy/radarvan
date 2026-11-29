"""`POST /api/upload_replay` refuses an oversized body before the handler runs."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from radarvan.dependencies import get_replay_manager
from radarvan.routes import files


class KnownHashManager:
    def get_replay_by_hash(self, file_hash: str) -> object:
        return object()


@pytest.fixture
def handler_calls() -> list[None]:
    return []


@pytest.fixture
def client(handler_calls: list[None]) -> Iterator[TestClient]:
    def manager() -> KnownHashManager:
        handler_calls.append(None)
        return KnownHashManager()

    app = FastAPI()
    app.include_router(files.router)
    app.dependency_overrides[get_replay_manager] = manager
    with TestClient(app) as c:
        yield c


def test_small_replay_reaches_the_handler(
    client: TestClient, handler_calls: list[None]
) -> None:
    # The fake reports every hash as already uploaded: a 409 proves the
    # handler ran without reaching S3 or the parser.
    resp = client.post(
        "/api/upload_replay", files={"file": ("game.rep", b"x" * 50_000)}
    )
    assert resp.status_code == 409
    assert handler_calls


def test_oversized_replay_never_reaches_the_handler(
    client: TestClient, handler_calls: list[None]
) -> None:
    resp = client.post(
        "/api/upload_replay",
        files={"file": ("game.rep", b"x" * (files.MAX_REPLAY_UPLOAD_BYTES + 1))},
    )
    assert resp.status_code == 413
    assert not handler_calls


def test_oversized_chunked_body_never_reaches_the_handler(
    client: TestClient, handler_calls: list[None]
) -> None:
    # No Content-Length, so the limit has to count streamed bytes instead.
    boundary = "b0undary"

    def body() -> Iterator[bytes]:
        yield (
            f"--{boundary}\r\nContent-Disposition: form-data; name=file; "
            'filename="game.rep"\r\n\r\n'
        ).encode()
        chunk = b"x" * 1024 * 1024
        for _ in range(files.MAX_REPLAY_UPLOAD_BYTES // len(chunk) + 1):
            yield chunk
        yield f"\r\n--{boundary}--\r\n".encode()

    resp = client.post(
        "/api/upload_replay",
        content=body(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert resp.status_code == 413
    assert not handler_calls
