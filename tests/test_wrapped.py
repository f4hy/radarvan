"""Who may open a Wrapped, and that every committed file loads."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from radarvan import wrapped
from radarvan.db import User
from radarvan.routes import wrapped as routes

SKIP = User(discord_id="1", discord_username="skip", player_name="Skip")


@pytest.fixture(autouse=True)
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "IS_DEV", False)


def open_at(monkeypatch: pytest.MonkeyPatch, offset: timedelta) -> None:
    monkeypatch.setattr(wrapped, "OPENS_AT", datetime.now(UTC) + offset)


@pytest.mark.parametrize("player", wrapped.players())
def test_every_committed_file_loads(player: str) -> None:
    data = wrapped.load(player)
    assert data is not None
    assert data.player == player
    assert data.year == wrapped.YEAR
    for card in data.cards:
        if card.guess:
            assert card.guess.answer in card.guess.options
            assert card.guess.answer == card.headline


def test_own_wrapped_opens_early_and_others_do_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_at(monkeypatch, timedelta(days=1))
    assert routes.get_wrapped("Skip", SKIP).player == "Skip"
    with pytest.raises(HTTPException) as refused:
        routes.get_wrapped("Neo", SKIP)
    assert refused.value.status_code == 403
    assert not routes.get_wrapped_status(SKIP).can_open_others


def test_everyone_opens_on_the_day_but_only_with_a_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_at(monkeypatch, timedelta(days=-1))
    assert routes.get_wrapped("Neo", SKIP).player == "Neo"
    assert routes.get_wrapped_status(SKIP).can_open_others
    assert not routes.get_wrapped_status(None).can_open_others
    with pytest.raises(HTTPException) as refused:
        routes.get_wrapped("Neo", None)
    assert refused.value.status_code == 401


def test_a_name_that_is_not_a_file_never_becomes_a_path() -> None:
    assert wrapped.load("../2026/Skip") is None
