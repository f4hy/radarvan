"""Corpus selection and loading for the MVP-of-the-night experiment (`radarvan/mvp.py`)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from .. import mvp
from ..api_types import GameNightMvp, MvpSettings, NightMvp
from ..cache import competitive_matches, register_warmer
from ..dependencies import db_manager
from ..db_utils import ReplayManager
from ..derived import CORPUS, derived
from ..game_night import decided_team_game, night_revealed
from ..match_details import DETAILS_VERSION

# Bounds how many matches' kill totals are held at once while loading.
_CHUNK = 200


# `coverage` (cached-details count) is a key param on both: a details warm changes
# the answer without moving CORPUS - same reason as queries/powers.py.
@derived(on=CORPUS, maxsize=1)
def team_games(replay_manager: ReplayManager, coverage: int) -> list[mvp.TeamGame]:
    games = [
        g for g in competitive_matches(replay_manager).values() if decided_team_game(g)
    ]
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


def game_night_mvp(replay_manager: ReplayManager, night: date) -> GameNightMvp | None:
    """The public view: always the default rule, never the admin page's overrides."""
    if not night_revealed(night, datetime.now(UTC)):
        return None  # skip the work, not just the answer
    result = night_mvp(replay_manager, night, mvp.DEFAULTS)
    return mvp.public_view(result) if result else None


def _warm_default() -> None:
    # The Game Night page asks for the default rule; a cold fit is ~5s.
    with db_manager.get_replay_manager() as rm:
        _fitted(rm, mvp.DEFAULTS)


register_warmer(_warm_default)
