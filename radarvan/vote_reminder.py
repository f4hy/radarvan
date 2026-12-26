"""The announcement nudging players to refresh their map votes."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Final

from .announcements import Announcement
from .push import PushMessage
from .repositories.votes import LastVote
from .seo import SITE_URL

REMINDER_WEEKDAYS: Final = frozenset({2, 5})  # Wednesday, Saturday
TAG_AFTER: Final = timedelta(days=90)


def is_reminder_day(day: date) -> bool:
    return day.weekday() in REMINDER_WEEKDAYS


def _line(last: LastVote, now: datetime) -> str:
    if last.voted_at is None:
        return f"- **{last.player_name}**: no votes set"
    # Discord renders these as a date and "3 months ago", in the reader's timezone.
    stamp = int(last.voted_at.timestamp())
    tag = f" <@{last.discord_id}>" if now - last.voted_at > TAG_AFTER else ""
    return f"- **{last.player_name}**{tag}: <t:{stamp}:D> (<t:{stamp}:R>)"


_PUSH: Final = PushMessage(
    title="🗺️ Are your map votes up to date?",
    body="Tap to check your votes and vetoes.",
    path="/map-voting",
)


def reminder(last_votes: list[LastVote], now: datetime) -> Announcement:
    return Announcement(discord=_discord_message(last_votes, now), push=_PUSH)


def _discord_message(last_votes: list[LastVote], now: datetime) -> str:
    """Stalest first, no votes at the top; votes older than TAG_AFTER ping the player."""
    ordered = sorted(
        last_votes,
        key=lambda v: (v.voted_at.timestamp() if v.voted_at else 0.0, v.player_name),
    )
    return "\n".join(
        [
            "🗺️ **Are your map votes up to date?**",
            f"Set them at <{SITE_URL}/map-voting>",
            "",
            "Last map vote or veto:",
            *(_line(last, now) for last in ordered),
        ]
    )
