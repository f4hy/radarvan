"""The deterministic per-match story, projected from `MatchDetails` with no LLM."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from .common import Minute


class NarrativeBeat(BaseModel):
    """One sentence of the story, optionally pinned to a minute."""

    # The UI maps `kind` to an icon; an unknown kind must still render as a plain
    # bullet.

    model_config = ConfigDict(populate_by_name=True)

    kind: str
    text: str
    at_minute: Minute | None = Field(default=None, alias="atMinute")
    # The canonical player this beat is about, when it is about one player.
    # Lets the UI tint the row with that player's colour.
    player_name: str | None = Field(default=None, alias="playerName")


class MatchNarrative(BaseModel):
    """A match retold as ordered beats; empty when it has no parsed details yet."""

    model_config = ConfigDict(populate_by_name=True)

    match_id: int = Field(alias="matchId")
    headline: str
    beats: list[NarrativeBeat] = Field(default_factory=list)
    # When the game started (UTC). Carried because a "game night" is a date
    # key, not a session: an evening can be two disjoint sittings, and only the
    # clock times show that.
    started_at: datetime | None = Field(default=None, alias="startedAt")
    # Needed beside `started_at`: the break between games runs from the first one's end.
    duration_minutes: Minute = Field(default=0.0, alias="durationMinutes")
    # "slug" or "slug - Round Name", null for a casual game. A tournament link is the
    # only sign a game was played to win.
    tournament: str | None = None
    # The stored LLM caption for this match, or null (most matches have none).
    blurb: str | None = None
