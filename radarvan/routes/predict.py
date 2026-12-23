"""Match-outcome prediction endpoints (ONNX model)."""

import statistics
import time
from typing import NamedTuple

import structlog
from fastapi import APIRouter, Depends, HTTPException

from .. import ml_inference, winprob_inference
from ..api_types import (
    FactionMatchupOption,
    FactionMatchupPrediction,
    FactionMatrix,
    FactionMatrixCell,
    General,
    MatchPrediction,
    PlayerName,
    PredictRequest,
    WinProbOverTime,
)
from ..cache import details_from_id, sorted_deduped_matches
from ..db_utils import ReplayManager
from ..dependencies import get_replay_manager
from ..derived import MODEL, derived

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["predict"])

# Recognised generals only (skip UNRECOGNIZED = -1), mirroring ml/features.py's
# closed vocab so every value here is one the model actually has an embedding for.
_RECOGNIZED_GENERALS = [g for g in General if g.value >= 0]

# No real map has this name, so map_idx()/map_feature_vector() both fall through
# to their UNK/train-mean fallback (see ml/features.py) - a legitimate "we don't
# know the map yet" input, not a degenerate one.
_UNKNOWN_MAP_PLACEHOLDER = "Unknown Map"

# Names in neither the aliases nor the training vocab, so the model sees unknown players
# and the result is faction vs faction.
_UNKNOWN_PLAYER_A = "Unknown Player A"
_UNKNOWN_PLAYER_B = "Unknown Player B"


class PercentileStats(NamedTuple):
    """Ensemble summary for one matchup cell."""

    mean: float
    std: float
    significant: bool


def _percentile_stats(vals: list[float]) -> PercentileStats:
    """Mean, std, and whether the 90% interval across the ensemble excludes 0.5."""
    # Percentiles, not mean and std: the distributions are visibly not normal.
    vals = sorted(vals)
    n = len(vals)
    mean = statistics.mean(vals)
    std = statistics.stdev(vals) if n > 1 else 0.0
    lo = vals[max(0, int(n * 0.05))]
    hi = vals[min(n - 1, int(n * 0.95))]
    return PercentileStats(mean=mean, std=std, significant=(lo > 0.5 or hi < 0.5))


# The grid takes ~1.3s and the bracket popup asks for it on every open. It depends on
# MODEL, not CORPUS, so new games must not evict it.
class GridCell(NamedTuple):
    """One (general1, general2) cell of the 12x12 matchup grid."""

    general1: General
    general2: General
    prob_player1_wins: float
    std: float
    significant: bool
    ensemble_size: int


@derived(on=MODEL, maxsize=256)
def _faction_grid(map_name: str, player1: str, player2: str) -> list[GridCell]:
    """The odds for every general-vs-general combination, one ensemble run each."""
    # Read-only: callers get the shared cached list.
    results: list[GridCell] = []
    for gen1 in _RECOGNIZED_GENERALS:
        for gen2 in _RECOGNIZED_GENERALS:
            probs = ml_inference.predict_features_raw(
                map_name, [(player1, gen1, 1), (player2, gen2, 2)]
            )
            stats = _percentile_stats(probs)
            results.append(
                GridCell(
                    general1=gen1,
                    general2=gen2,
                    prob_player1_wins=stats.mean,
                    std=stats.std,
                    significant=stats.significant,
                    ensemble_size=len(probs),
                )
            )
    return results


def _require_model() -> None:
    if not ml_inference.model_available():
        raise HTTPException(
            status_code=503,
            detail="prediction model is not available on this server",
        )


@router.get("/api/predict/match/{match_id}")
def predict_match(
    match_id: int,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchPrediction:
    """Predict the winner of an existing match by id."""
    _require_model()
    match = sorted_deduped_matches(replay_manager).get(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"match {match_id} not found")
    try:
        return ml_inference.predict_match_info(match)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/api/predict/over_time/{match_id}")
def predict_over_time(
    match_id: int,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> WinProbOverTime:
    """P(team A wins) per 30-second window, served from the cached MatchDetails."""
    if not winprob_inference.model_available():
        raise HTTPException(
            status_code=503,
            detail="win-probability model is not available on this server",
        )
    details = details_from_id(match_id, replay_manager)
    if details is None:
        raise HTTPException(status_code=404, detail=f"match {match_id} not found")
    result = details.win_prob_over_time
    if result is None:
        raise HTTPException(
            status_code=422,
            detail="match is not a usable game of two even teams (cannot predict over time)",
        )
    return result


@router.post("/api/predict")
def predict_from_features(
    request: PredictRequest,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> MatchPrediction:
    """Predict the winner from raw features: map, players, teams, generals."""
    _require_model()
    # Resolve the map name to its canonical stored form so it matches the vocab.
    map_name = replay_manager.resolve_map_name(request.map_name) or request.map_name
    features = [(p.name, p.general, p.team) for p in request.players]
    try:
        return ml_inference.predict_features(map_name, features)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/api/predict/faction_matchup")
def predict_faction_matchup(
    player1: PlayerName,
    player2: PlayerName,
    map_name: str | None = None,
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> FactionMatchupPrediction:
    """Every general-vs-general draw for a 1v1, with player1's odds."""
    # Without `map_name` the model treats the map as unknown.
    _require_model()
    resolved_map = (
        (replay_manager.resolve_map_name(map_name) or map_name)
        if map_name
        else _UNKNOWN_MAP_PLACEHOLDER
    )
    start = time.monotonic()
    grid = _faction_grid(resolved_map, player1, player2)
    options = [
        FactionMatchupOption(
            player1_general=cell.general1,
            player2_general=cell.general2,
            prob_player1_wins=cell.prob_player1_wins,
            prob_player1_wins_std=cell.std,
        )
        for cell in grid
    ]
    options.sort(key=lambda o: o.prob_player1_wins, reverse=True)
    compute_ms = (time.monotonic() - start) * 1000
    ensemble_size = grid[0].ensemble_size if grid else 1
    logger.info(
        "faction matchup grid computed",
        player1=player1,
        player2=player2,
        map_name=resolved_map,
        n_options=len(options),
        ensemble_size=ensemble_size,
        compute_ms=round(compute_ms, 1),
    )
    return FactionMatchupPrediction(
        player1=player1,
        player2=player2,
        map_name=resolved_map,
        options=options,
        ensemble_size=ensemble_size,
        compute_ms=compute_ms,
    )


@router.get("/api/predict/faction_matrix")
def predict_faction_matrix() -> FactionMatrix:
    """The general-vs-general grid with players and map unknown to the model."""
    _require_model()
    start = time.monotonic()
    grid = _faction_grid(_UNKNOWN_MAP_PLACEHOLDER, _UNKNOWN_PLAYER_A, _UNKNOWN_PLAYER_B)
    cells = [
        FactionMatrixCell(
            general_a=cell.general1,
            general_b=cell.general2,
            prob_a_wins=cell.prob_player1_wins,
            prob_a_wins_std=cell.std,
            significant=cell.significant,
        )
        for cell in grid
    ]
    probs = sorted(c.prob_a_wins for c in cells)
    mid = len(probs) // 2
    median = (probs[mid - 1] + probs[mid]) / 2 if len(probs) % 2 == 0 else probs[mid]
    compute_ms = (time.monotonic() - start) * 1000
    ensemble_size = grid[0].ensemble_size if grid else 1
    logger.info(
        "faction matrix computed",
        n_cells=len(cells),
        n_significant=sum(1 for c in cells if c.significant),
        median_prob_a_wins=round(median, 4),
        ensemble_size=ensemble_size,
        compute_ms=round(compute_ms, 1),
    )
    return FactionMatrix(
        map_name=_UNKNOWN_MAP_PLACEHOLDER,
        median_prob_a_wins=median,
        cells=cells,
        ensemble_size=ensemble_size,
        compute_ms=compute_ms,
    )
