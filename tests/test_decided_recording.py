"""A match's result comes from an elimination-decided recording when one exists.

Every player's client uploads the same game, and cncstats records how it chose
each recording's winner (`winMethod`). A leaver's recording, or one that runs
past the end, can carry an estimate that names the wrong team (403646949,
396079323); the recordings decided by `deathEvents` agree with each other. So
the first upload no longer decides the result when a decided one follows.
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
from radarvan.db import (
    Match,
    MatchPlayer,
    ParsedReplayJson,
    ProcessingStatus,
    ReplayFile,
)
from radarvan.db_utils import ReplayManager
from radarvan.repositories.matches import MatchRepo, RegisteredMatch
from radarvan.repositories.replays import ReplayRepo, canonical_replay_sort_key

TESTS_DIR = Path(__file__).resolve().parent
DECIDED, ESTIMATED = "deathEvents", "estimatedWinner"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    for model in (ReplayFile, ParsedReplayJson, Match, MatchPlayer):
        model.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _recording(
    session: Session,
    name: str,
    frames: int,
    win_method: str | None,
    match_id: int = 1,
    upload: bool = True,
) -> str:
    original = f"upload:{name}" if upload else f"https://gentool/{name}.rep"
    session.add(
        ReplayFile(
            original_url=original,
            s3_uri=f"s3://b/{name}.rep",
            status=ProcessingStatus.PARSED,
            player_id="upload",
            discovered_at=datetime(2026, 12, 6),
            source_date=date(2026, 12, 5),
        )
    )
    uri = f"s3://b/{'uploads/' if upload else ''}{name}.json"
    session.add(
        ParsedReplayJson(
            json_s3_uri=uri,
            match_id=match_id,
            replay_file_url=original,
            num_time_stamps=frames,
            win_method=win_method,
            game_timestamp=datetime(2026, 12, 6, tzinfo=UTC),
            game_date=date(2026, 12, 5),
        )
    )
    session.flush()
    return uri


def _match_from(session: Session, uri: str, match_id: int = 1) -> None:
    session.add(
        Match(
            match_id=match_id,
            json_s3_uri=uri,
            timestamp=datetime(2026, 12, 6, tzinfo=UTC),
            map="exkalibur_zh",
            winning_team_id=1,
            duration_minutes=9.35,
            filename="upload:x",
            players=[
                MatchPlayer(
                    player_name="Tytan",
                    general_id=1,
                    team_id=1,
                    color="red",
                    is_winner=True,
                ),
                MatchPlayer(
                    player_name="Pancake",
                    general_id=2,
                    team_id=2,
                    color="pink",
                    is_winner=False,
                ),
            ],
        )
    )
    session.commit()


# --- ranking ------------------------------------------------------------------


def test_decided_recording_outranks_a_longer_estimate(session: Session) -> None:
    decided = _recording(session, "decided", 9962, DECIDED)
    longer = _recording(session, "longer", 10472, ESTIMATED)
    rows = {r.json_s3_uri: r for r in session.query(ParsedReplayJson)}

    best = max(rows.values(), key=canonical_replay_sort_key)
    assert best.json_s3_uri == decided
    # The SQL twin the details view uses agrees.
    picked = ReplayRepo(session).get_replay_json_by_match_id(1)
    assert picked is not None and picked.json_s3_uri == decided
    assert longer != decided


def test_registration_queue_offers_the_best_recording_first(session: Session) -> None:
    # `register_matches` registers the first recording of a match it meets.
    _recording(session, "estimate", 40000, ESTIMATED)
    decided = _recording(session, "decided", 39000, DECIDED)
    session.commit()

    queue = ReplayRepo(session).list_jsons_awaiting_registration()
    assert queue[0].json_s3_uri == decided


# --- when a recording supersedes the row ---------------------------------------


@pytest.mark.parametrize(
    ("current", "new", "expected"),
    [
        (ESTIMATED, DECIDED, True),
        ("lastCommand", DECIDED, True),
        ("unknown", DECIDED, True),
        (DECIDED, DECIDED, False),  # decided recordings agree; don't churn
        (DECIDED, ESTIMATED, False),
        (ESTIMATED, ESTIMATED, False),
        (None, DECIDED, False),  # not backfilled yet: unknown, leave it
    ],
)
def test_supersedes(
    session: Session, current: str | None, new: str, expected: bool
) -> None:
    current_uri = _recording(session, "current", 30000, current)
    new_uri = _recording(session, "new", 30000, new)
    _match_from(session, current_uri)

    assert MatchRepo(session).decided_recording_supersedes(1, new_uri) is expected


def test_the_row_recording_never_supersedes_itself(session: Session) -> None:
    uri = _recording(session, "only", 30000, DECIDED)
    _match_from(session, uri)

    assert MatchRepo(session).decided_recording_supersedes(1, uri) is False


def test_list_decided_recordings(session: Session) -> None:
    # Match 1: estimate row, two decided recordings -> the better one.
    row = _recording(session, "m1-estimate", 32892, ESTIMATED)
    _recording(session, "m1-decided-short", 39870, DECIDED)
    best = _recording(session, "m1-decided-long", 40167, DECIDED)
    _match_from(session, row)
    # Match 2: already decided -> nothing to do.
    row2 = _recording(session, "m2-decided", 1000, DECIDED, match_id=2)
    _recording(session, "m2-estimate", 2000, ESTIMATED, match_id=2)
    _match_from(session, row2, match_id=2)

    found = MatchRepo(session).list_decided_recordings(date(2026, 6, 1))
    assert [(c.match_id, c.json_s3_uri) for c in found] == [(1, best)]


# --- ingest --------------------------------------------------------------------


@pytest.fixture(scope="module")
def replay() -> EnhancedReplayV2:
    data = json.loads((TESTS_DIR / "new_cncstats_output.json").read_text())
    replay = EnhancedReplayV2.model_validate(data)
    # The fixture is under the duration floor; make it a real-length game.
    assert replay.header is not None
    replay.header.time_stamp_end = (replay.header.time_stamp_begin or 0) + 12 * 60
    # ...and give it a winner, which it lacks.
    replay.summary[0].win = True
    assert matches.is_incomplete(replay) == ""
    return replay


def _row_like(replay: EnhancedReplayV2, uri: str, flip_winners: bool) -> Match:
    """The match row `replay` would build, optionally with the winners reversed
    (as an estimated recording of the same game might have it)."""
    row = matches.replay_to_db_match(replay, uri)
    if flip_winners:
        for p in row.players:
            p.is_winner = not p.is_winner
    return row


class FakeReplayManager:
    """The match already exists; records what `register_parsed_replay` writes."""

    def __init__(self, supersedes: bool, existing: Match | None = None) -> None:
        self.supersedes = supersedes
        self.existing = existing
        self.updated: list[Any] = []
        self.details_deleted: list[int] = []

    def register_match(self, db_match: Any) -> RegisteredMatch:
        return RegisteredMatch(match=db_match, created=False)

    def decided_recording_supersedes(self, match_id: int, json_s3_uri: str) -> bool:
        return self.supersedes

    def get_match(self, match_id: int) -> Match | None:
        return self.existing

    def update_match(self, new_match: Any) -> None:
        self.updated.append(new_match)

    def delete_cached_details(self, match_id: int) -> bool:
        self.details_deleted.append(match_id)
        return True

    def compute_and_save_composition(self, match_id: int) -> None:
        pass


def test_decided_upload_rebuilds_the_match(replay: EnhancedReplayV2) -> None:
    existing = _row_like(replay, "s3://b/uploads/est.json", flip_winners=True)
    manager = FakeReplayManager(supersedes=True, existing=existing)

    outcome = matches.register_parsed_replay(replay, "s3://b/uploads/d.json", manager)

    assert outcome.created is False
    assert [m.json_s3_uri for m in manager.updated] == ["s3://b/uploads/d.json"]
    assert manager.details_deleted == [replay.replay_id]


def test_decided_upload_with_the_same_result_changes_nothing(
    replay: EnhancedReplayV2,
) -> None:
    existing = _row_like(replay, "s3://b/uploads/est.json", flip_winners=False)
    manager = FakeReplayManager(supersedes=True, existing=existing)

    matches.register_parsed_replay(replay, "s3://b/uploads/d.json", manager)

    assert manager.updated == []


def test_other_duplicate_upload_changes_nothing(replay: EnhancedReplayV2) -> None:
    manager = FakeReplayManager(supersedes=False)

    matches.register_parsed_replay(replay, "s3://b/uploads/e.json", manager)

    assert manager.updated == []
    assert manager.details_deleted == []


# --- when the decided recording's row is not used ---------------------------------


def test_skip_reasons(replay: EnhancedReplayV2) -> None:
    decided = _row_like(replay, "s3://b/uploads/d.json", flip_winners=False)

    flipped = _row_like(replay, "s3://b/uploads/e.json", flip_winners=True)
    assert matches.decided_skip_reason(flipped, decided) is None

    same = _row_like(replay, "s3://b/uploads/e.json", flip_winners=False)
    assert matches.decided_skip_reason(same, decided) == "no change"

    flagged = _row_like(replay, "s3://b/uploads/e.json", flip_winners=False)
    flagged.incomplete = "Replay header Mismatch"
    assert matches.decided_skip_reason(flagged, decided) is None  # clears the flag

    hidden = _row_like(replay, "s3://b/uploads/e.json", flip_winners=True)
    decided_disconnect = _row_like(replay, "s3://b/uploads/d.json", flip_winners=False)
    decided_disconnect.incomplete = "Disconnect"
    assert (
        matches.decided_skip_reason(hidden, decided_disconnect)
        == "would newly mark it 'Disconnect'"
    )

    fewer = _row_like(replay, "s3://b/uploads/e.json", flip_winners=True)
    fewer.players = fewer.players[:-1]
    assert matches.decided_skip_reason(fewer, decided) == "different roster"


# --- the fix endpoint's logic ----------------------------------------------------


def _setup_promotion(
    session: Session, replay: EnhancedReplayV2, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str, ReplayManager]:
    row = _recording(session, "estimate", 32892, ESTIMATED, match_id=replay.replay_id)
    decided = _recording(session, "decided", 40167, DECIDED, match_id=replay.replay_id)
    session.add(_row_like(replay, row, flip_winners=True))
    session.commit()
    monkeypatch.setattr(matches.replay_files, "parse_json", lambda uri: replay)
    manager = ReplayManager(session)
    monkeypatch.setattr(manager, "delete_cached_details", lambda match_id: True)
    return row, decided, manager


def test_promote_dry_run_reports_without_writing(
    session: Session, replay: EnhancedReplayV2, monkeypatch: pytest.MonkeyPatch
) -> None:
    row, decided, manager = _setup_promotion(session, replay, monkeypatch)

    result = matches.promote_decided_recordings(
        manager, date(2026, 6, 1), None, max_to_update=10, dry_run=True
    )

    assert result.updated == 0
    assert [(c.from_recording, c.to_recording) for c in result.changes] == [
        (row, decided)
    ]
    assert result.changes[0].winners_before != result.changes[0].winners_after
    assert session.get(Match, replay.replay_id).json_s3_uri == row  # type: ignore[union-attr]


def test_promote_rebuilds_the_row(
    session: Session, replay: EnhancedReplayV2, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, decided, manager = _setup_promotion(session, replay, monkeypatch)

    result = matches.promote_decided_recordings(
        manager, date(2026, 6, 1), None, max_to_update=10, dry_run=False
    )

    assert result.updated == 1
    assert session.get(Match, replay.replay_id).json_s3_uri == decided  # type: ignore[union-attr]
    # Running it again finds nothing left to do.
    again = matches.promote_decided_recordings(
        manager, date(2026, 6, 1), None, max_to_update=10, dry_run=False
    )
    assert again.changes == [] and again.remaining == 0


def test_promote_outside_the_window_finds_nothing(
    session: Session, replay: EnhancedReplayV2, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, manager = _setup_promotion(session, replay, monkeypatch)

    result = matches.promote_decided_recordings(
        manager, date(2026, 6, 1), date(2026, 11, 30), max_to_update=10, dry_run=True
    )

    assert result.changes == []
