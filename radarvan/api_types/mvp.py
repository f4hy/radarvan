"""MVP of the night: an admin-only experiment (see radarvan/mvp.py)."""

from __future__ import annotations

from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NoMvpReason = Literal[
    "insufficient_data", "no_eligible_player", "tie", "below_threshold", "unstable"
]


class MvpThresholds(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    min_games: int = Field(alias="minGames")
    min_prior_games: int = Field(alias="minPriorGames")
    min_prior_nights: int = Field(alias="minPriorNights")
    min_score: float = Field(alias="minScore")
    min_drop_one_agreement: float = Field(alias="minDropOneAgreement")
    damage_weight: float = Field(alias="damageWeight")


class MvpGame(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    match_id: int = Field(alias="matchId")
    won: bool
    # Contribution share in 3v3-equivalent percentage points; None when the game is unscored.
    actual_share: float | None = Field(default=None, alias="actualShare")
    expected_share: float | None = Field(default=None, alias="expectedShare")


class MvpCandidate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    games: int
    wins: int
    losses: int
    scored_games: int = Field(alias="scoredGames")
    prior_games: int = Field(alias="priorGames")
    prior_nights: int = Field(alias="priorNights")
    actual_share: float | None = Field(default=None, alias="actualShare")
    expected_share: float | None = Field(default=None, alias="expectedShare")
    score: float
    eligible: bool
    ineligible_reason: str | None = Field(default=None, alias="ineligibleReason")
    # Share of one-game-dropped reruns this player still tops: ranking stability, not certainty.
    drop_one_agreement: float | None = Field(default=None, alias="dropOneAgreement")
    per_game: list[MvpGame] = Field(alias="perGame")


class NightMvp(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    night: date_type
    counted_games: int = Field(alias="countedGames")
    scored_games: int = Field(alias="scoredGames")
    mvp: str | None = None
    no_mvp_reason: NoMvpReason | None = Field(default=None, alias="noMvpReason")
    candidates: list[MvpCandidate]
    thresholds: MvpThresholds
