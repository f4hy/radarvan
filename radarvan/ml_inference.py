"""Serve win predictions from the ONNX ensemble, without torch."""
# Encodes with `ml.features`, as training does. Reports the mean and spread over all
# replicates, because one model's estimate isn't trustworthy on so few matches.

from __future__ import annotations

import os
import statistics
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
import structlog

from ml.features import (
    EncodedMatch,
    EncodedPlayer,
    Vocab,
    encode_match,
    resolved_real_players,
)

from . import game_composition
from .api_types import General, MatchInfo, MatchPrediction, Player, Team
from .notify import notify

logger = structlog.get_logger(__name__)

ENSEMBLE_DIR = Path(os.getenv("ML_ENSEMBLE_DIR", "ml_ensemble"))

# Must match ml.export.INPUT_NAMES (order is the ONNX graph input order).
_TEAM_A = ["a_player", "a_general", "a_faction", "a_start", "a_mask"]
_TEAM_B = ["b_player", "b_general", "b_faction", "b_start", "b_mask"]


class ModelUnavailable(RuntimeError):
    """Raised when the ONNX ensemble / vocab files are missing."""


def cpu_session(path: Path) -> ort.InferenceSession:
    """A single-threaded CPU session."""
    # The default starts a thread pool per session, for models too small to need one.
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _ensemble_sessions() -> list[ort.InferenceSession]:
    paths = sorted(ENSEMBLE_DIR.glob("model-*.onnx"))
    if not paths:
        raise ModelUnavailable(f"no ensemble models found under {ENSEMBLE_DIR}")
    return [cpu_session(p) for p in paths]


@lru_cache(maxsize=1)
def _input_names() -> frozenset[str]:
    return frozenset(i.name for i in _ensemble_sessions()[0].get_inputs())


@lru_cache(maxsize=1)
def _vocab() -> Vocab:
    vocab_path = ENSEMBLE_DIR / "vocab.json"
    if not vocab_path.exists():
        raise ModelUnavailable(f"ensemble vocab not found at {vocab_path}")
    return Vocab.load(vocab_path)


def model_available() -> bool:
    return (ENSEMBLE_DIR / "vocab.json").exists() and any(
        ENSEMBLE_DIR.glob("model-*.onnx")
    )


def _feed(enc: EncodedMatch) -> dict[str, np.ndarray]:
    """Pad both teams to equal length and build the ONNX input dict (numpy)."""
    max_t = max(len(enc.team_a), len(enc.team_b))

    def team_arrays(team: list[EncodedPlayer]) -> dict[str, np.ndarray]:
        ids = {
            k: np.zeros((1, max_t), dtype=np.int64)
            for k in ("player", "general", "faction", "start")
        }
        mask = np.zeros((1, max_t), dtype=np.float32)
        for j, p in enumerate(team):
            ids["player"][0, j] = p.player
            ids["general"][0, j] = p.general
            ids["faction"][0, j] = p.faction
            ids["start"][0, j] = p.start_pos
            mask[0, j] = 1.0
        return {**ids, "mask": mask}

    a = team_arrays(enc.team_a)
    b = team_arrays(enc.team_b)
    feed = {
        "a_player": a["player"],
        "a_general": a["general"],
        "a_faction": a["faction"],
        "a_start": a["start"],
        "a_mask": a["mask"],
        "b_player": b["player"],
        "b_general": b["general"],
        "b_faction": b["faction"],
        "b_start": b["start"],
        "b_mask": b["mask"],
        "fmt": np.array([enc.fmt], dtype=np.int64),
    }
    # The map input is a feature vector or a name index, depending on the model.
    if "map_feat" in _input_names():
        feed["map_feat"] = np.array([enc.map_feat], dtype=np.float32)
    else:
        feed["map"] = np.array([enc.map], dtype=np.int64)
    return feed


def _ensemble_probs(feed: dict[str, np.ndarray]) -> list[float]:
    """P(team A wins) from every replicate in the ensemble, same feed each time."""
    return [
        float(sess.run(["prob_team_a"], feed)[0][0]) for sess in _ensemble_sessions()
    ]


def predict_features_raw(
    map_name: str, players: list[tuple[str, General, int]]
) -> list[float]:
    """Raw P(team A wins), one value per ensemble model."""
    # For percentile intervals: the spread is visibly not normal.
    vocab = _vocab()
    built = [
        Player(name=name, general=general, team=team, color="")
        for name, general, team in players
    ]
    match = build_match_info(map_name, built)
    enc = encode_match(match, vocab)
    if enc is None:
        raise ValueError("match is not a usable 2-team game (cannot predict)")
    return _ensemble_probs(_feed(enc))


def predict_match_info(match: MatchInfo) -> MatchPrediction:
    """Predict the winner of a two-team match. ValueError if not encodable."""
    vocab = _vocab()
    enc = encode_match(match, vocab)
    if enc is None:
        raise ValueError("match is not a usable 2-team game (cannot predict)")

    probs = _ensemble_probs(_feed(enc))
    prob_a = statistics.mean(probs)
    prob_a_std = statistics.stdev(probs) if len(probs) > 1 else 0.0

    # Re-derive teams from the MatchInfo for the response. encode_match uses the
    # same canonical ordering (team A == lower team id), so these align.
    teams: dict[int, list[tuple[str, bool]]] = {}
    for name, p in resolved_real_players(match):
        teams.setdefault(p.team, []).append((name, vocab.player_idx(name) != 0))
    a_id, b_id = sorted(teams)
    unknown = [n for t in teams.values() for n, known in t if not known]
    favored, fav_prob = (a_id, prob_a) if prob_a >= 0.5 else (b_id, 1.0 - prob_a)

    return MatchPrediction(
        match_id=match.id or None,
        map_name=match.map,
        team_a=a_id,
        team_b=b_id,
        team_a_players=[n for n, _ in teams[a_id]],
        team_b_players=[n for n, _ in teams[b_id]],
        prob_team_a_wins=prob_a,
        prob_team_a_wins_std=prob_a_std,
        ensemble_size=len(probs),
        favored_team=favored,
        favored_win_prob=fav_prob,
        unknown_players=unknown,
    )


def build_match_info(map_name: str, players: list[Player]) -> MatchInfo:
    """A minimal MatchInfo from raw features; its winner is a placeholder."""
    roster = game_composition.MatchRoster.from_players(players)
    team_ids = sorted({s.team for s in roster.participants})
    if len(team_ids) != 2:
        raise ValueError("prediction requires exactly two teams")
    composition = roster.composition()
    now = datetime.now(UTC)
    return MatchInfo(
        id=0,
        timestamp=now,
        date=now.date(),
        map=map_name,
        winning_team=Team(team_ids[0]),
        players=players,
        duration_minutes=0.0,
        filename="",
        composition=composition,
    )


def _notify_prediction(
    pred: MatchPrediction, actual: str | None, *, expect_actual: bool
) -> None:
    """Notify a prediction; `expect_actual` marks a match that was really played."""
    predicted = "A" if pred.favored_team == pred.team_a else "B"
    team_a = ", ".join(pred.team_a_players)
    team_b = ", ".join(pred.team_b_players)
    header = (
        f"🔮 Prediction for match {pred.match_id}"
        if pred.match_id is not None
        else "🔮 Hypothetical matchup prediction"
    )
    lines = [
        f"{header} on {pred.map_name}",
        f"Team A ({team_a}) vs Team B ({team_b})",
        f"Predicted: Team {predicted} favored ({pred.favored_win_prob:.0%}; "
        f"P(A wins)={pred.prob_team_a_wins:.0%})",
    ]
    if actual is not None:
        mark = "✅ correct" if actual == predicted else "❌ upset"
        lines.append(f"Actual: Team {actual} won - {mark}")
    elif expect_actual:
        lines.append("Actual: no decisive winner recorded")
    if pred.unknown_players:
        lines.append(f"(unknown to model: {', '.join(pred.unknown_players)})")
    notify("\n".join(lines))


def predict_and_notify(match: MatchInfo) -> None:
    """Predict a new match and notify predicted vs actual. Never raises."""
    try:
        if not model_available():
            return
        pred = predict_match_info(match)
        winner = int(match.winning_team)
        actual = (
            "A" if winner == pred.team_a else "B" if winner == pred.team_b else None
        )
        _notify_prediction(pred, actual, expect_actual=True)
    except Exception as e:
        logger.info(
            "prediction notify skipped",
            match_id=getattr(match, "id", None),
            error=repr(e),
        )


def predict_and_notify_features(
    map_name: str, players: list[tuple[str, General, int]]
) -> MatchPrediction | None:
    """Predict a hypothetical matchup and notify; None on any failure."""
    try:
        if not model_available():
            return None
        pred = predict_features(map_name, players)
        _notify_prediction(pred, actual=None, expect_actual=False)
        return pred
    except Exception as e:
        logger.info("prediction notify skipped", error=repr(e))
        return None


def predict_features(
    map_name: str, players: list[tuple[str, General, int]]
) -> MatchPrediction:
    """Predict from raw features: (resolved_name, general, team_id) per player."""
    built = [
        Player(name=name, general=general, team=team, color="")
        for name, general, team in players
    ]
    return predict_match_info(build_match_info(map_name, built))
