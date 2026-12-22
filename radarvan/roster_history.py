"""What one roster has done before: its teammate pairs, and the splits it has played."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations

from .api_types import MatchInfo, RosterHistory, SplitRecord, Team, TeamRecord
from .player_ids import resolve_player_name


def _sides(game: MatchInfo) -> dict[int, tuple[str, ...]]:
    """Each team's canonical names, AI fillers included."""
    sides: dict[int, set[str]] = defaultdict(set)
    for slot in game.roster().participants:
        sides[slot.team].add(resolve_player_name(slot.name, slot.color))
    return {team: tuple(sorted(names)) for team, names in sides.items()}


def roster_history(games: list[MatchInfo], roster: frozenset[str]) -> RosterHistory:
    """`games` is the competitive corpus.

    Pairs count every game two of the roster shared a team in, whoever else was
    playing; splits count only games between exactly these players.
    """
    pairs: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    splits: dict[tuple[tuple[str, ...], ...], list[int]] = {}
    for game in games:
        if game.winning_team <= Team.NONE:
            continue
        sides = _sides(game)
        for team, names in sides.items():
            lost = team != game.winning_team
            for pair in combinations([n for n in names if n in roster], 2):
                pairs[pair][lost] += 1
        if len(sides) == 2 and frozenset().union(*sides.values()) == roster:
            split = tuple(sorted(sides.values()))
            record = splits.setdefault(split, [0, 0])
            record[sides[game.winning_team] != split[0]] += 1
    return RosterHistory(
        pairs=[
            TeamRecord(players=list(pair), wins=wins, losses=losses)
            for pair, (wins, losses) in sorted(
                pairs.items(), key=lambda item: (-sum(item[1]), item[0])
            )
        ],
        splits=[
            SplitRecord(
                team1=list(team1),
                team2=list(team2),
                team1_wins=wins1,
                team2_wins=wins2,
            )
            for (team1, team2), (wins1, wins2) in splits.items()
        ],
    )
