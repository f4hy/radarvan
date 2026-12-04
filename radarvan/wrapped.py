"""Serves the committed Wrapped files and decides who may open them."""

from datetime import UTC, datetime
from pathlib import Path

from .api_types import PlayerWrapped

YEAR = 2026
# Midnight US Eastern on Christmas Day.
OPENS_AT = datetime(2026, 12, 25, 5, tzinfo=UTC)

DATA_DIR = Path(__file__).parent / "wrapped_data" / str(YEAR)


def players() -> list[str]:
    return sorted(p.stem for p in DATA_DIR.glob("*.json"))


def load(player: str) -> PlayerWrapped | None:
    # Membership first: `player` comes from the URL and must not become a path.
    if player not in players():
        return None
    return PlayerWrapped.model_validate_json((DATA_DIR / f"{player}.json").read_text())


def may_open(player: str, viewer: str | None, now: datetime) -> bool:
    return now >= OPENS_AT or player == viewer
