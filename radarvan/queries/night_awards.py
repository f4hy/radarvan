"""Loading for the battle-plan awards of the night (`radarvan/night_awards.py`)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from .. import night_awards
from ..api_types import GameNightAwards
from ..cache import competitive_matches
from ..db_utils import ReplayManager
from ..derived import CORPUS, derived
from ..match_details import DETAILS_VERSION
from ..game_night import decided_team_game, night_revealed


# `coverage` is a key for the same reason as queries/mvp.py: a details warm
# changes the answer without moving CORPUS.
@derived(on=CORPUS, maxsize=16)
def _night_awards(
    replay_manager: ReplayManager, night: date, coverage: int
) -> GameNightAwards | None:
    games = [
        g
        for g in competitive_matches(replay_manager).values()
        if g.date == night and decided_team_game(g)
    ]
    data = replay_manager.get_cached_award_data([g.id for g in games], DETAILS_VERSION)
    # Replays from before cncstats recorded kill events have none at all.
    scored = [
        night_awards.ScoredGame(g.id, night_awards.zone_values(g, data[g.id]))
        for g in games
        if g.id in data and data[g.id].kill_events
    ]
    if not scored:
        return None
    return night_awards.judge(night, len(games), scored)


def game_night_awards(
    replay_manager: ReplayManager, night: date
) -> GameNightAwards | None:
    """None hides the section: before the night is revealed, or with no scored games."""
    if not night_revealed(night, datetime.now(UTC)):
        return None
    return _night_awards(
        replay_manager, night, replay_manager.count_cached_details(DETAILS_VERSION)
    )
