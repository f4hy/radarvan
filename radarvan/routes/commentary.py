"""The two LLM blurbs about a bracket set: pre-game hype and post-game recap."""
# A cache miss bills a real call, so keys must be enumerable. `force_refresh` overwrites
# the cached row, `bypass_cache` leaves it; both need an admin key.

import threading
import time
from collections.abc import Callable, Hashable
from typing import Literal, NamedTuple

import structlog
from fastapi import APIRouter, Depends, HTTPException

from .. import bracket
from ..api_types import (
    BracketMatchOutput,
    BracketSummaryResponse,
    MatchInfo,
    MatchupCommentaryPromptPreview,
    MatchupCommentaryResponse,
    PlayerName,
)
from ..commentary import matchup_commentary, postgame_summary
from ..db_utils import ReplayManager
from ..commentary.llm import Prompt
from ..dependencies import (
    IS_DEV,
    db_manager,
    get_bracket_repo,
    get_bracket_summary_repo,
    get_replay_manager,
    get_tournament_repo,
    has_admin_access,
)
from ..queries import bracket as query_bracket
from ..repositories import (
    BracketRepo,
    BracketSummaryRepo,
    MatchupCommentaryRepo,
    TournamentRepo,
)

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["commentary"])

# Generation can outlive Heroku's 30s router timeout, so a miss starts it on a
# background thread and answers `pending`; the UI polls until the row lands.
# Keys are bounded (rounds x players, tournaments x stages), so never evicted.
_in_flight: set[Hashable] = set()
_failed_at: dict[Hashable, float] = {}
_state_guard = threading.Lock()
# A failed key answers 502 for this long, so polling can't re-bill a call the
# provider just refused.
FAILURE_COOLDOWN_S = 15 * 60

type Claim = Literal["started", "running", "failed"]


def _claim(key: Hashable, *, retry_failed: bool) -> Claim:
    with _state_guard:
        if key in _in_flight:
            return "running"
        failed_at = _failed_at.get(key)
        recently_failed = (
            failed_at is not None and time.monotonic() - failed_at < FAILURE_COOLDOWN_S
        )
        if recently_failed and not retry_failed:
            return "failed"
        _in_flight.add(key)
        _failed_at.pop(key, None)
        return "started"


def _release(key: Hashable) -> None:
    with _state_guard:
        _in_flight.discard(key)


def _run(
    key: Hashable, generate: Callable[[], str], save: Callable[[str], None]
) -> None:
    try:
        save(generate())
    except Exception:
        logger.exception("background generation failed", key=repr(key))
        with _state_guard:
            _failed_at[key] = time.monotonic()
    finally:
        _release(key)


def _spawn(
    key: Hashable, generate: Callable[[], str], save: Callable[[str], None]
) -> None:
    threading.Thread(
        target=_run, args=(key, generate, save), daemon=True, name="llm-generate"
    ).start()


def _start_generation(
    key: Hashable,
    reread: Callable[[], str | None] | None,
    prompt: Callable[[], Prompt],
    generate: Callable[[Prompt], str],
    save: Callable[[str], None],
    *,
    retry_failed: bool,
) -> str | None:
    """Start generating `key` unless it already is; 502 if it just failed."""
    # Returns the text if another request saved it meanwhile. The prompt is built here
    # so the background thread holds no DB connection.
    claim = _claim(key, retry_failed=retry_failed)
    if claim == "failed":
        raise HTTPException(status_code=502, detail="generation failed")
    if claim == "running":
        return None
    try:
        text = reread() if reread is not None else None
        if text is not None:
            _release(key)
            return text
        built = prompt()
    except Exception:
        _release(key)
        raise
    _spawn(key, lambda: generate(built), save)
    return None


@router.get("/api/matchup_commentary/")
def get_matchup_commentary(
    player1: PlayerName,
    player2: PlayerName,
    round_name: str,
    bypass_cache: bool = False,
    force_refresh: bool = False,
    admin_access: bool = Depends(has_admin_access),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchupCommentaryResponse:
    """Pre-game hype for a 1v1 matchup. A cache miss bills an LLM call."""
    # A miss answers `pending` and generates in the background. `round_name` must be a
    # real one, or callers could mint billable keys. `bypass_cache` generates inline and
    # wins over `force_refresh`.
    skip_cache_read = bypass_cache or force_refresh
    if skip_cache_read and not admin_access:
        raise HTTPException(
            status_code=403,
            detail="bypass_cache/force_refresh require an admin-tier API key",
        )
    if round_name not in bracket.known_round_names():
        raise HTTPException(status_code=400, detail=f"unknown round: {round_name}")
    cached = (
        None
        if skip_cache_read
        else replay_manager.get_cached_commentary(player1, player2, round_name)
    )
    if cached is not None:
        return MatchupCommentaryResponse(commentary=cached)

    if not matchup_commentary.commentary_available():
        raise HTTPException(
            status_code=503,
            detail="commentary generation is not available on this server",
        )

    def prompt() -> Prompt:
        return matchup_commentary.build_prompt(
            replay_manager, player1, player2, round_name
        )

    def generate(built: Prompt) -> str:
        return matchup_commentary.generate_commentary(built, player1, player2)

    if bypass_cache:
        try:
            text = generate(prompt())
        except matchup_commentary.CommentaryGenerationError as e:
            logger.error("matchup commentary generation failed", exc_info=e)
            raise HTTPException(
                status_code=502, detail="commentary generation failed"
            ) from e
        return MatchupCommentaryResponse(commentary=text)

    def save(text: str) -> None:
        with db_manager.get_session() as session:
            MatchupCommentaryRepo(session).save_commentary(
                player1, player2, round_name, text, matchup_commentary.active_provider()
            )

    saved = _start_generation(
        ("commentary", player1, player2, round_name),
        None
        if skip_cache_read
        else lambda: replay_manager.get_cached_commentary(player1, player2, round_name),
        prompt,
        generate,
        save,
        retry_failed=force_refresh,
    )
    if saved is not None:
        return MatchupCommentaryResponse(commentary=saved)
    return MatchupCommentaryResponse(pending=True)


@router.get("/api/matchup_commentary/prompt_preview", include_in_schema=IS_DEV)
def get_matchup_commentary_prompt_preview(
    player1: PlayerName,
    player2: PlayerName,
    round_name: str,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchupCommentaryPromptPreview:
    """Dev-only: the exact prompt for this matchup, without calling the API."""
    prompt = matchup_commentary.build_prompt(
        replay_manager, player1, player2, round_name
    )
    return MatchupCommentaryPromptPreview(
        system=prompt.system,
        user_message=prompt.user_message,
        system_chars=len(prompt.system),
        user_message_chars=len(prompt.user_message),
    )


class RecappableSet(NamedTuple):
    """A completed set with all its games on record, and its recap's cache key."""

    match: BracketMatchOutput
    tournament_id: int
    games: list[MatchInfo]


def _recappable_set(
    match_id: str,
    repo: BracketRepo,
    tournament_repo: TournamentRepo,
    replay_manager: ReplayManager,
) -> RecappableSet | None:
    """The set behind `match_id` if it can be recapped, else None."""
    # It needs as many linked games as the score says, or the recap would describe a
    # sweep that never happened. No preview: one cached recap serves everyone.
    try:
        loaded = query_bracket.load_match(repo, match_id)
    except query_bracket.BracketMatchNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    parent = query_bracket.tournament_for_bracket(loaded.tournament, tournament_repo)
    if parent is None:
        return None
    output = query_bracket.build_output_from_states(
        loaded.tournament, loaded.raw_states
    )
    match = next((m for m in output.matches if m.match_id == match_id), None)
    if match is None or match.status != "completed":
        return None
    if match.winner is None or match.player_a is None or match.player_b is None:
        return None
    if match.score_a is None or match.score_b is None:
        return None

    games = query_bracket.match_games(
        loaded, tournament_repo, replay_manager, allow_preview=False
    ).linked
    if len(games) < match.score_a + match.score_b:
        return None
    return RecappableSet(match=match, tournament_id=parent.id, games=games)


@router.get("/api/bracket_summary/{match_id}")
def get_bracket_summary(
    match_id: str,
    bypass_cache: bool = False,
    force_refresh: bool = False,
    admin_access: bool = Depends(has_admin_access),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    summary_repo: BracketSummaryRepo = Depends(get_bracket_summary_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> BracketSummaryResponse:
    """Post-game recap of one bracket set. A cache miss bills an LLM call."""
    # A miss answers `pending`; `ready=false` means some games aren't linked yet, and is
    # free. Use `force_refresh` after relinking games.
    skip_cache_read = bypass_cache or force_refresh
    if skip_cache_read and not admin_access:
        raise HTTPException(
            status_code=403,
            detail="bypass_cache/force_refresh require an admin-tier API key",
        )
    recappable = _recappable_set(match_id, repo, tournament_repo, replay_manager)
    if recappable is None:
        return BracketSummaryResponse(match_id=match_id, ready=False)

    cached = (
        None
        if skip_cache_read
        else summary_repo.get_cached_summary(recappable.tournament_id, match_id)
    )
    if cached is not None:
        return BracketSummaryResponse(match_id=match_id, ready=True, summary=cached)

    if not matchup_commentary.commentary_available():
        raise HTTPException(
            status_code=503,
            detail="commentary generation is not available on this server",
        )

    def prompt() -> Prompt:
        return postgame_summary.build_prompt(
            replay_manager, recappable.match, recappable.games
        )

    def generate(built: Prompt) -> str:
        return postgame_summary.generate_summary(built, recappable.match)

    if bypass_cache:
        try:
            text = generate(prompt())
        except matchup_commentary.CommentaryGenerationError as e:
            logger.error(
                "bracket summary generation failed", exc_info=e, stage=match_id
            )
            raise HTTPException(
                status_code=502, detail="summary generation failed"
            ) from e
        return BracketSummaryResponse(match_id=match_id, ready=True, summary=text)

    def save(text: str) -> None:
        with db_manager.get_session() as session:
            BracketSummaryRepo(session).save_summary(
                recappable.tournament_id,
                match_id,
                text,
                matchup_commentary.active_provider(),
            )

    saved = _start_generation(
        ("summary", recappable.tournament_id, match_id),
        None
        if skip_cache_read
        else lambda: summary_repo.get_cached_summary(
            recappable.tournament_id, match_id
        ),
        prompt,
        generate,
        save,
        retry_failed=force_refresh,
    )
    if saved is not None:
        return BracketSummaryResponse(match_id=match_id, ready=True, summary=saved)
    return BracketSummaryResponse(match_id=match_id, ready=True, pending=True)


@router.get("/api/bracket_summary_preview/{match_id}", include_in_schema=IS_DEV)
def get_bracket_summary_prompt_preview(
    match_id: str,
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchupCommentaryPromptPreview:
    """Dev-only: the exact prompt for this set's recap, without calling the API."""
    recappable = _recappable_set(match_id, repo, tournament_repo, replay_manager)
    if recappable is None:
        raise HTTPException(
            status_code=404, detail=f"{match_id} has no complete set to recap"
        )
    prompt = postgame_summary.build_prompt(
        replay_manager, recappable.match, recappable.games
    )
    return MatchupCommentaryPromptPreview(
        system=prompt.system,
        user_message=prompt.user_message,
        system_chars=len(prompt.system),
        user_message_chars=len(prompt.user_message),
    )
