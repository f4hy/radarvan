"""Corpus selection and loading for the MVP-of-the-night experiment (`radarvan/mvp.py`)."""

from __future__ import annotations

from datetime import date

from .. import mvp
from ..api_types import MvpSettings, NightMvp
from ..cache import competitive_matches
from ..db_utils import ReplayManager
from ..derived import CORPUS, derived
from ..match_details import DETAILS_VERSION

# Bounds how many matches' kill totals are held at once while loading.
_CHUNK = 200


# `coverage` (cached-details count) is a key param on both: a details warm changes
# the answer without moving CORPUS - same reason as queries/powers.py.
@derived(on=CORPUS, maxsize=1)
def team_games(replay_manager: ReplayManager, coverage: int) -> list[mvp.TeamGame]:
    games = [g for g in competitive_matches(replay_manager).values() if mvp.counts(g)]
    out: list[mvp.TeamGame] = []
    for i in range(0, len(games), _CHUNK):
        chunk = games[i : i + _CHUNK]
        totals = replay_manager.get_cached_kill_totals(
            [g.id for g in chunk], DETAILS_VERSION
        )
        out.extend(mvp.team_game(g, totals.get(g.id)) for g in chunk)
    return out


# Small: only the admin page's penalty sliders ask for anything but the defaults.
@derived(on=CORPUS, maxsize=3)
def fitted_nights(
    replay_manager: ReplayManager,
    coverage: int,
    player_penalty: float,
    context_penalty: float,
) -> list[mvp.FittedNight]:
    return mvp.fit_nights(
        team_games(replay_manager, coverage), player_penalty, context_penalty
    )


def _fitted(replay_manager: ReplayManager, rule: MvpSettings) -> list[mvp.FittedNight]:
    return fitted_nights(
        replay_manager,
        replay_manager.count_cached_details(DETAILS_VERSION),
        rule.player_penalty,
        rule.context_penalty,
    )


def night_mvp(
    replay_manager: ReplayManager, night: date, rule: MvpSettings
) -> NightMvp | None:
    found = next((f for f in _fitted(replay_manager, rule) if f.night == night), None)
    return mvp.judge(found, rule) if found else None


def recent_mvps(
    replay_manager: ReplayManager, nights: int, rule: MvpSettings
) -> list[NightMvp]:
    return [
        mvp.judge(f, rule) for f in reversed(_fitted(replay_manager, rule)[-nights:])
    ]
