"""Compute player stats."""

from collections import Counter, defaultdict
from datetime import date
from typing import NamedTuple

from .api_types import (
    MatchInfo,
    General,
    PlayerStats,
    PlayerStat,
    WinLoss,
)
from . import game_composition
from .matches import months_back_cutoff
import structlog
from .player_ids import PLAYER_NAMES, resolve_player_name

logger = structlog.get_logger(__name__)

NEEDED_GAMES = 8

# `game_format` value for every format except 1v1 - the Player Stats default,
# since casual 1v1s are dominated by one pairing and swamp a player's record.
TEAM_GAMES = "Team"

# How far back "most common color" looks to reflect a player's *current*
# favorite rather than an average over their entire history - a player who
# switched colors a year ago shouldn't still show their old one.
RECENT_COLOR_MONTHS = 6


class ColorCounts(NamedTuple):
    """Per-player colour tallies, all-time and recent."""

    all_time: defaultdict[str, Counter[str]]
    recent: defaultdict[str, Counter[str]]


def _color_counts(games: list[MatchInfo], recent_cutoff: date) -> ColorCounts:
    """All-time and recent (`date >= recent_cutoff`) colour counts, in one pass."""
    all_time: defaultdict[str, Counter[str]] = defaultdict(Counter)
    recent: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for game in games:
        # roster().humans already excludes CPUs and observers.
        for p in game.roster().humans:
            if not p.has_known_general:
                continue
            name = resolve_player_name(p.name, p.color)
            if name not in PLAYER_NAMES:
                continue
            all_time[name][p.color] += 1
            if game.date >= recent_cutoff:
                recent[name][p.color] += 1
    return ColorCounts(all_time=all_time, recent=recent)


def most_common_colors(games: list[MatchInfo]) -> dict[str, str]:
    """Each player's usual in-game colour, over the last RECENT_COLOR_MONTHS months."""
    # Known players only. With no recent games, their full history is used.
    counts = _color_counts(games, months_back_cutoff(RECENT_COLOR_MONTHS))
    for name, color_counts in counts.all_time.items():
        counts.recent.setdefault(name, color_counts)
    return {
        name: color_counts.most_common(1)[0][0]
        for name, color_counts in counts.recent.items()
    }


def total_games(player_stat: PlayerStat) -> int:
    return sum(wl.wins + wl.losses for wl in player_stat.stats.values())


def stats_game_filter(game: MatchInfo) -> bool:
    """Complete, competitive team games: the W/L set, shared with the profile page."""
    return (
        not game.is_dev
        and not game.incomplete
        and game_composition.competitive_game_filter(game.composition)
    )


def _format_matches(category: str, game_format: str | None) -> bool:
    if game_format is None:
        return True
    if game_format == TEAM_GAMES:
        return category != "1v1"
    return category == game_format


def get_player_stats(
    games: list[MatchInfo], game_format: str | None = None
) -> PlayerStats:
    player_wl: dict[str, PlayerStat] = {}
    player_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)

    for game in games:
        if game.is_dev or game.incomplete:
            continue
        if game.composition is None or not game_composition.is_recognized_team_game(
            game.composition
        ):
            continue

        category = game.composition.category
        is_competitive = stats_game_filter(game)

        # Observers are dropped up front so they're never counted as having
        # played in `player_counts`.
        for player in game.roster().competitors:
            name = resolve_player_name(player.name, player.color)
            player_counts[name][category] += 1

            # Win/loss stats only for competitive games matching the format filter
            if not is_competitive:
                continue
            if not _format_matches(category, game_format):
                continue

            if name not in player_wl:
                player_wl[name] = PlayerStat(
                    player_name=name,
                    stats={General(i): WinLoss(wins=0, losses=0) for i in range(12)},
                    faction_stats=[],
                    over_time=[],
                )
            if not player.has_known_general:
                continue
            general = General(player.general)
            if player.won:
                player_wl[name].stats[general].wins += 1
            else:
                player_wl[name].stats[general].losses += 1

    for name, stat in player_wl.items():
        counts = player_counts[name]
        stat.game_counts = {"total": sum(counts.values()), **counts}

    filtered = [stat for stat in player_wl.values() if total_games(stat) > NEEDED_GAMES]

    return PlayerStats(player_stats=sorted(filtered, key=total_games, reverse=True))
