"""The per-night records on the Matches page.

They sit beside a list of every game of the night, but have to be the same
numbers Game Night shows, which counts only decided competitive games.
"""

from datetime import date

import pytest

from radarvan import game_night
from radarvan.api_types import Team
from radarvan.queries import counted_on_night
from radarvan.routes import matches as routes

import corpus

NIGHT = date(2026, 1, 5)


@pytest.fixture
def night(monkeypatch: pytest.MonkeyPatch) -> list:
    counted = [corpus.match(1, day=5), corpus.match(2, day=5, map_name="maps/defcon6")]
    uncounted = [
        corpus.match(3, day=5, winner=Team.NONE),
        corpus.match(4, day=5, incomplete="disconnect"),
    ]
    games = {m.id: m for m in [*counted, *uncounted, corpus.match(5, day=6)]}
    # Undecided games are still "competitive"; the night's own filter drops them.
    competitive = {i: games[i] for i in (1, 2, 3, 5)}
    monkeypatch.setattr(routes, "sorted_deduped_matches", lambda _rm: games)
    monkeypatch.setattr(routes, "competitive_matches", lambda _rm: competitive)
    return list(competitive.values())


def test_records_match_the_game_night_standings(night: list) -> None:
    result = routes.get_matches_by_date(NIGHT, replay_manager=object())
    standings = game_night.player_lines(counted_on_night(night, NIGHT), {})
    assert len(result.matches) == 4, "every game of the night is still listed"
    assert [(r.player, r.wins, r.losses) for r in result.records] == [
        (line.player, line.wins, line.losses) for line in standings
    ]
    assert (result.records[0].wins, result.records[0].losses) == (2, 0)


def test_a_filter_narrows_the_records_too(night: list) -> None:
    result = routes.get_matches_by_date(
        NIGHT, map_name="maps/defcon6", replay_manager=object()
    )
    assert [m.id for m in result.matches] == [2]
    assert {r.wins + r.losses for r in result.records} == {1}
