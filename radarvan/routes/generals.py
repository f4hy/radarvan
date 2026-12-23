"""Generals (faction) stats endpoints."""

import structlog

from fastapi import APIRouter, Depends

from .. import general_stats
from ..api_types import GeneralMatchups, GeneralStats
from ..db_utils import ReplayManager
from ..dependencies import cache_short, get_replay_manager
from ..queries import WindowedCompetitiveGames

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["generals"])


@router.get("/api/generalstats", dependencies=[Depends(cache_short)])
def get_generals_stats(
    game_list: WindowedCompetitiveGames,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> GeneralStats:
    """Win/loss and value-destroyed totals per general."""
    # Value destroyed comes from rows the nightly recompute stores.
    logger.info("getting generals stats")
    value_stats = general_stats.value_stats_from_computed(
        replay_manager.get_computed_stats()
    )
    return general_stats.get_generals_stats(game_list, value_stats)


@router.get("/api/generalstats/matchups", dependencies=[Depends(cache_short)])
def get_general_matchups(game_list: WindowedCompetitiveGames) -> GeneralMatchups:
    """Actual win/loss for every pair of generals that has faced off."""
    logger.info("getting general matchups")
    return general_stats.get_general_matchups(game_list)
