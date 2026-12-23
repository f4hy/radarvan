"""Observers, and team numbers for 1v1s that arrive teamless."""
# Spectators have type "H" like players; only playerTemplate -2 tells them apart.

from radarvan.api_types import Team
from radarvan.cncstats_model.header import Player
from radarvan.game_composition import MatchRoster
from radarvan.parse_replay import reassign_1v1_teams
from radarvan.utils import determine_team, is_competitor, is_observer


def _player(
    name: str, player_template: str, ptype: str = "H", team: str = "-1"
) -> Player:
    # color is set because MatchRoster.from_header_players reads it;
    # model_construct skips validation, so unset fields simply don't exist.
    return Player.model_construct(
        name=name,
        team=team,
        type=ptype,
        player_template=player_template,
        color="ColorRed",
        starting_position="0",
    )


def test_is_observer_only_for_template_minus_two() -> None:
    assert is_observer(_player("Watcher", "-2")) is True
    assert is_observer(_player("Syn", "2")) is False
    assert is_observer(_player("Neo", "10")) is False


def test_reassign_skips_observers() -> None:
    # Match 85567703's real lineup: two spectators listed before the two
    # competitors. Numbering every slot gave teams 1-4 and an FFA verdict;
    # only the competitors may be numbered.
    players = [
        _player("Neo.v.Syn", "-2"),
        _player("Tytan", "-2"),
        _player("Syn", "2"),
        _player("Neo", "10"),
    ]
    result = reassign_1v1_teams(players)
    assert [(p.name, p.team) for p in result] == [
        ("Neo.v.Syn", "-1"),
        ("Tytan", "-1"),
        ("Syn", "1"),
        ("Neo", "2"),
    ]


def test_reassign_plain_1v1_unchanged() -> None:
    players = [_player("Syn", "2"), _player("Neo", "10")]
    result = reassign_1v1_teams(players)
    assert [p.team for p in result] == ["1", "2"]


def test_reassign_does_not_mutate_input() -> None:
    players = [_player("Syn", "2"), _player("Neo", "10")]
    reassign_1v1_teams(players)
    assert [p.team for p in players] == ["-1", "-1"]


def test_determine_team_marks_spectators_as_observers() -> None:
    # A spectator's header team is "-1", like a teamless player's, so only
    # playerTemplate keeps them off Team.NONE.
    assert determine_team(_player("Watcher", "-2"), None) == Team.OBSERVER
    assert determine_team(_player("Slot", "2", ptype="X"), None) == Team.OBSERVER
    assert determine_team(_player("Syn", "2", team="-1"), None) == Team.NONE
    assert determine_team(_player("Syn", "2", team="1"), None) == Team.TWO


def test_is_competitor_covers_humans_cpus_and_spectators() -> None:
    assert is_competitor(_player("Syn", "2")) is True
    assert is_competitor(_player("CPU", "4", ptype="C")) is True
    assert is_competitor(_player("Watcher", "-2")) is False
    assert is_competitor(_player("Slot", "2", ptype="X")) is False


def _composition_as_parse_replay_sees_it(players: list[Player]):
    """Mirror parse_replay_data's 1v1 pre-check."""
    return MatchRoster.from_header_players(players).composition()


def test_team_games_are_not_mistaken_for_1v1() -> None:
    # Header teams are 0-based but the categorizer is 1-based, so a raw "team 0" would
    # turn a 2v2 into a 1v1.
    two_v_two = [
        _player("A", "2", team="0"),
        _player("B", "3", team="0"),
        _player("C", "4", team="1"),
        _player("D", "5", team="1"),
    ]
    comp = _composition_as_parse_replay_sees_it(two_v_two)
    assert comp.category == "2v2"
    assert comp.is_1v1 is False


def test_spectated_1v1_is_detected_as_1v1() -> None:
    # Match 85567703: every slot teamless, two of them spectators.
    comp = _composition_as_parse_replay_sees_it(
        [
            _player("Neo.v.Syn", "-2"),
            _player("Tytan", "-2"),
            _player("Syn", "2"),
            _player("Neo", "10"),
        ]
    )
    assert comp.is_1v1 is True
