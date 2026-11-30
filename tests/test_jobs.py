from concurrent.futures import Future

import pytest

from radarvan import jobs


def test_kill_overdue_notifies_flushes_then_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    posted: Future[None] = Future()
    posted.set_result(None)

    def fake_notify(message: str) -> Future[None]:
        events.append(f"notify: {message.splitlines()[0]}")
        return posted

    monkeypatch.setattr(jobs, "notify", fake_notify)
    monkeypatch.setattr(jobs, "flush_spans", lambda: events.append("flush"))
    monkeypatch.setattr(jobs.os, "_exit", lambda code: events.append(f"exit {code}"))

    jobs._kill_overdue("game_night")

    assert events == [
        f"notify: Scheduled job `game_night` killed after {jobs.JOB_TIME_LIMIT_S // 60} min.",
        "flush",
        "exit 1",
    ]
