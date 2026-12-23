"""ML match-outcome prediction."""

from __future__ import annotations

from pydantic import BaseModel, Field
from .common import General, PlayerName


# --- ML match-outcome prediction -------------------------------------------


class PredictPlayer(BaseModel):
    # PlayerName resolves aliases, so the model sees the names it was trained on.
    name: PlayerName
    general: General
    team: int  # 1-based team id; players with the same id are on the same team


class PredictRequest(BaseModel):
    map_name: str
    players: list[PredictPlayer]


class MatchPrediction(BaseModel):
    """Win prediction from the ONNX ensemble; team A is the lower team id."""

    # `prob_team_a_wins_std` is how much the replicates disagree: a large one means
    # don't trust the mean.

    match_id: int | None = None
    map_name: str
    team_a: int
    team_b: int
    team_a_players: list[str]
    team_b_players: list[str]
    prob_team_a_wins: float
    prob_team_a_wins_std: float = 0.0
    ensemble_size: int = 1
    favored_team: int
    favored_win_prob: float
    # Players not in the model's training vocab - their contribution falls back
    # to UNK, so the prediction for them is weak. Surfaced so callers can judge.
    unknown_players: list[str] = Field(default_factory=list)


class FactionMatchupOption(BaseModel):
    """One draw of generals and its odds; `_std` is spread across the ensemble."""

    player1_general: General
    player2_general: General
    prob_player1_wins: float
    prob_player1_wins_std: float = 0.0


class FactionMatchupPrediction(BaseModel):
    """Every general-vs-general draw for two players, best for player1 first."""

    player1: str
    player2: str
    map_name: str
    options: list[FactionMatchupOption]
    ensemble_size: int = 1
    compute_ms: float


class FactionMatrixCell(BaseModel):
    """One general-vs-general cell of the player-agnostic matrix."""

    # `significant`: the ensemble's ~90% interval excludes 0.5.

    general_a: General
    general_b: General
    prob_a_wins: float
    prob_a_wins_std: float = 0.0
    significant: bool = False


class FactionMatrix(BaseModel):
    """The general-vs-general grid with players and map unknown to the model."""

    # Judge cells against `median_prob_a_wins`, not as absolute odds.

    map_name: str
    median_prob_a_wins: float
    cells: list[FactionMatrixCell]
    ensemble_size: int = 1
    compute_ms: float


class WinProbPoint(BaseModel):
    at_minute: float
    prob_team_a: float


class WinProbOverTime(BaseModel):
    """P(team A wins) over one match; team A is the lower team id."""

    match_id: int
    team_a_players: list[str]
    team_b_players: list[str]
    actual_winner: str | None = None  # "team_a" | "team_b" | None
    points: list[WinProbPoint]
