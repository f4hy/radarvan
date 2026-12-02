import json
from pathlib import Path

import pytest

from radarvan.cncstats_model.zhreplay import EnhancedReplayV2

TESTS_DIR = Path(__file__).parent


@pytest.fixture
def new_output_data() -> dict:
    return json.loads((TESTS_DIR / "new_cncstats_output.json").read_text())


@pytest.fixture
def new_output_replay(new_output_data: dict) -> EnhancedReplayV2:
    return EnhancedReplayV2.model_validate(new_output_data)


def test_new_output_parses_header(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.header is not None
    assert new_output_replay.header.version == "Version 1.04"
    assert new_output_replay.header.time_stamp_begin == 1760577461
    assert new_output_replay.header.desync is False
    assert new_output_replay.header.quit_early is False
    assert new_output_replay.header.metadata is not None
    assert new_output_replay.header.metadata.seed == 49429937
    assert new_output_replay.header.metadata.map_path == "userdata/maps/fata morgana"


def test_new_output_parses_players(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.summary is not None
    players = {p.name: p for p in new_output_replay.summary}
    assert "Skip" in players
    assert "131" in players
    assert players["Skip"].faction == "FactionChinaNukeGeneral"
    assert players["Skip"].money_spent == 2000
    assert players["Skip"].index == 1
    assert players["Skip"].team == 1


def test_new_output_has_stats(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.stats is not None
    assert new_output_replay.stats.build_events is not None
    first_build = new_output_replay.stats.build_events[0]
    assert first_build.object == "Nuke_ChinaCommandCenter"
    assert first_build.cost == 2000
    assert first_build.player == 1


def test_new_output_time_series(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.stats is not None
    assert new_output_replay.stats.time_series is not None
    series = {p.index: p for p in (new_output_replay.stats.time_series.players or [])}
    skip_money = series[1].money or []
    assert skip_money[0] == 0
    assert skip_money[1] == 10000


def test_new_output_game_info(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.game_info is not None
    assert new_output_replay.game_info.snapshot_interval == 30
    assert new_output_replay.game_info.player_count == 6


def test_new_output_header_players(new_output_replay: EnhancedReplayV2) -> None:
    assert new_output_replay.header is not None
    assert new_output_replay.header.metadata is not None
    hplayers = {p.name: p for p in (new_output_replay.header.metadata.players or [])}
    assert hplayers["Skip"].type == "H"
    assert hplayers["Skip"].color == "ColorGold"
    assert hplayers["131"].team == "2"


# --- nil slices on the wire --------------------------------------------------


def test_hunted_events_null_parses(new_output_data: dict) -> None:
    """cncstats sends `"huntedEvents": null` for pre-statsVersion-3 stats.

    Go marshals a nil slice to `null`, so a `[]` default would never fire -
    pydantic only falls back to a default for a *missing* key, and `null` is a
    present value that fails `list` validation. Parsing every older replay
    raised ValidationError until the field was made nullable.
    """
    payload = {
        **new_output_data,
        "stats": {**new_output_data["stats"], "huntedEvents": None},
    }

    replay = EnhancedReplayV2.model_validate(payload)

    assert replay.stats is not None
    assert replay.stats.hunted_events is None


def test_hunted_events_absent_parses(new_output_data: dict) -> None:
    """The other shape for the same thing: an omitted key."""
    assert "huntedEvents" not in new_output_data["stats"]

    replay = EnhancedReplayV2.model_validate(new_output_data)

    assert replay.stats is not None
    assert replay.stats.hunted_events is None


def test_hunted_events_are_still_parsed_when_present(new_output_data: dict) -> None:
    """Making the field nullable must not weaken parsing of a real stream."""
    payload = {
        **new_output_data,
        "stats": {
            **new_output_data["stats"],
            "huntedEvents": [
                {"frame": 600, "player": 1, "hunted": True},
                {"frame": 900, "player": 1},
            ],
        },
    }

    replay = EnhancedReplayV2.model_validate(payload)

    assert replay.stats is not None
    assert replay.stats.hunted_events is not None
    assert [(e.frame, e.player, e.hunted) for e in replay.stats.hunted_events] == [
        (600, 1, True),
        # `hunted` is omitempty on the wire, so an un-hunted flip omits it.
        (900, 1, False),
    ]
