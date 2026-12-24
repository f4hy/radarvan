"""What one roster has done before: its teammate pairs, and the splits it has played."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from itertools import combinations
from typing import Final

from .api_types import MatchInfo, RosterHistory, SplitRecord, Team, TeamRecord
from .matches import months_back_cutoff
from .player_ids import resolve_player_name

PAIR_MONTHS: Final = 12


def _sides(game: MatchInfo) -> dict[int, tuple[str, ...]]:
    """Each team's canonical names, AI fillers included."""
    sides: dict[int, set[str]] = defaultdict(set)
    for slot in game.roster().participants:
        sides[slot.team].add(resolve_player_name(slot.name, slot.color))
    return {team: tuple(sorted(names)) for team, names in sides.items()}


def roster_history(
    games: list[MatchInfo], roster: frozenset[str], today: date | None = None
) -> RosterHistory:
    """How a roster has done together, over the competitive corpus."""
    # Pairs count any recent game they shared a team in; splits only games between
    # exactly these players, however old, because the same line-up rarely repeats.
    pairs_since = months_back_cutoff(PAIR_MONTHS, today)
    pairs: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    splits: dict[tuple[tuple[str, ...], ...], list[int]] = {}
    for game in games:
        if game.winning_team <= Team.NONE:
            continue
        sides = _sides(game)
        for team, names in sides.items() if game.date >= pairs_since else ():
            lost = team != game.winning_team
            for pair in combinations([n for n in names if n in roster], 2):
                pairs[pair][lost] += 1
        if len(sides) == 2 and frozenset().union(*sides.values()) == roster:
            split = tuple(sorted(sides.values()))
            record = splits.setdefault(split, [0, 0])
            record[sides[game.winning_team] != split[0]] += 1
    return RosterHistory(
        pair_months=PAIR_MONTHS,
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
