"""The game-night recap: one evening of games as a page."""
# No read here generates. A date is an unbounded key, so filling the cache on a miss
# would bill for every old night someone opens.

from datetime import date
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from .. import queries
from ..api_types import (
    GameNightAwards,
    GameNightBackfill,
    GameNightBackfillNight,
    GameNightBackfillOutcome,
    GameNightRecap,
    GameNightSummaryStatus,
    MatchBlurbBackfill,
    MatchBlurbBackfillNight,
    MatchBlurbRun,
    GameNightMvp,
    MvpListQuery,
    MvpSettings,
    NightMvp,
    NightNetstats,
)
from ..commentary import llm, match_blurb, night_summary
from ..dependencies import (
    ADMIN_LOGIN,
    OPS_ADMIN,
    cache_short,
    db_manager,
    get_game_night_summary_repo,
    get_match_blurb_repo,
    get_netstats_repo,
    get_replay_manager,
)
from ..db_utils import ReplayManager
from ..notify import notify_async
from ..queries import AllGames, NightGames, UnfilteredCompetitiveGames
from ..queries import mvp as mvp_queries
from ..queries import night_awards as night_award_queries
from ..repositories import GameNightSummaryRepo, MatchBlurbRepo, NetstatsRepo
from ..run_slot import RunSlot

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["game night"])

# Operational routes the admin control panel drives. Cookie-authenticated, so
# included in main.py without the API-key dependency; every route here carries
# `dependencies=OPS_ADMIN`.
session_router = APIRouter(tags=["game night"])


def summary_status(
    night: date, summaries: GameNightSummaryRepo
) -> GameNightSummaryStatus:
    stored = summaries.get_night_summary(night)
    return GameNightSummaryStatus(
        date=night,
        has_summary=stored is not None,
        provider=stored.provider if stored else None,
        computed_at=stored.computed_at if stored else None,
    )


@router.get("/api/game_night/{night}", dependencies=[Depends(cache_short)])
async def get_game_night_recap(
    night: date,
    all_games: AllGames,
    competitive: UnfilteredCompetitiveGames,
    summaries: GameNightSummaryRepo = Depends(get_game_night_summary_repo),
    blurbs: MatchBlurbRepo = Depends(get_match_blurb_repo),
) -> GameNightRecap:
    """The recap for one game night, by its date key from `/api/dates/`."""
    # A night with no games returns zeros, not a 404.
    night_games = await queries.build_night_recap(
        night, all_games, competitive, db_manager
    )
    recap = night_games.recap
    # Never mutate in place - see the "no mutating inputs" rule in CLAUDE.md.
    update: dict[str, object] = {
        "highlights": queries.with_blurbs(recap.highlights, blurbs)
    }
    stored = summaries.get_night_summary(night)
    if stored is not None:
        update |= {
            "ai_summary": stored.summary,
            "ai_summary_provider": stored.provider,
            "ai_summary_computed_at": stored.computed_at,
        }
    return recap.model_copy(update=update)


@router.get("/api/game_night_mvp/{night}", dependencies=[Depends(cache_short)])
def get_game_night_mvp(
    night: date,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> GameNightMvp | None:
    """The night's MVP under the default rule; null hides it (see mvp.public_view)."""
    return mvp_queries.game_night_mvp(replay_manager, night)


@router.get("/api/game_night_awards/{night}", dependencies=[Depends(cache_short)])
def get_game_night_awards(
    night: date,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> GameNightAwards | None:
    """Bombardment, Hold the Line and Search and Destroy: enemy value destroyed by zone."""
    return night_award_queries.game_night_awards(replay_manager, night)


@router.get("/api/game_night_netstats/{night}", dependencies=[Depends(cache_short)])
def get_game_night_netstats(
    night: date,
    all_games: AllGames,
    netstats: NetstatsRepo = Depends(get_netstats_repo),
) -> NightNetstats:
    """Who the night spent its freezes and stutter waiting on, over the games with client logs."""
    return queries.night_netstats(night, all_games, netstats)


@router.get("/api/game_night_summaries", dependencies=[Depends(cache_short)])
def list_game_night_summaries(
    limit: int = 60,
    summaries: GameNightSummaryRepo = Depends(get_game_night_summary_repo),
) -> list[date]:
    """Game nights that have a stored LLM recap, newest first."""
    return summaries.list_summarized_nights(limit)


@router.get("/api/game_night_status/{night}", dependencies=[Depends(cache_short)])
def get_game_night_summary_status(
    night: date,
    summaries: GameNightSummaryRepo = Depends(get_game_night_summary_repo),
) -> GameNightSummaryStatus:
    """Whether a night has a stored LLM recap, without shipping its text."""
    return summary_status(night, summaries)


# MVP of the night is an admin-only experiment until its thresholds are tuned.
@session_router.get("/api/admin/mvp", dependencies=ADMIN_LOGIN)
def list_night_mvps(
    query: Annotated[MvpListQuery, Query()],
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[NightMvp]:
    """The most recent nights' MVP results, newest first, under the given settings."""
    rule = MvpSettings.model_validate(query.model_dump(exclude={"nights"}))
    return mvp_queries.recent_mvps(replay_manager, query.nights, rule)


@session_router.get("/api/admin/mvp/{night}", dependencies=ADMIN_LOGIN)
def get_night_mvp(
    night: date,
    rule: Annotated[MvpSettings, Query()],
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> NightMvp:
    """One night's MVP result with every candidate's numbers."""
    result = mvp_queries.night_mvp(replay_manager, night, rule)
    if result is None:
        raise HTTPException(status_code=404, detail=f"no counted team games on {night}")
    return result


# The billed routes below answer with a plan and call the LLM in the background, because
# Heroku cuts a request off at 30s while the call still bills. Each claims `manual_run`
# first, so a second request gets a 409.

_BUSY_SUMMARY = "a game night summary is already being generated"
_BUSY_BLURBS = "match blurbs are already being generated"


def _require_provider() -> None:
    if not llm.commentary_available():
        raise HTTPException(
            status_code=503, detail="LLM generation is not available on this server"
        )


def _reserve(slot: RunSlot, busy: bool, detail: str) -> None:
    if busy or not slot.try_reserve():
        raise HTTPException(status_code=409, detail=detail)


async def _summarize_nights(nights: list[NightGames]) -> None:
    try:
        with db_manager.get_replay_manager() as replay_manager:
            summaries = GameNightSummaryRepo(replay_manager.session)
            for night_games in nights:
                night = night_games.recap.date
                try:
                    await night_summary.generate_and_store(
                        night_games.recap,
                        queries.night_narratives(night_games),
                        summaries,
                    )
                except llm.CommentaryGenerationError as e:
                    # A provider error will hit every remaining night the same way.
                    logger.error(
                        "game night summary generation failed",
                        night=str(night),
                        exc_info=e,
                    )
                    await notify_async(f"Game night recap for {night} failed: {e}")
                    return
    finally:
        night_summary.manual_run.release()


async def _caption_nights(plan: list[tuple[NightGames, int]], force: bool) -> None:
    try:
        with db_manager.get_replay_manager() as replay_manager:
            blurbs = MatchBlurbRepo(replay_manager.session)
            for night_games, calls in plan:
                night = night_games.recap.date
                try:
                    await match_blurb.generate_night_blurbs(
                        night_games, blurbs, force=force, max_calls=calls
                    )
                except llm.CommentaryGenerationError as e:
                    logger.error(
                        "match blurb generation failed", night=str(night), exc_info=e
                    )
                    await notify_async(f"Match blurbs for {night} failed: {e}")
                    return
    finally:
        match_blurb.manual_run.release()


@session_router.post(
    "/api/generate_game_night_summary/{night}",
    dependencies=OPS_ADMIN,
    status_code=202,
)
async def generate_game_night_summary(
    night: date,
    all_games: AllGames,
    competitive: UnfilteredCompetitiveGames,
    background_tasks: BackgroundTasks,
    force: bool = False,
    summaries: GameNightSummaryRepo = Depends(get_game_night_summary_repo),
) -> GameNightSummaryStatus:
    """Queue one night's billed LLM recap; poll `/api/game_night_status/{night}`."""
    # `force` rewrites an existing one. The night doesn't have to be closed.
    if night_summary.busy():
        raise HTTPException(status_code=409, detail=_BUSY_SUMMARY)
    if not force and summaries.has_night_summary(night):
        raise HTTPException(
            status_code=409,
            detail=f"{night} already has a summary; pass force=true to overwrite",
        )
    _require_provider()
    night_games = await queries.build_night_recap(
        night, all_games, competitive, db_manager
    )
    if night_games.recap.match_count == 0:
        raise HTTPException(status_code=400, detail=f"no matches on game night {night}")
    _reserve(night_summary.manual_run, night_summary.busy(), _BUSY_SUMMARY)
    background_tasks.add_task(_summarize_nights, [night_games])
    return summary_status(night, summaries)


@session_router.post(
    "/api/generate_match_blurbs/{night}", dependencies=OPS_ADMIN, status_code=202
)
async def generate_match_blurbs(
    night: date,
    all_games: AllGames,
    competitive: UnfilteredCompetitiveGames,
    background_tasks: BackgroundTasks,
    force: bool = False,
    blurbs: MatchBlurbRepo = Depends(get_match_blurb_repo),
) -> MatchBlurbRun:
    """Queue billed captions for one night's top matches; `force` redoes them."""
    if match_blurb.busy():
        raise HTTPException(status_code=409, detail=_BUSY_BLURBS)
    _require_provider()
    night_games = await queries.build_night_recap(
        night, all_games, competitive, db_manager
    )
    queued = [
        p.match.id for p in match_blurb.uncaptioned(night_games, blurbs, force=force)
    ]
    picked = [p.match.id for p in match_blurb.pick_candidates(night_games)]
    if queued:
        _reserve(match_blurb.manual_run, match_blurb.busy(), _BUSY_BLURBS)
        background_tasks.add_task(_caption_nights, [(night_games, len(queued))], force)
    return MatchBlurbRun(date=night, picked=picked, queued=queued)


@session_router.post(
    "/api/backfill_match_blurbs", dependencies=OPS_ADMIN, status_code=202
)
async def backfill_match_blurbs(
    all_games: AllGames,
    competitive: UnfilteredCompetitiveGames,
    background_tasks: BackgroundTasks,
    days: int = 7,
    max_to_update: int = 3,
    blurbs: MatchBlurbRepo = Depends(get_match_blurb_repo),
) -> MatchBlurbBackfill:
    """Queue billed captions for the last `days` closed nights, newest first."""
    # `max_to_update` caps the calls; 0 is a free dry run. Never overwrites.
    if days < 1:
        raise HTTPException(status_code=400, detail="days must be at least 1")
    if max_to_update < 0:
        raise HTTPException(
            status_code=400, detail="max_to_update must not be negative"
        )
    if match_blurb.busy():
        raise HTTPException(status_code=409, detail=_BUSY_BLURBS)
    if max_to_update > 0:
        _require_provider()
    budget = max_to_update
    nights: list[MatchBlurbBackfillNight] = []
    plan: list[tuple[NightGames, int]] = []
    for night in queries.closed_nights_within(all_games, days):
        night_games = await queries.build_night_recap(
            night, all_games, competitive, db_manager
        )
        report = match_blurb.plan_night(night_games, blurbs, budget)
        budget -= report.queued
        nights.append(report)
        if report.queued:
            plan.append((night_games, report.queued))
    if plan:
        _reserve(match_blurb.manual_run, match_blurb.busy(), _BUSY_BLURBS)
        background_tasks.add_task(_caption_nights, plan, False)
    return MatchBlurbBackfill(
        days=days,
        queued=sum(n.queued for n in nights),
        pending=sum(n.pending for n in nights),
        nights=nights,
    )


@session_router.post(
    "/api/backfill_game_night_summaries", dependencies=OPS_ADMIN, status_code=202
)
async def backfill_game_night_summaries(
    all_games: AllGames,
    competitive: UnfilteredCompetitiveGames,
    background_tasks: BackgroundTasks,
    days: int = 7,
    max_to_update: int = 1,
    summaries: GameNightSummaryRepo = Depends(get_game_night_summary_repo),
) -> GameNightBackfill:
    """Queue missing billed recaps for the last `days` nights, newest first."""
    # `max_to_update` caps the calls. Never overwrites; use
    # `generate_game_night_summary` with `force` for that. The report lists every night
    # considered.
    if days < 1:
        raise HTTPException(status_code=400, detail="days must be at least 1")
    if max_to_update < 1:
        raise HTTPException(status_code=400, detail="max_to_update must be at least 1")
    if night_summary.busy():
        raise HTTPException(status_code=409, detail=_BUSY_SUMMARY)
    _require_provider()

    nights: list[GameNightBackfillNight] = []
    queued: list[NightGames] = []
    outcome: GameNightBackfillOutcome
    for night in queries.closed_nights_within(all_games, days):
        played = queries.on_night(all_games, night)
        if summaries.has_night_summary(night):
            outcome = "already_summarized"
        elif len(played) < night_summary.MIN_MATCHES_FOR_SUMMARY:
            outcome = "too_few_games"
        elif len(queued) >= max_to_update:
            outcome = "not_attempted"
        else:
            queued.append(
                await queries.build_night_recap(
                    night, all_games, competitive, db_manager
                )
            )
            outcome = "queued"
        nights.append(
            GameNightBackfillNight(date=night, matches=len(played), outcome=outcome)
        )
    if queued:
        _reserve(night_summary.manual_run, night_summary.busy(), _BUSY_SUMMARY)
        logger.info(
            "queued game night summaries", nights=[str(n.recap.date) for n in queued]
        )
        background_tasks.add_task(_summarize_nights, queued)
    remaining = sum(1 for n in nights if n.outcome == "not_attempted")
    return GameNightBackfill(
        days=days, queued=len(queued), remaining=remaining, nights=nights
    )
