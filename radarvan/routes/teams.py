"""Team stats endpoints."""

from fastapi import APIRouter, Depends, Query

from .. import roster_history as roster_history_module
from .. import team_stats as team_stats_module
from ..api_types import PlayerName, RosterHistory, TeamStatsResponse
from ..dependencies import cache_short
from ..queries import UnfilteredCompetitiveGames

router = APIRouter(tags=["teams"])


@router.get("/api/team_stats/", dependencies=[Depends(cache_short)])
def get_team_stats(games: UnfilteredCompetitiveGames) -> TeamStatsResponse:
    """Get win/loss records grouped by team composition, for teams with >5 games."""
    return team_stats_module.get_team_stats(games)


@router.get("/api/roster_history/", dependencies=[Depends(cache_short)])
def get_roster_history(
    games: UnfilteredCompetitiveGames, players: list[PlayerName] = Query(default=[])
) -> RosterHistory:
    """How these players have done as teammates, and against each other as a group."""
    return roster_history_module.roster_history(games, frozenset(players))
