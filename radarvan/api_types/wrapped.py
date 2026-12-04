"""A player's year in review: story cards precomputed by tools/build_wrapped.py."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from .common import General


class WrappedRow(BaseModel):
    label: str
    value: str
    # Bar length relative to the card's largest row; None draws no bar.
    share: float | None = None


class WrappedGuess(BaseModel):
    question: str
    options: list[str]
    answer: str


class WrappedCard(BaseModel):
    """One screen of the story. Only `id`, `eyebrow` and `headline` are always shown."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    eyebrow: str
    headline: str
    caption: str = ""
    rows: list[WrappedRow] = Field(default_factory=list)
    general: General | None = None
    map_name: str | None = Field(default=None, alias="mapName")
    # Asked before the headline is revealed.
    guess: WrappedGuess | None = None


class PlayerWrapped(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    player: str
    year: int
    # Night of the last game counted.
    through: date
    commander_type: str = Field(alias="commanderType")
    cards: list[WrappedCard]
    # The summary image's lines.
    highlights: list[WrappedRow]


class WrappedStatus(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    year: int
    players: list[str]
    # When players may open each other's; until then only their own.
    opens_at: datetime = Field(alias="opensAt")
    # Whether this viewer may open them now.
    can_open_others: bool = Field(alias="canOpenOthers")
