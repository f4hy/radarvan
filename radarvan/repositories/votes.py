"""Map votes and vetoes; the per-player-count limits are enforced here."""

from datetime import UTC, datetime
from typing import NamedTuple

from sqlalchemy import func, select

from ..db import MapVote, User

from .base import BaseRepo

VOTE_LIMIT = 10
VETO_LIMIT = 4
_CHOICES = ("vote", "veto")


class VoteLimitExceeded(Exception):
    """Raised when a user tries to exceed their vote/veto allowance."""

    def __init__(self, choice: str, limit: int):
        self.choice = choice
        self.limit = limit
        super().__init__(f"You can {choice} at most {limit} maps for this player count")


class LastVote(NamedTuple):
    player_name: str
    discord_id: str
    voted_at: datetime | None


class MapVoteRepo(BaseRepo):
    """Operations on per-player-count map votes/vetoes."""

    def get_choices(self, user_id: int, player_count: int) -> dict[str, str]:
        """Return {map_name: choice} for this user and player count."""
        rows = self.session.scalars(
            select(MapVote).where(
                MapVote.user_id == user_id,
                MapVote.player_count == player_count,
            )
        ).all()
        return {row.map_name: row.choice for row in rows}

    def tally(
        self, player_count: int, user_ids: list[int] | None = None
    ) -> dict[str, tuple[int, int]]:
        """{map_name: (votes, vetoes)} for a player count."""
        # `user_ids` limits it to those users; an empty list gives an empty tally.
        stmt = (
            select(MapVote.map_name, MapVote.choice, func.count())
            .where(MapVote.player_count == player_count)
            .group_by(MapVote.map_name, MapVote.choice)
        )
        if user_ids is not None:
            stmt = stmt.where(MapVote.user_id.in_(user_ids))
        rows = self.session.execute(stmt).all()
        result: dict[str, tuple[int, int]] = {}
        for map_name, choice, count in rows:
            votes, vetoes = result.get(map_name, (0, 0))
            result[map_name] = (count, vetoes) if choice == "vote" else (votes, count)
        return result

    def last_votes(self) -> list[LastVote]:
        """When each claimed player last cast a vote or veto they still hold."""
        rows = self.session.execute(
            select(User.player_name, User.discord_id, func.max(MapVote.created_at))
            .outerjoin(MapVote, MapVote.user_id == User.id)
            .where(User.player_name.is_not(None))
            .group_by(User.id)
            .order_by(User.player_name)
        ).all()
        return [
            LastVote(name, discord_id, voted_at)
            for name, discord_id, voted_at in rows
            if name
        ]

    def _count(self, user_id: int, player_count: int, choice: str) -> int:
        return (
            self.session.scalar(
                select(func.count())
                .select_from(MapVote)
                .where(
                    MapVote.user_id == user_id,
                    MapVote.player_count == player_count,
                    MapVote.choice == choice,
                )
            )
            or 0
        )

    def set_choice(
        self, user_id: int, player_count: int, map_name: str, choice: str | None
    ) -> dict[str, str]:
        """Set or clear (`None`) a user's pick for one map; returns all their picks."""
        # Raises VoteLimitExceeded.
        if choice is not None and choice not in _CHOICES:
            raise ValueError(f"invalid choice {choice!r}")

        row = self.session.scalar(
            select(MapVote).where(
                MapVote.user_id == user_id,
                MapVote.player_count == player_count,
                MapVote.map_name == map_name,
            )
        )
        current = row.choice if row is not None else None
        if choice == current:
            return self.get_choices(user_id, player_count)

        if choice is None:
            if row is not None:
                self.session.delete(row)
        else:
            # Switching to a new choice on this map adds one to that choice's
            # tally (this map is not currently that choice, since choice != current).
            limit = VOTE_LIMIT if choice == "vote" else VETO_LIMIT
            if self._count(user_id, player_count, choice) >= limit:
                raise VoteLimitExceeded(choice, limit)
            if row is not None:
                row.choice = choice
                # created_at dates the current choice, so a flip is a fresh vote.
                row.created_at = datetime.now(UTC)
            else:
                self.session.add(
                    MapVote(
                        user_id=user_id,
                        player_count=player_count,
                        map_name=map_name,
                        choice=choice,
                    )
                )
        self.session.flush()
        self._commit_if_auto()
        return self.get_choices(user_id, player_count)
