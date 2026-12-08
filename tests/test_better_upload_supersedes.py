"""A later, more complete upload replaces the recording a match was built from.

Every player's client uploads the same game, and the first to arrive creates the
match row. In 403646949 that was a leaver's cut-short recording that named the
wrong winner, and the seven full recordings that followed were ignored.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from radarvan import matches
from radarvan.cncstats_model.zhreplay import EnhancedReplayV2
from radarvan.db import Match, MatchPlayer, ParsedReplayJson, ReplayFile
from radarvan.repositories.matches import MatchRepo, RegisteredMatch

TESTS_DIR = Path(__file__).resolve().parent
UPLOAD = "s3://generals-stats/radarvan/dev/uploads/{}.json"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    for model in (ReplayFile, ParsedReplayJson, Match, MatchPlayer):
        model.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _add_json(session: Session, name: str, frames: int) -> str:
    uri = UPLOAD.format(name)
    session.add(
        ParsedReplayJson(
            json_s3_uri=uri,
            match_id=1,
            replay_file_url=f"upload:{name}",
            num_time_stamps=frames,
            game_timestamp=datetime(2026, 12, 6, tzinfo=UTC),
            game_date=date(2026, 12, 5),
        )
    )
    return uri


def _match_from(session: Session, uri: str) -> None:
    session.add(
        Match(
            match_id=1,
            json_s3_uri=uri,
            timestamp=datetime(2026, 12, 6, tzinfo=UTC),
            map="exkalibur_zh",
            winning_team_id=1,
            duration_minutes=9.35,
            filename="upload:x",
        )
    )
    session.commit()


def test_longer_recording_supersedes(session: Session) -> None:
    short = _add_json(session, "leaver", 32892)
    full = _add_json(session, "full", 40167)
    _match_from(session, short)

    assert MatchRepo(session).json_supersedes_match(1, full) is True


@pytest.mark.parametrize("frames", [32892, 30000])
def test_equal_or_shorter_recording_does_not(session: Session, frames: int) -> None:
    # A tie must not count: several players' full recordings have the same
    # length, and each would otherwise rewrite the row in turn.
    current = _add_json(session, "first", 32892)
    other = _add_json(session, "other", frames)
    _match_from(session, current)

    assert MatchRepo(session).json_supersedes_match(1, other) is False


def test_the_recording_already_used_does_not(session: Session) -> None:
    current = _add_json(session, "first", 32892)
    _match_from(session, current)

    assert MatchRepo(session).json_supersedes_match(1, current) is False


class FakeReplayManager:
    """The match already exists; records what `register_parsed_replay` writes."""

    def __init__(self, supersedes: bool) -> None:
        self.supersedes = supersedes
        self.updated: list[Any] = []
        self.details_deleted: list[int] = []

    def register_match(self, db_match: Any) -> RegisteredMatch:
        return RegisteredMatch(match=db_match, created=False)

    def json_supersedes_match(self, match_id: int, json_s3_uri: str) -> bool:
        return self.supersedes

    def update_match(self, new_match: Any) -> None:
        self.updated.append(new_match)

    def delete_cached_details(self, match_id: int) -> bool:
        self.details_deleted.append(match_id)
        return True

    def compute_and_save_composition(self, match_id: int) -> None:
        pass


@pytest.fixture(scope="module")
def replay() -> EnhancedReplayV2:
    data = json.loads((TESTS_DIR / "new_cncstats_output.json").read_text())
    replay = EnhancedReplayV2.model_validate(data)
    # The fixture is under the duration floor; make it a real-length game.
    assert replay.header is not None
    replay.header.time_stamp_end = (replay.header.time_stamp_begin or 0) + 12 * 60
    return replay


def test_superseding_upload_rewrites_the_match(replay: EnhancedReplayV2) -> None:
    manager = FakeReplayManager(supersedes=True)
    uri = UPLOAD.format("full")

    outcome = matches.register_parsed_replay(replay, uri, manager)

    assert outcome.created is False
    assert [m.json_s3_uri for m in manager.updated] == [uri]
    assert manager.details_deleted == [replay.replay_id]


def test_other_duplicate_upload_changes_nothing(replay: EnhancedReplayV2) -> None:
    manager = FakeReplayManager(supersedes=False)

    matches.register_parsed_replay(replay, UPLOAD.format("dup"), manager)

    assert manager.updated == []
    assert manager.details_deleted == []
