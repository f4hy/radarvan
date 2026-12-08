"""Tournament reports."""

from __future__ import annotations

from pydantic import BaseModel, Field, ConfigDict
from datetime import date
from .common import WinLoss
from .matches import MatchInfo


class Tournament(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    start_date: date
    end_date: date
    teams: list[tuple[str, ...]]
    total_games_played_per_team: int


class MatchupResult(BaseModel):
    tournament_name: str
    matches: list[MatchInfo]
    outcome: dict[tuple[str, ...], WinLoss]
    override: str | None = None


class Matchup(BaseModel):
    team1: tuple[str, ...]
    team2: tuple[str, ...]
    played: bool


class TournamentResult(BaseModel):
    tournament: Tournament
    matchups: list[MatchupResult]

    records: dict[tuple[str, ...], WinLoss]
    complete: bool


class Statistic(BaseModel):
    model_config = ConfigDict(frozen=True)

    stat_name: str
    date_computed: date
    value: float | str | None = None
    player: str | None = None
    match_id: int | None = None


class TournamentInfo(BaseModel):
    """A tournament in the registry, with how many games are linked to it."""

    model_config = ConfigDict(populate_by_name=True)

    slug: str
    name: str
    format: str
    status: str
    start_date: date | None = Field(default=None, alias="startDate")
    end_date: date | None = Field(default=None, alias="endDate")
    game_count: int = Field(default=0, alias="gameCount")


class TournamentReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    stats: list[Statistic]
