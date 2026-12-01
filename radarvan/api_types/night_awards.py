"""Battle-plan awards of the night (see radarvan/night_awards.py)."""

from __future__ import annotations

from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Enemy value killed in enemy bases, in your own base, and in an ally's base.
AwardKind = Literal["bombardment", "hold_the_line", "search_and_destroy"]


class AwardStanding(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    # Build cost of enemy units and structures destroyed in this zone, averaged over games.
    value_per_game: float = Field(alias="valuePerGame")
    # The player's game with the most value destroyed in this zone.
    best_match_id: int = Field(alias="bestMatchId")


class NightAward(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: AwardKind
    # Up to three eligible players over the minimum, best first; empty means unawarded.
    leaders: list[AwardStanding]


class GameNightAwards(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    night: date_type
    awards: list[NightAward]
