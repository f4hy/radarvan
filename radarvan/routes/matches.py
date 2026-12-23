"""Match listing, lookup, and match details endpoints."""

from collections import Counter
from datetime import date
import functools
import structlog
from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from .. import durations as durations_module
from .. import game_night, match_narrative
from ..api_types import (
    BuildOrder,
    DurationDistribution,
    MatchDetails,
    MatchInfo,
    MatchNarrative,
    Matches,
    PlayerName,
    PlayerRecord,
    MatchLagFlags,
    Team,
)
from ..cache import competitive_matches, details_from_id, sorted_deduped_matches
from ..db_utils import ReplayManager
from ..dependencies import (
    cache_short,
    get_match_blurb_repo,
    get_netstats_repo,
    get_replay_manager,
)
from ..matches import filter_matches
from ..queries import CompetitiveGames, counted_on_night, lag_flags_on
from ..repositories import MatchBlurbRepo, NetstatsRepo

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["matches"])


def empty_match_details(match_id: int) -> MatchDetails:
    return MatchDetails(
        match_id=match_id,
        costs=[],
        apms=[],
        upgrade_events={},
        stats_data={},
        player_summary=[],
    )


@router.get("/api/dates/", dependencies=[Depends(cache_short)])
def get_dates(
    exclude_dev: bool = False,
    player: PlayerName | None = None,
    map_name: str | None = None,
    game_format: str | None = None,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> dict[date, float]:
    """Every game night we have matches for, with how many were played."""
    # Takes the same filters as `/api/matches/by_date`, so a night's count matches its
    # list.
    replays = filter_matches(
        list(sorted_deduped_matches(replay_manager).values()),
        player=player,
        map_name=map_name,
        game_format=game_format,
        exclude_dev=exclude_dev,
    )
    dates = Counter(r.date for r in replays)
    return dict(sorted(dates.items(), reverse=True))


@router.get("/api/matches/by_date/{date}", dependencies=[Depends(cache_short)])
def get_matches_by_date(
    date: date,
    exclude_dev: bool = False,
    player: PlayerName | None = None,
    map_name: str | None = None,
    game_format: str | None = None,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> Matches:
    """A night's matches, newest first, with each player's record over counted ones."""
    narrowed = functools.partial(
        filter_matches,
        player=player,
        map_name=map_name,
        game_format=game_format,
        exclude_dev=exclude_dev,
    )
    everything = sorted_deduped_matches(replay_manager).values()
    counted = counted_on_night(list(competitive_matches(replay_manager).values()), date)
    return Matches(
        matches=narrowed([m for m in everything if m.date == date]),
        # The same tally as the Game Night standings, so the two pages agree.
        records=[
            PlayerRecord(player=line.player, wins=line.wins, losses=line.losses)
            for line in game_night.player_lines(narrowed(counted), {})
        ],
    )


@router.get("/api/lag_flags/by_date/{date}", dependencies=[Depends(cache_short)])
def get_lag_flags_by_date(
    date: date,
    replay_manager: ReplayManager = Depends(get_replay_manager),
    netstats: NetstatsRepo = Depends(get_netstats_repo),
) -> dict[int, MatchLagFlags]:
    """Who stuttered (potato) or kept freezing (connection), for matches on ``date`` with either."""
    return lag_flags_on(date, replay_manager, netstats)


@router.get("/api/team_games_without_winner/", dependencies=[Depends(cache_short)])
def get_team_games_without_winner(
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[dict[str, Any]]:
    """Return match IDs and dates for team games with no winner (winning_team=0)."""
    all_matches = sorted_deduped_matches(replay_manager)
    return [
        {"match_id": m.id, "date": m.date}
        for m in all_matches.values()
        if m.composition is not None
        and m.composition.is_team_game
        and m.composition.num_teams == 2
        and m.composition.num_humans > 2
        and m.winning_team == Team.NONE
        and (
            m.incomplete == ""
            or m.incomplete is None
            or "no team" in m.incomplete.lower()
        )
    ]


@router.get("/api/match/{match_id}", dependencies=[Depends(cache_short)])
def get_match_by_id(
    match_id: int,
    response: Response,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchInfo | None:
    """Get a single match by its ID."""
    match = sorted_deduped_matches(replay_manager).get(match_id)
    if match is None:
        response.headers["Cache-Control"] = "no-cache"
        return None
    return match


@router.get("/api/details/{match_id}", dependencies=[Depends(cache_short)])
def get_match_details(
    match_id: int,
    response: Response,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchDetails:
    """Details of one match; empty until its replay is parsed."""
    # Short browser hold only: a reparse or override changes them behind the same URL.
    details = details_from_id(match_id, replay_manager)
    if details is None:
        response.headers["Cache-Control"] = "no-cache"
        return empty_match_details(match_id)
    return details


@router.get("/api/build_orders/{match_id}", dependencies=[Depends(cache_short)])
def get_build_orders(
    match_id: int,
    response: Response,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> dict[str, BuildOrder]:
    """Per-player build orders for a match; empty until its replay is parsed."""
    details = details_from_id(match_id, replay_manager)
    if details is None:
        response.headers["Cache-Control"] = "no-cache"
        return {}
    return details.build_orders


@router.get("/api/narrative/{match_id}", dependencies=[Depends(cache_short)])
def get_match_narrative(
    match_id: int,
    response: Response,
    replay_manager: ReplayManager = Depends(get_replay_manager),
    blurbs: MatchBlurbRepo = Depends(get_match_blurb_repo),
) -> MatchNarrative:
    """The match retold as ordered beats; a headline only until it is parsed."""
    # Never generates: the LLM `blurb` is attached only if one is stored.
    match = sorted_deduped_matches(replay_manager).get(match_id)
    if match is None:
        response.headers["Cache-Control"] = "no-cache"
        return MatchNarrative(match_id=match_id, headline="", beats=[])
    details = details_from_id(match_id, replay_manager)
    if details is None:
        response.headers["Cache-Control"] = "no-cache"
    narrative = match_narrative.build_narrative(match, details)
    blurb = blurbs.get_blurbs([match_id]).get(match_id)
    return narrative if blurb is None else narrative.model_copy(update={"blurb": blurb})


@router.get("/api/duration_distribution/", dependencies=[Depends(cache_short)])
def get_duration_distribution(
    games: CompetitiveGames,
    bucket_minutes: float = Query(
        durations_module.DEFAULT_BUCKET_MINUTES,
        ge=0.5,
        le=30.0,
        description="Width of each histogram bar, in minutes",
    ),
    max_minutes: float = Query(
        durations_module.DEFAULT_MAX_MINUTES,
        ge=10.0,
        le=360.0,
        description="Games at or beyond this land in the overflow bar",
    ),
) -> DurationDistribution:
    """How long our games run: a histogram and stats per format."""
    # Competitive games only, or early disconnects would swamp the first bar.
    return durations_module.duration_distribution(games, bucket_minutes, max_minutes)
