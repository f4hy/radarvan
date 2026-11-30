import pytest

from radarvan.commentary import gemini_client


class _StatusError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


class _Calls:
    def __init__(self, *outcomes: int | str) -> None:
        self.outcomes = list(outcomes)
        self.count = 0

    def __call__(self) -> str:
        self.count += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, int):
            raise _StatusError(outcome)
        return outcome


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(gemini_client.time, "sleep", slept.append)
    return slept


@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    posted: list[str] = []
    monkeypatch.setattr(gemini_client, "notify", posted.append)
    return posted


def test_retries_overload_then_succeeds(sleeps: list[float], alerts: list[str]) -> None:
    call = _Calls(503, 500, "text")
    assert gemini_client.call_with_retries(call, "recap") == "text"
    assert sleeps == list(gemini_client.RETRY_DELAYS_S)
    assert len(alerts) == 2
    assert "status=503, retrying in 60s" in alerts[0]
    assert "status=500, retrying in 300s" in alerts[1]


def test_gives_up_after_the_last_delay(sleeps: list[float], alerts: list[str]) -> None:
    call = _Calls(503, 503, 503, "never reached")
    with pytest.raises(_StatusError):
        gemini_client.call_with_retries(call, "recap")
    assert call.count == len(gemini_client.RETRY_DELAYS_S) + 1
    assert len(alerts) == call.count
    assert "giving up" in alerts[-1]


@pytest.mark.parametrize("status", [429, 400, 401])
def test_quota_and_client_errors_are_not_retried(
    sleeps: list[float], alerts: list[str], status: int
) -> None:
    call = _Calls(status, "never reached")
    with pytest.raises(_StatusError):
        gemini_client.call_with_retries(call, "Match blurb for match 7")
    assert call.count == 1
    assert sleeps == []
    [alert] = alerts
    assert "Match blurb for match 7" in alert
    assert f"status={status}, giving up" in alert
    assert f"_StatusError: Error code: {status}" in alert


def test_errors_without_a_status_are_not_retried(
    sleeps: list[float], alerts: list[str]
) -> None:
    def call() -> str:
        raise ValueError("bad request shape")

    with pytest.raises(ValueError):
        gemini_client.call_with_retries(call, "recap")
    assert sleeps == []
    [alert] = alerts
    assert "ValueError: bad request shape" in alert


def test_sdk_retries_are_off() -> None:
    assert gemini_client.RETRY_OPTIONS.attempts == 1
