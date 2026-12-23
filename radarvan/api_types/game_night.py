"""The game-night recap: deterministic, except `ai_summary`."""
# `ai_summary` is a billed LLM call made by the nightly job, never to serve a request.

from __future__ import annotations

from datetime import date as date_type, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GameNightPlayerLine(BaseModel):
    """One player's night, over decided competitive games only."""

    model_config = ConfigDict(populate_by_name=True)

    player: str
    wins: int
    losses: int
    games: int
    # Generals dealt over the night, most-played first.
    generals: list[str] = Field(default_factory=list)
    # Longest run of wins within the night, in the order the games were played.
    best_streak: int = Field(default=0, alias="bestStreak")
    # Best single-game APM of the night, when APM could be derived.
    best_apm: float | None = Field(default=None, alias="bestApm")


class GameNightHighlight(BaseModel):
    """One notable thing that happened; the UI maps the `kind` slug to an icon."""

    model_config = ConfigDict(populate_by_name=True)

    kind: str
    title: str
    detail: str
    match_id: int | None = Field(default=None, alias="matchId")
    # Winner's win-prob sparkline, for the "momentum" and "match_of_the_night" highlights.
    points: list[float] | None = Field(default=None)
    # The stored LLM blurb for this highlight's match, on "match_of_the_night" only.
    blurb: str | None = None


class GameNightRecap(BaseModel):
    """Everything the recap page shows for one night."""

    # `match_count` is every match; `counted_matches` is the decided competitive subset.

    model_config = ConfigDict(populate_by_name=True)

    date: date_type
    match_count: int = Field(alias="matchCount")
    counted_matches: int = Field(alias="countedMatches")
    total_minutes: float = Field(alias="totalMinutes")
    median_minutes: float | None = Field(default=None, alias="medianMinutes")
    # First game's start to last game's end. Null when nothing was played.
    started_at: datetime | None = Field(default=None, alias="startedAt")
    ended_at: datetime | None = Field(default=None, alias="endedAt")
    # {"2v2": 6, "3v3": 2}, over every match of the night.
    formats: dict[str, int] = Field(default_factory=dict)
    # {map name: games played}, most-played first.
    maps: dict[str, int] = Field(default_factory=dict)
    players: list[GameNightPlayerLine] = Field(default_factory=list)
    highlights: list[GameNightHighlight] = Field(default_factory=list)
    # Null until the nightly job writes it.
    ai_summary: str | None = Field(default=None, alias="aiSummary")
    ai_summary_provider: str | None = Field(default=None, alias="aiSummaryProvider")
    ai_summary_computed_at: datetime | None = Field(
        default=None, alias="aiSummaryComputedAt"
    )


class GameNightSummaryStatus(BaseModel):
    """Whether a night's LLM summary exists, without its text."""

    model_config = ConfigDict(populate_by_name=True)

    date: date_type
    has_summary: bool = Field(alias="hasSummary")
    provider: str | None = None
    computed_at: datetime | None = Field(default=None, alias="computedAt")


class MatchBlurbRun(BaseModel):
    """What one night's match-blurb run picked and queued for generation."""

    model_config = ConfigDict(populate_by_name=True)

    date: date_type
    # The night's most interesting matches, best first - what the run may blurb.
    picked: list[int]
    # The subset queued for a billed call; the rest already had a blurb.
    queued: list[int]


class MatchBlurbBackfillNight(BaseModel):
    """What the blurb backfill plans for one night: its picks, what it queued, what is left."""

    model_config = ConfigDict(populate_by_name=True)

    date: date_type
    picked: int
    queued: int
    # Picks left without a blurb once the queued ones are written.
    pending: int


class MatchBlurbBackfill(BaseModel):
    """The plan of a blurb backfill; queued calls run after the response."""

    model_config = ConfigDict(populate_by_name=True)

    days: int
    # Billed calls queued by this run.
    queued: int
    pending: int
    nights: list[MatchBlurbBackfillNight] = Field(default_factory=list)


# queued: a billed call will be made. already_summarized: never overwritten.
# too_few_games: below the floor. not_attempted: max_to_update was used up.
GameNightBackfillOutcome = Literal[
    "queued",
    "already_summarized",
    "too_few_games",
    "not_attempted",
]


class GameNightBackfillNight(BaseModel):
    """What the backfill did about one night; skipped nights get a row too."""

    model_config = ConfigDict(populate_by_name=True)

    date: date_type
    # Games played that night (all of them, matching GameNightRecap.matchCount).
    matches: int
    outcome: GameNightBackfillOutcome


class GameNightBackfill(BaseModel):
    """The plan of a recap backfill; queued nights run after the response."""

    model_config = ConfigDict(populate_by_name=True)

    days: int
    # Nights queued for a billed call by this run.
    queued: int
    # Eligible nights left unqueued because the budget ran out. Re-run to pick them up.
    remaining: int
    nights: list[GameNightBackfillNight] = Field(default_factory=list)
