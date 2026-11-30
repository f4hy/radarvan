"""Corpus selection and loading for the MVP-of-the-night experiment (`radarvan/mvp.py`)."""

from __future__ import annotations

from datetime import date

from .. import mvp
from ..api_types import NightMvp
from ..cache import competitive_matches
from ..db_utils import ReplayManager
from ..derived import CORPUS, derived
from ..match_details import DETAILS_VERSION

# Bounds how many matches' kill totals are held at once while loading.
_CHUNK = 200


@derived(on=CORPUS, maxsize=1)
def scored_nights(replay_manager: ReplayManager, coverage: int) -> dict[date, NightMvp]:
    # `coverage` (cached-details count) is a key param: a details warm changes
    # the answer without moving CORPUS - same reason as queries/powers.py.
    games = [g for g in competitive_matches(replay_manager).values() if mvp.counts(g)]
    team_games: list[mvp.TeamGame] = []
    for i in range(0, len(games), _CHUNK):
        chunk = games[i : i + _CHUNK]
        totals = replay_manager.get_cached_kill_totals(
            [g.id for g in chunk], DETAILS_VERSION
        )
        team_games.extend(mvp.team_game(g, totals.get(g.id)) for g in chunk)
    return mvp.score_nights(team_games)


def _nights(replay_manager: ReplayManager) -> dict[date, NightMvp]:
    return scored_nights(
        replay_manager, replay_manager.count_cached_details(DETAILS_VERSION)
    )


def night_mvp(replay_manager: ReplayManager, night: date) -> NightMvp | None:
    return _nights(replay_manager).get(night)


def recent_mvps(replay_manager: ReplayManager, nights: int) -> list[NightMvp]:
    scored = _nights(replay_manager)
    return [scored[n] for n in sorted(scored, reverse=True)[:nights]]
