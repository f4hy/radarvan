"""Balanced teams: enumerate the splits and find the most even by player rating."""

from collections.abc import Iterable, Iterator, Mapping
from itertools import combinations
from . import player_ids
from openskill.models import PlackettLuceRating
from radarvan.api_types import MatchInfo
import structlog
from .derived import CORPUS, derived
from .player_rating import (
    RatingsAndCounts,
    compute_player_ratings,
    displayed_win_probs,
    get_model,
)

logger = structlog.get_logger(__name__)


# Pairs that, when on the same team, are treated as slightly more balanced.
# Value is a scale factor applied to the advantage (distance from 0.5):
# win_pct = 0.5 + (win_pct - 0.5) * scale - 0.85 reduces a 10-point edge to 8.5 points.
SAME_TEAM_FUDGE: dict[frozenset[str], float] = {
    frozenset({"Modus", "OneThree111"}): 0.9,
}


def _apply_fudge(win_pct: float, team1: Iterable[str], team2: Iterable[str]) -> float:
    s1, s2 = frozenset(team1), frozenset(team2)
    for pair, scale in SAME_TEAM_FUDGE.items():
        if pair <= s1 or pair <= s2:
            win_pct = 0.5 + (win_pct - 0.5) * scale
    return win_pct


def rate_roster(
    roster: Iterable[str], computed: RatingsAndCounts
) -> dict[str, PlackettLuceRating]:
    """One rating per name on the roster; nobody is ever left out."""
    # predict_win sums each side, so dropping a newcomer skews every split. Built once
    # per roster: thousands of partitions reuse it.
    model = get_model()
    return {name: computed.rating_for(name).to_rating(model) for name in roster}


@derived(on=CORPUS, maxsize=128)
def balance_teams(
    games: list[MatchInfo], player_list: frozenset[str]
) -> dict[tuple[str, ...], float]:
    """Win probability for every way of splitting `player_list` into two teams."""
    # Sorted, because iterating the frozenset depends on PYTHONHASHSEED. Resolved first,
    # so two aliases of one player count once.
    day_players = sorted({player_ids.resolve_player_name(n) for n in player_list})
    team_size = len(day_players) // 2
    if team_size == 0:
        return {}
    rated = rate_roster(day_players, compute_player_ratings(games))

    team_win_pct = {}
    seen_matchups: set[frozenset[tuple[str, ...]]] = set()
    for team1 in combinations(day_players, team_size):
        team2 = tuple(p for p in day_players if p not in team1)
        # Keyed on the matchup: an even split yields each pairing from both sides.
        matchup = frozenset({team1, team2})
        if matchup in seen_matchups:
            continue
        seen_matchups.add(matchup)

        team1_ratings = [rated[p] for p in team1]
        team2_ratings = [rated[p] for p in team2]
        # Not predict_win: its overconfidence grows with team size.
        win1_prop, win2_prop = displayed_win_probs([team1_ratings, team2_ratings])
        win1_prop = _apply_fudge(win1_prop, team1, team2)
        win2_prop = 1 - win1_prop
        logger.debug(
            "team matchup", team1=team1, team2=team2, win1=win1_prop, win2=win2_prop
        )
        # One entry per matchup: the favoured side, or team1 when level.
        if win1_prop >= win2_prop:
            team_win_pct[tuple(team1)] = win1_prop
        else:
            team_win_pct[tuple(team2)] = win2_prop
    logger.debug("team win probs", count=len(team_win_pct))
    return dict(sorted(team_win_pct.items(), key=lambda x: x[1]))


def partition_into_teams(
    players: list[str], team_size: int
) -> Iterator[list[list[str]]]:
    """Every way to partition players into teams of `team_size`."""
    n = len(players)
    num_teams = n // team_size

    if n % team_size != 0:
        raise ValueError(f"Cannot divide {n} players into teams of {team_size}")

    def partition_recursive(
        remaining: list[str], current_partition: list[list[str]], teams_formed: int
    ) -> Iterator[list[list[str]]]:
        if teams_formed == num_teams:
            yield current_partition
            return

        # We need to form teams_left teams from players_left players
        # To avoid duplicates, only consider combinations where the first
        # remaining player is in the team
        first_player = remaining[0]

        # Choose team_size-1 more players from the rest
        for team_members in combinations(remaining[1:], team_size - 1):
            team = [first_player, *list(team_members)]
            new_remaining = [p for p in remaining if p not in team]

            yield from partition_recursive(
                new_remaining, [*current_partition, team], teams_formed + 1
            )

    yield from partition_recursive(players, [], 0)


def create_balanced_teams(
    games: list[MatchInfo], player_list: set[str], team_size: int = 2
) -> list[list[str]]:
    resolved_players = [player_ids.resolve_player_name(n) for n in player_list]
    rated = rate_roster(resolved_players, compute_player_ratings(games))
    team_configs = dict(enumerate(partition_into_teams(resolved_players, team_size)))

    config_rating = {
        config_id: rate_team_partition(team_config, rated)
        for config_id, team_config in team_configs.items()
    }

    best, _score = min(config_rating.items(), key=lambda x: x[1])

    return team_configs[best]


def rate_team_partition(
    teams: list[list[str]], rated: Mapping[str, PlackettLuceRating]
) -> float:
    """How unbalanced this partition is; 0.0 is perfectly even."""
    # `rated` must cover every name in `teams`; use `rate_roster`.
    loss = 0.0
    for matchup in combinations(teams, 2):
        team1, team2 = matchup
        ratings1 = [rated[p] for p in team1]
        ratings2 = [rated[p] for p in team2]
        win1_prob, _win2_prob = displayed_win_probs([ratings1, ratings2])
        win1_prob = _apply_fudge(win1_prob, team1, team2)
        loss += (0.5 - win1_prob) ** 2
    return loss
