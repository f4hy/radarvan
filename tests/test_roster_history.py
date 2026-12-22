"""`roster_history`: who has teamed up, and how each split of a roster has gone."""

from radarvan.api_types import Team
from radarvan.roster_history import roster_history

from corpus import TEAM_ONE, TEAM_TWO, cpu, match

ROSTER = frozenset(TEAM_ONE + TEAM_TWO)


def test_pairs_count_every_shared_game_even_with_others_around() -> None:
    games = [
        match(1, day=5, winner=Team.ONE),
        match(2, day=6, winner=Team.TWO),
        match(3, day=7, team_two=("Tytan", "Gorn"), winner=Team.ONE),
    ]
    pairs = {
        tuple(p.players): (p.wins, p.losses)
        for p in roster_history(games, ROSTER).pairs
    }
    assert pairs == {tuple(sorted(TEAM_ONE)): (2, 1), tuple(sorted(TEAM_TWO)): (1, 1)}


def test_splits_count_only_games_between_exactly_this_roster() -> None:
    a, b = TEAM_ONE
    c, d = TEAM_TWO
    games = [
        match(1, day=5, winner=Team.ONE),
        # The same two teams, listed the other way round.
        match(2, day=6, team_one=TEAM_TWO, team_two=TEAM_ONE, winner=Team.ONE),
        match(3, day=7, team_one=(a, c), team_two=(b, d), winner=Team.TWO),
        match(4, day=8, team_two=("Tytan", "Gorn")),
    ]
    splits = {
        frozenset({(tuple(s.team1), s.team1_wins), (tuple(s.team2), s.team2_wins)})
        for s in roster_history(games, ROSTER).splits
    }
    assert splits == {
        frozenset({(tuple(sorted(TEAM_ONE)), 1), (tuple(sorted(TEAM_TWO)), 1)}),
        frozenset({(tuple(sorted((a, c))), 0), (tuple(sorted((b, d))), 1)}),
    }


def test_undecided_games_do_not_count() -> None:
    history = roster_history([match(1, day=5, winner=Team.NONE)], ROSTER)
    assert history.pairs == [] and history.splits == []


def test_an_ai_filler_is_part_of_the_roster() -> None:
    game = match(1, day=5, team_two=("Syn",), extra_players=(cpu("HardArmy"),))
    names = frozenset({*TEAM_ONE, "Syn", "HardArmy"})
    assert len(roster_history([game], names).splits) == 1
    assert roster_history([game], names - {"HardArmy"}).splits == []
