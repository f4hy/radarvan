"""Game-length distribution: a histogram, already bucketed, and its order statistics."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DurationBucket(BaseModel):
    """Games lasting [start, end) minutes; the last bucket has no end."""

    model_config = ConfigDict(populate_by_name=True)

    start_minutes: float = Field(alias="startMinutes")
    end_minutes: float | None = Field(default=None, alias="endMinutes")
    count: int


class DurationStats(BaseModel):
    """Order statistics for one set of game lengths, all in minutes."""

    model_config = ConfigDict(populate_by_name=True)

    count: int
    total_minutes: float = Field(alias="totalMinutes")
    mean_minutes: float | None = Field(default=None, alias="meanMinutes")
    median_minutes: float | None = Field(default=None, alias="medianMinutes")
    p10_minutes: float | None = Field(default=None, alias="p10Minutes")
    p90_minutes: float | None = Field(default=None, alias="p90Minutes")
    shortest_minutes: float | None = Field(default=None, alias="shortestMinutes")
    longest_minutes: float | None = Field(default=None, alias="longestMinutes")


class DurationDistribution(BaseModel):
    """The histogram and its summary stats, overall and per game format."""

    model_config = ConfigDict(populate_by_name=True)

    bucket_minutes: float = Field(alias="bucketMinutes")
    buckets: list[DurationBucket] = Field(default_factory=list)
    stats: DurationStats
    by_format: dict[str, DurationStats] = Field(default_factory=dict, alias="byFormat")
