"""The Wed/Sat Discord reminder showing how stale each player's map votes are."""

import asyncio
import os
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

os.environ.setdefault(
    "DATABASE_URL", "postgresql://stub:stub@127.0.0.1:1/stub-not-used"
)

from radarvan import schedule, vote_reminder
from radarvan.announcements import Announcement
from radarvan.db import MapVote, User
from radarvan.repositories.votes import LastVote, MapVoteRepo

OLD = datetime(2026, 1, 5, 12, tzinfo=UTC)
NEW = datetime(2026, 6, 5, 12, tzinfo=UTC)


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    MapVote.__table__.create(engine)
    with Session(engine) as s:
        for i, name in enumerate(["Skip", "Neo", None], start=1):
            s.add(
                User(id=i, discord_id=f"u{i}", discord_username="x", player_name=name)
            )
        s.flush()
        yield s


def _vote(user_id: int, map_name: str, when: datetime) -> MapVote:
    return MapVote(
        user_id=user_id,
        player_count=4,
        map_name=map_name,
        choice="vote",
        created_at=when,
    )


def test_last_votes_takes_the_newest_and_keeps_non_voters(session: Session) -> None:
    session.add_all([_vote(1, "a", OLD), _vote(1, "b", NEW), _vote(3, "a", NEW)])
    session.flush()
    # sqlite drops the timezone; the unclaimed account (user 3) is left out.
    assert MapVoteRepo(session).last_votes() == [
        LastVote("Neo", "u2", None),
        LastVote("Skip", "u1", NEW.replace(tzinfo=None)),
    ]


def test_flipping_a_vote_to_a_veto_counts_as_voting_again(session: Session) -> None:
    row = _vote(1, "a", OLD)
    session.add(row)
    session.flush()
    repo = MapVoteRepo(session, auto_commit=False)
    repo.set_choice(1, 4, "a", "vote")
    assert row.created_at == OLD
    repo.set_choice(1, 4, "a", "veto")
    assert row.choice == "veto"
    assert row.created_at > NEW


def test_message_lists_never_voted_then_stalest_first() -> None:
    message = vote_reminder._discord_message(
        [
            LastVote("Syn", "3", NEW),
            LastVote("Skip", "1", OLD),
            LastVote("Neo", "2", None),
        ],
        now=NEW + timedelta(days=1),
    )
    assert "/map-voting" in message
    old, new = int(OLD.timestamp()), int(NEW.timestamp())
    assert message.splitlines()[-3:] == [
        "- **Neo**: no votes set",
        f"- **Skip** <@1>: <t:{old}:D> (<t:{old}:R>)",
        f"- **Syn**: <t:{new}:D> (<t:{new}:R>)",
    ]


def test_only_votes_older_than_the_limit_are_tagged() -> None:
    votes = [LastVote("Skip", "1", OLD)]
    limit = OLD + vote_reminder.TAG_AFTER
    assert "<@1>" not in vote_reminder._discord_message(votes, limit)
    assert "<@1>" in vote_reminder._discord_message(votes, limit + timedelta(days=1))


def test_reminder_days_are_wednesday_and_saturday() -> None:
    week = [date(2026, 12, day) for day in range(21, 28)]
    assert [d.strftime("%a") for d in week if vote_reminder.is_reminder_day(d)] == [
        "Wed",
        "Sat",
    ]


@pytest.mark.parametrize("reminder_day", [True, False])
def test_job_posts_only_on_reminder_days(
    session: Session, monkeypatch: pytest.MonkeyPatch, reminder_day: bool
) -> None:
    @contextmanager
    def get_replay_manager() -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(session=session)

    sent: list[Announcement] = []

    def announce(_db: object, announcement: Announcement) -> Future[None]:
        sent.append(announcement)
        done: Future[None] = Future()
        done.set_result(None)
        return done

    monkeypatch.setattr(schedule, "announce", announce)
    monkeypatch.setattr(vote_reminder, "is_reminder_day", lambda _day: reminder_day)
    manager = SimpleNamespace(get_replay_manager=get_replay_manager)
    asyncio.run(schedule.remind_map_votes(manager))  # type: ignore[arg-type]
    assert len(sent) == int(reminder_day)
