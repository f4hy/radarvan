import pytest

from radarvan.commentary import gemini_client


class _StatusError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


class _Calls:
    def __init__(self, *outcomes: int | str) -> None:
        self.outcomes = list(outcomes)
        self.models: list[str] = []

    def __call__(self, model: str) -> str:
        self.models.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, int):
            raise _StatusError(outcome)
        return outcome


PRIMARY, FALLBACK = gemini_client.MODELS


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


def test_falls_back_without_waiting(sleeps: list[float], alerts: list[str]) -> None:
    call = _Calls(503, "text")
    assert gemini_client.call_with_fallback(call, "recap") == "text"
    assert call.models == [PRIMARY, FALLBACK]
    assert sleeps == []
    [alert] = alerts
    assert f"{PRIMARY}, status=503, trying {FALLBACK}" in alert


def test_waits_once_every_model_is_overloaded(
    sleeps: list[float], alerts: list[str]
) -> None:
    call = _Calls(503, 500, "text")
    assert gemini_client.call_with_fallback(call, "recap") == "text"
    assert call.models == [PRIMARY, FALLBACK, PRIMARY]
    assert sleeps == [60.0]
    assert f"{FALLBACK}, status=500, retrying in 60s" in alerts[-1]


def test_gives_up_after_the_last_delay(sleeps: list[float], alerts: list[str]) -> None:
    call = _Calls(*[503] * 6, "never reached")
    with pytest.raises(_StatusError):
        gemini_client.call_with_fallback(call, "recap")
    assert call.models == [PRIMARY, FALLBACK] * 3
    assert sleeps == list(gemini_client.RETRY_DELAYS_S)
    assert "giving up" in alerts[-1]


def test_only_overloaded_models_are_retried(
    sleeps: list[float], alerts: list[str]
) -> None:
    call = _Calls(429, 503, "text")
    assert gemini_client.call_with_fallback(call, "recap") == "text"
    assert call.models == [PRIMARY, FALLBACK, FALLBACK]


@pytest.mark.parametrize("status", [429, 400, 401])
def test_quota_and_client_errors_are_not_retried(
    sleeps: list[float], alerts: list[str], status: int
) -> None:
    call = _Calls(status, status, "never reached")
    with pytest.raises(_StatusError):
        gemini_client.call_with_fallback(call, "Match blurb for match 7")
    assert call.models == [PRIMARY, FALLBACK]
    assert sleeps == []
    assert "Match blurb for match 7" in alerts[-1]
    assert f"status={status}, giving up" in alerts[-1]
    assert f"_StatusError: Error code: {status}" in alerts[-1]


def test_errors_without_a_status_fall_back_but_are_not_retried(
    sleeps: list[float], alerts: list[str]
) -> None:
    def call(model: str) -> str:
        raise ValueError("no text")

    with pytest.raises(ValueError):
        gemini_client.call_with_fallback(call, "recap")
    assert sleeps == []
    assert len(alerts) == 2


def test_sdk_retries_are_off() -> None:
    assert gemini_client.RETRY_OPTIONS.attempts == 1
