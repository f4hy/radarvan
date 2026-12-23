"""1v1 double-elimination bracket: public reads, tournament-admin writes."""

from datetime import UTC, datetime
from typing import NamedTuple

import structlog

from fastapi import APIRouter, Depends, HTTPException

from .. import (
    bracket,
    bracket_factions,
    discord_events,
    general_stats,
    map_stats,
    player_ids,
)
from ..api_types import (
    BracketFactionGame,
    BracketMatchGames,
    BracketPredictionLeaderboardEntry,
    BracketTournamentOutput,
    CreateBracketRequest,
    GeneralPickRecord,
    MatchInfo,
    BracketMatchPrediction,
    MapPlayerRecords,
    SetBracketGamesRequest,
    SetBracketMatchRequest,
    SetBracketRevealAtRequest,
    SetMatchPredictionRequest,
)
from ..cache import invalidate_match_caches, sorted_deduped_matches
from ..db import BracketTournament, TournamentGame, User
from ..db_utils import ReplayManager
from ..dependencies import (
    get_bracket_prediction_repo,
    get_bracket_repo,
    get_current_user,
    get_replay_manager,
    get_tournament_repo,
    require_current_user,
)
from ..queries import bracket as query_bracket
from ..repositories import BracketPredictionRepo, BracketRepo, TournamentRepo
from ..repositories.bracket import (
    resolve_from_states,
    seed_to_name,
    states_from_rows,
)

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["bracket"])


def _require_tournament_admin(user: User) -> None:
    if not player_ids.is_tournament_admin(user.discord_id):
        raise HTTPException(status_code=403, detail="Forbidden")


def _load_match(repo: BracketRepo, match_id: str) -> query_bracket.LoadedMatch:
    try:
        return query_bracket.load_match(repo, match_id)
    except query_bracket.BracketMatchNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/api/bracket")
def get_bracket(
    preview: bool = False,
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
) -> BracketTournamentOutput | None:
    """The current bracket, or None. Placements are withheld before `reveal_at`."""
    # `preview=true` lifts that for one request by a tournament admin.
    allow_preview = (
        preview and user is not None and player_ids.is_tournament_admin(user.discord_id)
    )
    return query_bracket.active_bracket(repo, allow_preview=allow_preview)


@router.get("/api/bracket_eligible_players")
def eligible_players() -> list[str]:
    """Known player names - the pool admins pick the 9-16 entrants from."""
    return sorted(player_ids.PLAYER_NAMES)


@router.post("/api/bracket")
def create_bracket(
    req: CreateBracketRequest,
    user: User = Depends(require_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
) -> BracketTournamentOutput:
    """Create (or replace) the bracket with these 9-16 seeded entrants."""
    _require_tournament_admin(user)
    tournament = repo.create([(p.seed, p.player_name) for p in req.players])
    logger.info(
        "bracket created", user_id=user.id, players=[p.player_name for p in req.players]
    )
    return query_bracket.build_output(tournament, repo, allow_preview=True)


@router.post("/api/bracket/reveal_at")
def set_bracket_reveal_at(
    req: SetBracketRevealAtRequest,
    user: User = Depends(require_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
) -> BracketTournamentOutput:
    """Set (or clear, with null) when the bracket becomes publicly visible."""
    _require_tournament_admin(user)
    tournament = repo.get_active()
    if tournament is None:
        raise HTTPException(status_code=404, detail="No active bracket tournament")
    tournament = repo.set_reveal_at(tournament.id, req.reveal_at)
    logger.info("bracket reveal_at set", user_id=user.id, reveal_at=req.reveal_at)
    return query_bracket.build_output(tournament, repo, allow_preview=True)


@router.post("/api/bracket/{match_id}")
def set_bracket_match(
    match_id: str,
    req: SetBracketMatchRequest,
    user: User = Depends(require_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
) -> BracketTournamentOutput:
    """Update a match's schedule, best-of or score (admin only)."""
    # PATCH semantics: omitted fields keep their value, an explicit null clears one.
    _require_tournament_admin(user)
    # Fetched once, then patched in place for the response.
    tournament, raw_states, before, resolved_match = _load_match(repo, match_id)
    existing = raw_states.get(match_id)

    def merged[T](field: str, current: T) -> T:
        value: T = getattr(req, field)
        return value if field in req.model_fields_set else current

    scheduled_at = merged("scheduled_at", existing.scheduled_at if existing else None)
    best_of = merged("best_of", existing.best_of if existing else None)
    score_a = merged("score_a", existing.score_a if existing else None)
    score_b = merged("score_b", existing.score_b if existing else None)

    names_by_seed = seed_to_name(tournament)
    states = states_from_rows(raw_states)

    if score_a is not None or score_b is not None:
        if best_of is None or score_a is None or score_b is None:
            raise HTTPException(
                status_code=400,
                detail="best_of, score_a, and score_b are all required together",
            )
        try:
            bracket.validate_score(best_of, score_a, score_b)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        if resolved_match.player_a is None or resolved_match.player_b is None:
            raise HTTPException(
                status_code=400, detail="This match's players aren't determined yet"
            )

    # Refuse edits that would move players through already scored matches, since those
    # scores would go to the wrong people. Scheduling can't do that, so it skips the
    # check.
    scores_unchanged = (
        best_of == (existing.best_of if existing else None)
        and score_a == (existing.score_a if existing else None)
        and score_b == (existing.score_b if existing else None)
    )
    if not scores_unchanged:
        new_states = dict(states)
        new_states[match_id] = bracket.MatchState(
            best_of=best_of, score_a=score_a, score_b=score_b
        )
        after = bracket.resolve_bracket(names_by_seed, new_states)
        conflicts = bracket.rerouted_scored_matches(
            before, after, states, edited_match_id=match_id
        )
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"This change would alter the players of {', '.join(conflicts)}, "
                    "which already have a recorded score. Clear those results first."
                ),
            )

    scheduled_at_changed = scheduled_at != (existing.scheduled_at if existing else None)

    row = repo.set_match(
        tournament.id,
        match_id,
        scheduled_at,
        best_of,
        score_a,
        score_b,
    )
    raw_states[match_id] = row

    # Best-effort: keep the Discord scheduled event in sync with
    # scheduled_at, but only bother calling out when it actually changed -
    # a pure best_of/score edit shouldn't touch Discord.
    if scheduled_at_changed:
        event_name = (
            f"{resolved_match.player_a or 'TBD'} vs {resolved_match.player_b or 'TBD'} "
            f"({resolved_match.round_name})"
        )
        new_event_id = discord_events.sync_match_event(
            existing_event_id=row.discord_event_id,
            scheduled_at=scheduled_at,
            name=event_name,
        )
        if new_event_id != row.discord_event_id:
            repo.set_discord_event_id(tournament.id, match_id, new_event_id)
            row.discord_event_id = new_event_id

    return query_bracket.build_output_from_states(
        tournament, raw_states, allow_preview=True
    )


@router.get("/api/bracket_games/{match_id}")
def get_bracket_games(
    match_id: str,
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> BracketMatchGames:
    """The games played for one bracket match; empty before `reveal_at`."""
    is_admin = user is not None and player_ids.is_tournament_admin(user.discord_id)
    return query_bracket.match_games(
        _load_match(repo, match_id),
        tournament_repo,
        replay_manager,
        allow_preview=is_admin,
    )


@router.post("/api/bracket_games/{match_id}")
def set_bracket_games(
    match_id: str,
    req: SetBracketGamesRequest,
    user: User = Depends(require_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> BracketMatchGames:
    """Replace the games linked to this bracket match (admin only)."""
    # Links are `manual`, which the detector won't touch. Removed ones are excluded, not
    # deleted, so it can't add them back.
    _require_tournament_admin(user)
    tournament_row, raw_states, _result, resolved = _load_match(repo, match_id)
    parent = query_bracket.tournament_for_bracket(tournament_row, tournament_repo)
    if parent is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "This bracket isn't registered as a tournament yet - run "
                "POST /api/backfill/tournament_games first."
            ),
        )

    wanted = set(req.match_ids)
    known = sorted_deduped_matches(replay_manager)
    unknown = sorted(wanted - set(known))
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown match ids: {unknown}")

    tournament_repo.replace_stage_links(
        parent.id,
        match_id,
        resolved.round_name,
        sorted(wanted, key=lambda m: known[m].timestamp),
    )

    logger.info(
        "bracket games set", user_id=user.id, match_id=match_id, games=sorted(wanted)
    )
    raw = raw_states.get(match_id)
    response = query_bracket.match_games_response(
        match_id,
        resolved,
        raw.scheduled_at if raw else None,
        parent,
        known,
        tournament_repo,
    )
    # MatchInfo is cached on a probe that links don't move, so drop it. Do it last, or
    # building the response would re-derive every match.
    invalidate_match_caches()
    return response


@router.get("/api/bracket_map_records")
def get_bracket_map_records(
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MapPlayerRecords]:
    """Each map's per-player records across the bracket; empty before `reveal_at`."""
    tournament_row = repo.get_active()
    if tournament_row is None:
        return []
    return map_stats.map_player_records(
        _linked_games(tournament_row, user, tournament_repo, replay_manager)
    )


@router.get("/api/bracket_general_records")
def get_bracket_general_records(
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[GeneralPickRecord]:
    """Which generals have been picked across the bracket's linked games, and how each did."""
    tournament_row = repo.get_active()
    if tournament_row is None:
        return []
    return general_stats.general_pick_records(
        _linked_games(tournament_row, user, tournament_repo, replay_manager)
    )


@router.get("/api/bracket_faction_games")
def get_bracket_faction_games(
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    tournament_repo: TournamentRepo = Depends(get_tournament_repo),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[BracketFactionGame]:
    """Every linked 1v1's two generals, its winner, and whether that winner lost the set."""
    tournament_row = repo.get_active()
    if tournament_row is None:
        return []
    links = _visible_links(tournament_row, user, tournament_repo)
    if not links:
        return []
    resolved = resolve_from_states(
        tournament_row, repo.get_match_states(tournament_row.id)
    )
    return bracket_factions.bracket_faction_games(
        links,
        sorted_deduped_matches(replay_manager),
        {m.match_id: m.winner for m in resolved.matches},
    )


def _visible_links(
    tournament_row: BracketTournament,
    user: User | None,
    tournament_repo: TournamentRepo,
) -> list[TournamentGame]:
    """The bracket's game links - none before reveal, since they name who played whom."""
    is_admin = user is not None and player_ids.is_tournament_admin(user.discord_id)
    if not query_bracket.is_revealed(tournament_row, allow_preview=is_admin):
        return []
    parent = query_bracket.tournament_for_bracket(tournament_row, tournament_repo)
    if parent is None:
        return []
    return tournament_repo.list_links(parent.id)


def _linked_games(
    tournament_row: BracketTournament,
    user: User | None,
    tournament_repo: TournamentRepo,
    replay_manager: ReplayManager,
) -> list[MatchInfo]:
    links = _visible_links(tournament_row, user, tournament_repo)
    if not links:
        return []
    known = sorted_deduped_matches(replay_manager)
    return [known[link.match_id] for link in links if link.match_id in known]


def _prediction_is_open(
    status: str, scheduled_at: datetime | None, now: datetime
) -> bool:
    """Predictions close once a match is scored or its scheduled time passes."""
    return status == "ready" and (scheduled_at is None or scheduled_at > now)


@router.get("/api/bracket_predictions")
def get_bracket_predictions(
    user: User | None = Depends(get_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    prediction_repo: BracketPredictionRepo = Depends(get_bracket_prediction_repo),
) -> list[BracketMatchPrediction]:
    """Community prediction tallies per match; withheld before the reveal."""
    tournament = repo.get_active()
    if tournament is None or not query_bracket.is_revealed(
        tournament, allow_preview=False
    ):
        return []

    raw_states = repo.get_match_states(tournament.id)
    result = resolve_from_states(tournament, raw_states)
    tallies = prediction_repo.tally_all(tournament.id)
    my_picks = prediction_repo.get_user_picks(tournament.id, user.id) if user else {}
    now = datetime.now(UTC)

    correct_names_by_match = _resolved_predictions(
        prediction_repo, tournament, result
    ).correct_by_match

    predictions = []
    for m in result.matches:
        if m.player_a is None or m.player_b is None:
            continue
        raw = raw_states.get(m.match_id)
        tally = tallies.get(m.match_id, {})
        predictions.append(
            BracketMatchPrediction(
                match_id=m.match_id,
                tally=tally,
                my_pick=my_picks.get(m.match_id),
                open=_prediction_is_open(
                    m.status, raw.scheduled_at if raw else None, now
                ),
                correct_picks=correct_names_by_match.get(m.match_id)
                if m.status == "completed"
                else None,
            )
        )
    return predictions


class ResolvedPredictions(NamedTuple):
    """Per-match "who called it" name lists, plus the overall leaderboard."""

    correct_by_match: dict[str, list[str]]
    leaderboard: list[BracketPredictionLeaderboardEntry]


def _resolved_predictions(
    prediction_repo: BracketPredictionRepo,
    tournament: BracketTournament,
    result: bracket.BracketResult,
) -> ResolvedPredictions:
    """Per-match correct predictors and the leaderboard, from completed matches."""
    winners = {
        m.match_id: m.winner
        for m in result.matches
        if m.status == "completed" and m.winner is not None
    }
    correct_by_match: dict[str, list[str]] = {}
    tallies: dict[str, dict[str, int]] = {}
    for (
        match_id,
        predicted_winner,
        display_name,
    ) in prediction_repo.all_picks_with_names(tournament.id):
        winner = winners.get(match_id)
        if winner is None:
            continue
        entry = tallies.setdefault(display_name, {"correct": 0, "total": 0})
        entry["total"] += 1
        if predicted_winner == winner:
            entry["correct"] += 1
            correct_by_match.setdefault(match_id, []).append(display_name)

    leaderboard = [
        BracketPredictionLeaderboardEntry(
            user_name=name, correct=counts["correct"], total=counts["total"]
        )
        for name, counts in tallies.items()
    ]
    leaderboard.sort(key=lambda e: (-e.correct, -e.total, e.user_name))
    return ResolvedPredictions(
        correct_by_match=correct_by_match, leaderboard=leaderboard
    )


@router.get("/api/bracket_prediction_leaderboard")
def get_bracket_prediction_leaderboard(
    repo: BracketRepo = Depends(get_bracket_repo),
    prediction_repo: BracketPredictionRepo = Depends(get_bracket_prediction_repo),
) -> list[BracketPredictionLeaderboardEntry]:
    """Who has called the most winners so far, over completed matches."""
    tournament = repo.get_active()
    if tournament is None or not query_bracket.is_revealed(
        tournament, allow_preview=False
    ):
        return []

    raw_states = repo.get_match_states(tournament.id)
    result = resolve_from_states(tournament, raw_states)
    return _resolved_predictions(prediction_repo, tournament, result).leaderboard


@router.post("/api/bracket_predictions/{match_id}")
def set_bracket_prediction(
    match_id: str,
    req: SetMatchPredictionRequest,
    user: User = Depends(require_current_user),
    repo: BracketRepo = Depends(get_bracket_repo),
    prediction_repo: BracketPredictionRepo = Depends(get_bracket_prediction_repo),
) -> BracketMatchPrediction:
    """Set (or clear, with null) the caller's prediction for a match."""
    tournament, raw_states, _result, m = _load_match(repo, match_id)
    if m.player_a is None or m.player_b is None:
        raise HTTPException(
            status_code=400, detail="This match's players aren't determined yet"
        )

    raw = raw_states.get(match_id)
    is_open = _prediction_is_open(
        m.status, raw.scheduled_at if raw else None, datetime.now(UTC)
    )
    if not is_open:
        raise HTTPException(
            status_code=409, detail="Predictions are closed for this match"
        )
    if req.predicted_winner is not None and req.predicted_winner not in (
        m.player_a,
        m.player_b,
    ):
        raise HTTPException(
            status_code=400,
            detail="predicted_winner must be one of this match's players",
        )

    prediction_repo.set_pick(tournament.id, match_id, user.id, req.predicted_winner)
    tally = prediction_repo.tally(tournament.id, match_id)
    return BracketMatchPrediction(
        match_id=match_id,
        tally=tally,
        my_pick=req.predicted_winner,
        open=is_open,
    )
