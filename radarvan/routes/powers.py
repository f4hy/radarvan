"""Generals-power picks and usage endpoints."""

import structlog

from fastapi import APIRouter, Depends

from ..api_types import PlayerName, PowerStats
from ..db_utils import ReplayManager
from ..dependencies import cache_short, get_replay_manager
from ..queries import power_stats

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["powers"])


@router.get("/api/power_stats/", dependencies=[Depends(cache_short)])
def get_power_stats(
    player: PlayerName | None = None,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> PowerStats:
    """One player's generals-power habits, against the rest of the group."""
    # Takes a ReplayManager because `power_stats` folds the corpus itself, once per
    # version.
    logger.info("getting power stats", player=player)
    return power_stats(replay_manager, player)
