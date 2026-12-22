"""Routes take DatabaseManager.get_session, a @contextmanager, as a dependency."""

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from radarvan.db_utils import DatabaseManager


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def client(calls: list[str]) -> TestClient:
    class RecordingSession(Session):
        def commit(self) -> None:
            calls.append("commit")

        def rollback(self) -> None:
            calls.append("rollback")

        def close(self) -> None:
            calls.append("close")

    manager = DatabaseManager("sqlite://")
    manager.SessionLocal.class_ = RecordingSession
    app = FastAPI()

    @app.get("/ok")
    def ok(
        first: Session = Depends(manager.get_session),
        second: Session = Depends(manager.get_session),
    ) -> bool:
        return first is second

    @app.get("/fails")
    def fails(session: Session = Depends(manager.get_session)) -> None:
        raise HTTPException(status_code=418)

    return TestClient(app)


def test_a_request_shares_one_session_and_commits_it(
    client: TestClient, calls: list[str]
) -> None:
    assert client.get("/ok").json() is True
    assert calls == ["commit", "close"]


def test_a_failed_request_rolls_back(client: TestClient, calls: list[str]) -> None:
    assert client.get("/fails").status_code == 418
    assert calls == ["rollback", "close"]
