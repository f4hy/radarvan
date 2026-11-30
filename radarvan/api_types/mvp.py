"""MVP of the night: an admin-only experiment (see radarvan/mvp.py)."""

from __future__ import annotations

from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NoMvpReason = Literal[
    "insufficient_data", "no_eligible_player", "tie", "below_threshold", "unstable"
]


class MvpSettings(BaseModel):
    """Every tunable of the MVP rule; the defaults are the live rule."""

    # Required in the response schema even though a request may omit them.
    model_config = ConfigDict(
        populate_by_name=True, json_schema_serialization_defaults_required=True
    )

    min_games: int = Field(default=3, ge=1, le=20, alias="minGames")
    # Share of the night's counted games a player must also have played.
    min_night_fraction: float = Field(default=0.5, ge=0, le=1, alias="minNightFraction")
    min_prior_games: int = Field(default=10, ge=0, le=500, alias="minPriorGames")
    min_prior_nights: int = Field(default=3, ge=0, le=100, alias="minPriorNights")
    min_score: float = Field(default=3.0, ge=-50, le=50, alias="minScore")
    min_drop_one_agreement: float = Field(
        default=0.70, ge=0, le=1, alias="minDropOneAgreement"
    )
    # Relative weights of a player's contribution, normalized to sum to 1.
    damage_weight: float = Field(default=0.65, ge=0, le=1, alias="damageWeight")
    income_weight: float = Field(default=0.25, ge=0, le=1, alias="incomeWeight")
    loss_weight: float = Field(default=0.10, ge=0, le=1, alias="lossWeight")
    # Pseudo-games of zero excess blended into a night score, so two games can't win on luck.
    shrink_games: float = Field(default=3.0, ge=0, le=20, alias="shrinkGames")
    # Ridge penalties of the expectation model; changing either refits it (~2s).
    player_penalty: float = Field(default=2.0, gt=0, le=1000, alias="playerPenalty")
    context_penalty: float = Field(default=10.0, gt=0, le=1000, alias="contextPenalty")


class MvpListQuery(MvpSettings):
    nights: int = Field(default=30, ge=1, le=1000)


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
    settings: MvpSettings


class GameNightMvp(BaseModel):
    """The public Game Night view of a night's MVP, always under the default rule.

    Deliberately no shares or scores: the page shows the name and record only.
    """

    model_config = ConfigDict(
        populate_by_name=True, json_schema_serialization_defaults_required=True
    )

    night: date_type
    mvp: str | None = None
    no_mvp_reason: NoMvpReason | None = Field(default=None, alias="noMvpReason")
    # The MVP's team games that night; all None when there is no MVP.
    wins: int | None = None
    losses: int | None = None
    # The MVP's game furthest above expectation.
    best_match_id: int | None = Field(default=None, alias="bestMatchId")
