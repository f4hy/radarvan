"""Top-N records (streaks, APM, kills, money, ...) across matches."""

import asyncio
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple

from pydantic import BaseModel

from .api_types import (
    FirstBlood,
    MatchDetails,
    MatchInfo,
    SuperlativeData,
    SuperlativePlayerSummary,
    SuperweaponLaunch,
    Statistic,
)
from . import win_curve
from .db_utils import DatabaseManager
from .player_ids import HUMAN_NAMES, resolve_player_name
from .player_rating import GameUpset, RatingDailyChange, RatingsAndCounts
from .replay_files import map_display_name
from .timeline_events import BASE_SUPERWEAPON_LAUNCHES
import structlog

logger = structlog.get_logger(__name__)


def holds_records(resolved_name: str) -> bool:
    """Whether a resolved name may hold a record: known humans only."""
    # An allowlist, because AI names and strangers in pickup games are both open-ended.
    return resolved_name in HUMAN_NAMES


@dataclass(frozen=True, slots=True)
class StreakRecord:
    count: int
    start: date
    end: date


@dataclass(frozen=True, slots=True)
class PlayerMatchRecord:
    player: str
    value: int
    match_id: int


@dataclass(frozen=True, slots=True)
class ApmRecord:
    player: str
    apm: float
    match_id: int


@dataclass(frozen=True, slots=True)
class ApmTotals:
    total_actions: int
    total_minutes: float
    game_count: int


class Superlatives(BaseModel):
    stats: list[Statistic]
    computed_at: date


def superlative_data_from_details(d: MatchDetails) -> SuperlativeData:
    """Convert a full MatchDetails into the smaller SuperlativeData used by superlatives."""

    def _last_per_player(key: str) -> dict[str, int]:
        data = d.stats_data.get(key, {})
        if not data:
            return {}
        return dict(data[max(data)])

    player_summary = [
        SuperlativePlayerSummary(
            name=ps.Name,
            color=ps.Color,
            won=ps.Win,
            money_spent=d.player_money_spent.get(ps.Name, 0),
            units_created_count=sum(v.Count for v in ps.UnitsCreated.values()),
            buildings_built_count=sum(v.Count for v in ps.BuildingsBuilt.values()),
            value_destroyed=(
                sum(v.TotalSpent for v in ps.UnitsDestroyed.values())
                + sum(v.TotalSpent for v in ps.BuildingsDestroyed.values())
            ),
            value_lost=(
                sum(v.TotalSpent for v in ps.UnitsLost.values())
                + sum(v.TotalSpent for v in ps.BuildingsLost.values())
            ),
        )
        for ps in d.player_summary
    ]

    launch_counts: Counter[str] = Counter()
    first_launch: dict[str, SuperweaponLaunch] = {}
    tech_captures: Counter[str] = Counter()
    for e in d.timeline_events:
        if e.event_type == "tech_capture":
            tech_captures[e.player_name] += 1
        elif e.event_type == "superweapon_activated" and any(
            kw in e.event_name for kw in BASE_SUPERWEAPON_LAUNCHES
        ):
            launch_counts[e.player_name] += 1
            prev = first_launch.get(e.player_name)
            if prev is None or e.at_minute < prev.at_minute:
                first_launch[e.player_name] = SuperweaponLaunch(
                    weapon=e.event_name, at_minute=e.at_minute
                )

    winner_players: list[str] | None = None
    loser_players: list[str] | None = None
    winner_min_win_prob: float | None = None
    curve = win_curve.winner_curve(d.win_prob_over_time)
    if curve is not None:
        winner_players = curve.winners
        loser_players = curve.losers
        winner_min_win_prob = win_curve.deepest_deficit(curve)

    return SuperlativeData(
        match_id=d.match_id,
        first_blood=d.first_blood,
        building_first_blood=d.building_first_blood,
        apms=d.apms,
        player_summary=player_summary,
        upgrade_counts={
            player_name: len(upgrades.upgrades)
            for player_name, upgrades in d.upgrade_events.items()
            if upgrades.upgrades
        },
        player_units_killed=_last_per_player("units_killed"),
        player_buildings_killed=_last_per_player("buildings_killed"),
        player_money_collected=d.player_money_collected,
        player_xp_final=_last_per_player("xp"),
        time_to_rank_5=dict(d.time_to_rank_5),
        time_to_search_destroy=dict(d.time_to_search_destroy),
        time_to_hunted=dict(d.time_to_hunted),
        superweapon_launches=dict(launch_counts),
        first_superweapon=first_launch,
        tech_captures=dict(tech_captures),
        winner_players=winner_players,
        loser_players=loser_players,
        winner_min_win_prob=winner_min_win_prob,
    )


async def load_many_superlative_data(
    match_ids: list[int],
    db_manager: DatabaseManager,
    max_concurrent: int = 2,
    chunk_size: int = 10,
) -> list[SuperlativeData]:
    """Load reduced superlative data for many matches in parallel."""
    # Discards each match's details once reduced, and works in chunks, to bound memory.
    # Imported here to break a cycle: match_details depends on this module's
    # SuperlativeData type, and we depend on it for the DB-bound loader.
    from .match_details import load_match_details_threadsafe

    semaphore = asyncio.Semaphore(max_concurrent)

    async def _bounded(match_id: int) -> SuperlativeData | None:
        async with semaphore:
            details = await asyncio.to_thread(
                load_match_details_threadsafe, match_id, db_manager
            )
        if details is None:
            return None
        return superlative_data_from_details(details)

    all_results: list[SuperlativeData] = []
    for i in range(0, len(match_ids), chunk_size):
        chunk = match_ids[i : i + chunk_size]
        chunk_results = await asyncio.gather(*[_bounded(mid) for mid in chunk])
        all_results.extend(r for r in chunk_results if r is not None)
    return all_results


def get_game_count_stats(games: list[MatchInfo], computed_at: date) -> list[Statistic]:
    """Total game counts broken down by format."""
    stats = [
        Statistic(stat_name="Total Games", date_computed=computed_at, value=len(games))
    ]
    for team_size in (2, 3, 4):
        category = f"{team_size}v{team_size}"
        count = sum(
            1
            for g in games
            if g.composition is not None and g.composition.category == category
        )
        if count:
            stats.append(
                Statistic(
                    stat_name=f"{category} Games",
                    date_computed=computed_at,
                    value=count,
                )
            )
    return stats


def _fmt_duration(minutes: float) -> str:
    total_seconds = int(minutes * 60)
    return f"{total_seconds // 60}m {total_seconds % 60:02d}s"


def get_match_duration_extremes(
    games: list[MatchInfo], computed_at: date
) -> list[Statistic]:
    """Longest and shortest complete match for each of 2v2, 3v3, and 4v4."""
    stats: list[Statistic] = []
    for team_size in (2, 3, 4):
        category = f"{team_size}v{team_size}"
        eligible = [
            g
            for g in games
            if g.composition is not None
            and g.composition.category == category
            and not g.incomplete
        ]
        if not eligible:
            continue
        longest = max(eligible, key=lambda g: g.duration_minutes)
        shortest = min(eligible, key=lambda g: g.duration_minutes)
        stats.append(
            Statistic(
                stat_name=f"⏳ Longest {category}",
                date_computed=computed_at,
                value=_fmt_duration(longest.duration_minutes),
                match_id=longest.id,
            )
        )
        stats.append(
            Statistic(
                stat_name=f"⚡ Shortest {category}",
                date_computed=computed_at,
                value=_fmt_duration(shortest.duration_minutes),
                match_id=shortest.id,
            )
        )
    return stats


class ResolvedFirstBlood(NamedTuple):
    """One match's first blood, with its attacker already alias-resolved."""

    data: SuperlativeData
    event: FirstBlood
    attacker: str


def _resolved_first_bloods(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    pick: Callable[[SuperlativeData], FirstBlood | None],
) -> list[ResolvedFirstBlood]:
    """Every match's first blood per `pick`, without excluded players."""
    out: list[ResolvedFirstBlood] = []
    for d in details:
        event = pick(d)
        if event is None:
            continue
        attacker = _resolve_attacker(match_info_by_id, d, event.attacker)
        if not holds_records(attacker):
            continue
        out.append(ResolvedFirstBlood(data=d, event=event, attacker=attacker))
    return out


def _resolve_attacker(
    match_info_by_id: dict[int, MatchInfo], d: SuperlativeData, attacker: str
) -> str:
    match_info = match_info_by_id.get(d.match_id)
    if match_info is None:
        return resolve_player_name(attacker)
    for p in match_info.players:
        if p.name == attacker:
            return resolve_player_name(attacker, p.color)
    return resolve_player_name(attacker)


def _extend_streaks(
    current: dict[str, StreakRecord],
    best: dict[str, StreakRecord],
    name: str,
    game_date: date,
) -> None:
    """Continue ``name``'s run through ``game_date``, keeping their best."""
    prev = current.get(name)
    current[name] = (
        StreakRecord(count=1, start=game_date, end=game_date)
        if prev is None
        else StreakRecord(count=prev.count + 1, start=prev.start, end=game_date)
    )
    streak = current[name]
    if name not in best or streak.count > best[name].count:
        best[name] = streak


def get_win_streak_stats(games: list[MatchInfo], computed_at: date) -> list[Statistic]:
    """Longest win streak, active streak and losing streak, in one pass."""
    sorted_games = sorted(
        (g for g in games if not g.incomplete), key=lambda g: g.timestamp
    )
    current: dict[str, StreakRecord] = {}
    best: dict[str, StreakRecord] = {}
    current_loss: dict[str, StreakRecord] = {}
    best_loss: dict[str, StreakRecord] = {}
    for game in sorted_games:
        game_date = game.date
        # Competitors only: a spectator has won=False, which would count as a loss.
        for player in game.roster().competitors:
            name = resolve_player_name(player.name, player.color)
            if not holds_records(name):
                continue
            if player.won:
                _extend_streaks(current, best, name, game_date)
                current_loss.pop(name, None)
            else:
                _extend_streaks(current_loss, best_loss, name, game_date)
                current.pop(name, None)
    stats: list[Statistic] = []
    if best:
        top_player = max(best, key=lambda n: best[n].count)
        streak = best[top_player]
        stats.append(
            Statistic(
                stat_name=f"🔥 Longest Win Streak ({streak.start} to {streak.end})",
                date_computed=computed_at,
                value=streak.count,
                player=top_player,
            )
        )
    three_months_ago = datetime.now(UTC).date() - timedelta(days=90)
    recent_current = {n: s for n, s in current.items() if s.end >= three_months_ago}
    if recent_current:
        current_leader = max(recent_current, key=lambda n: recent_current[n].count)
        streak = recent_current[current_leader]
        stats.append(
            Statistic(
                stat_name=f"🔥 Longest Current Streak ({streak.start} to {streak.end})",
                date_computed=computed_at,
                value=streak.count,
                player=current_leader,
            )
        )
    if best_loss:
        worst_player = max(best_loss, key=lambda n: best_loss[n].count)
        streak = best_loss[worst_player]
        stats.append(
            Statistic(
                stat_name=(
                    f"🧊 Longest Losing Streak ({streak.start} to {streak.end})"
                ),
                date_computed=computed_at,
                value=streak.count,
                player=worst_player,
            )
        )
    return stats


def get_map_duration_stats(
    games: list[MatchInfo], computed_at: date
) -> list[Statistic]:
    """Maps with the longest and shortest average game duration (min 3 complete games)."""
    map_durations: dict[str, list[float]] = {}
    for g in games:
        if not g.incomplete:
            map_durations.setdefault(g.map, []).append(g.duration_minutes)
    MIN_GAMES = 3
    eligible = {
        m: sum(ds) / len(ds) for m, ds in map_durations.items() if len(ds) >= MIN_GAMES
    }
    if not eligible:
        return []
    longest_map = max(eligible, key=eligible.__getitem__)
    shortest_map = min(eligible, key=eligible.__getitem__)
    return [
        Statistic(
            stat_name="🗺️ Longest Average Game Map",
            date_computed=computed_at,
            value=_fmt_duration(eligible[longest_map]),
            player=map_display_name(longest_map),
        ),
        Statistic(
            stat_name="🗺️ Shortest Average Game Map",
            date_computed=computed_at,
            value=_fmt_duration(eligible[shortest_map]),
            player=map_display_name(shortest_map),
        ),
    ]


def get_calendar_stats(games: list[MatchInfo], computed_at: date) -> list[Statistic]:
    """Busiest single day and longest break between sessions."""
    if not games:
        return []
    stats: list[Statistic] = []
    date_counts: Counter[date] = Counter(g.date for g in games)
    busiest_date, busiest_count = date_counts.most_common(1)[0]
    stats.append(
        Statistic(
            stat_name=f"Most Matches in a Day ({busiest_date})",
            date_computed=computed_at,
            value=busiest_count,
        )
    )
    return stats


# A night shorter than this is a coin flip, not a run.
MIN_GAME_NIGHT_GAMES = 4

# Enough games together that a pair's record is about the pair rather than one
# lucky evening. 48 pairs clear it in the current corpus.
MIN_DUO_GAMES = 20


def get_attendance_stats(games: list[MatchInfo], computed_at: date) -> list[Statistic]:
    """Who turns up most, and the best undefeated game night."""
    played: Counter[str] = Counter()
    per_night: dict[tuple[str, date], list[bool]] = defaultdict(list)
    for g in games:
        for p in g.roster().human_participants:
            name = resolve_player_name(p.name, p.color)
            if not holds_records(name):
                continue
            played[name] += 1
            per_night[(name, g.date)].append(p.won)

    stats: list[Statistic] = []
    if played:
        top_name, top_count = played.most_common(1)[0]
        stats.append(
            Statistic(
                stat_name="📊 Most Games Played",
                date_computed=computed_at,
                value=top_count,
                player=top_name,
            )
        )

    perfect = [
        (len(results), night, name)
        for (name, night), results in per_night.items()
        if len(results) >= MIN_GAME_NIGHT_GAMES and all(results)
    ]
    if perfect:
        # Most wins first; a tie goes to whoever got there first.
        wins, night, name = max(perfect, key=lambda p: (p[0], -p[1].toordinal()))
        stats.append(
            Statistic(
                stat_name=f"🌙 Best Game Night ({night})",
                date_computed=computed_at,
                value=f"{wins}-0",
                player=name,
            )
        )
    return stats


def get_duo_stats(games: list[MatchInfo], computed_at: date) -> list[Statistic]:
    """The teammate pair with the best raw record; not `player_synergy`."""
    pair_results: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for g in games:
        by_team: dict[int, list[tuple[str, bool]]] = defaultdict(list)
        for p in g.roster().human_participants:
            name = resolve_player_name(p.name, p.color)
            if not holds_records(name):
                continue
            by_team[p.team].append((name, p.won))
        for members in by_team.values():
            for i, (a, won) in enumerate(members):
                for b, _ in members[i + 1 :]:
                    pair_results[tuple(sorted((a, b)))].append(won)  # type: ignore[index]

    eligible = {
        pair: results
        for pair, results in pair_results.items()
        if len(results) >= MIN_DUO_GAMES
    }
    if not eligible:
        return []
    best = max(eligible, key=lambda pair: sum(eligible[pair]) / len(eligible[pair]))
    results = eligible[best]
    wins = sum(results)
    return [
        Statistic(
            stat_name=f"🤝 Best Duo ({best[0]} & {best[1]})",
            date_computed=computed_at,
            value=f"{wins}-{len(results) - wins}",
        )
    ]


def get_upset_stats(upsets: list[GameUpset], computed_at: date) -> list[Statistic]:
    """The unlikeliest win, with the winners' pre-game chance."""
    # `upsets` arrives sorted by surprise.
    if not upsets:
        return []
    top = upsets[0]
    winners = " & ".join(top.winner_players)
    favored = " & ".join(top.favored_players)
    return [
        Statistic(
            stat_name=f"🐍 Biggest Upset ({winners} over {favored})",
            date_computed=computed_at,
            value=f"{top.winner_win_prob * 100:.2f}% to win",
            match_id=top.match_id,
        )
    ]


def get_comeback_stats(
    details: list[SuperlativeData], computed_at: date
) -> list[Statistic]:
    """The deepest hole anyone won from, by the win-probability curve."""
    # Names both sides, because the biggest choke is the same match.
    candidates = [
        (d, d.winner_min_win_prob)
        for d in details
        if d.winner_min_win_prob is not None
        and d.winner_players
        and all(holds_records(p) for p in d.winner_players)
    ]
    if not candidates:
        return []
    best, best_prob = min(candidates, key=lambda x: x[1])
    winners = " & ".join(best.winner_players or [])
    losers = " & ".join(best.loser_players or [])
    return [
        Statistic(
            stat_name=f"🔄 Biggest Comeback ({winners} over {losers})",
            date_computed=computed_at,
            value=f"down to {best_prob * 100:.1f}% to win",
            match_id=best.match_id,
        )
    ]


def get_first_blood_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Stats derived from first blood events across all matches."""
    bloods = _resolved_first_bloods(match_info_by_id, details, lambda d: d.first_blood)
    if not bloods:
        return []

    stats: list[Statistic] = []

    fastest = min(bloods, key=lambda b: b.event.atMinute)
    latest = max(bloods, key=lambda b: b.event.atMinute)
    stats.append(
        Statistic(
            stat_name="🩸 Fastest First Blood",
            date_computed=computed_at,
            value=_fmt_duration(fastest.event.atMinute),
            player=fastest.attacker,
            match_id=fastest.data.match_id,
        )
    )
    stats.append(
        Statistic(
            stat_name="Latest First Blood",
            date_computed=computed_at,
            value=_fmt_duration(latest.event.atMinute),
            player=latest.attacker,
            match_id=latest.data.match_id,
        )
    )

    player_counts: Counter[str] = Counter(b.attacker for b in bloods)
    top_player, top_count = player_counts.most_common(1)[0]
    stats.append(
        Statistic(
            stat_name="🩸 Most First Bloods",
            date_computed=computed_at,
            value=top_count,
            player=top_player,
        )
    )

    return stats


def get_building_first_blood_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Fastest building kill and player with most building first bloods."""
    bfbs = _resolved_first_bloods(
        match_info_by_id, details, lambda d: d.building_first_blood
    )
    if not bfbs:
        return []
    stats: list[Statistic] = []
    fastest = min(bfbs, key=lambda b: b.event.atMinute)
    stats.append(
        Statistic(
            stat_name="💥 Fastest Building First Blood",
            date_computed=computed_at,
            value=_fmt_duration(fastest.event.atMinute),
            player=fastest.attacker,
            match_id=fastest.data.match_id,
        )
    )
    player_counts: Counter[str] = Counter(b.attacker for b in bfbs)
    top_player, top_count = player_counts.most_common(1)[0]
    stats.append(
        Statistic(
            stat_name="Most Building First Bloods",
            date_computed=computed_at,
            value=top_count,
            player=top_player,
        )
    )
    return stats


def _fmt_money(amount: int) -> str:
    return f"${amount:,}"


def get_apm_stats(
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Match with the highest average APM, best single-match APM, best career rate."""
    if not details:
        return []

    stats: list[Statistic] = []

    def _avg_apm(d: SuperlativeData) -> float:
        apms = [a.apm for a in d.apms if a.apm > 0 and a.minutes >= 1.0]
        return sum(apms) / len(apms) if apms else 0.0

    best_match, avg = max(((d, _avg_apm(d)) for d in details), key=lambda x: x[1])
    if avg > 0:
        stats.append(
            Statistic(
                stat_name="Highest Average APM Match",
                date_computed=computed_at,
                value=round(avg, 1),
                match_id=best_match.match_id,
            )
        )

    best: ApmRecord | None = None
    player_totals: dict[str, ApmTotals] = {}
    for d in details:
        color_map = {ps.name: ps.color for ps in d.player_summary}
        for a in d.apms:
            if a.minutes >= 3.0 and a.apm > 0:
                resolved = resolve_player_name(
                    a.player_name, color_map.get(a.player_name, "")
                )
                if not holds_records(resolved):
                    continue
                if best is None or a.apm > best.apm:
                    best = ApmRecord(player=resolved, apm=a.apm, match_id=d.match_id)
                prev = player_totals.get(resolved, ApmTotals(0, 0.0, 0))
                player_totals[resolved] = ApmTotals(
                    total_actions=prev.total_actions + a.action_count,
                    total_minutes=prev.total_minutes + a.minutes,
                    game_count=prev.game_count + 1,
                )
    if best is not None:
        stats.append(
            Statistic(
                stat_name="🚀 Highest APM",
                date_computed=computed_at,
                value=round(best.apm, 1),
                player=best.player,
                match_id=best.match_id,
            )
        )

    MIN_GAMES = 5
    eligible = {
        name: t.total_actions / t.total_minutes
        for name, t in player_totals.items()
        if t.game_count >= MIN_GAMES and t.total_minutes > 0
    }
    if eligible:
        top_name = max(eligible, key=eligible.__getitem__)
        stats.append(
            Statistic(
                stat_name="🚀 Highest Average APM Overall",
                date_computed=computed_at,
                value=round(eligible[top_name], 1),
                player=top_name,
            )
        )

    return stats


def _best_player_in_match(
    details: list[SuperlativeData],
    values: Callable[[SuperlativeData], Mapping[str, int]],
) -> PlayerMatchRecord | None:
    best: PlayerMatchRecord | None = None
    for d in details:
        color_map = {ps.name: ps.color for ps in d.player_summary}
        for name, value in values(d).items():
            if value <= 0 or (best is not None and value <= best.value):
                continue
            resolved = resolve_player_name(name, color_map.get(name, ""))
            if holds_records(resolved):
                best = PlayerMatchRecord(
                    player=resolved, value=value, match_id=d.match_id
                )
    return best


def get_activity_stats(
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Most units killed, buildings destroyed and upgrades in one match."""
    # No XP record: it caps at 5,000, so everyone would tie.
    records = [
        ("💀 Most Units Killed in a Match", lambda d: d.player_units_killed),
        ("🏚️ Most Buildings Destroyed in a Match", lambda d: d.player_buildings_killed),
        ("🔬 Most Upgrades in a Match", lambda d: d.upgrade_counts),
    ]
    stats: list[Statistic] = []
    for stat_name, values in records:
        best = _best_player_in_match(details, values)
        if best is not None:
            stats.append(
                Statistic(
                    stat_name=stat_name,
                    date_computed=computed_at,
                    value=best.value,
                    player=best.player,
                    match_id=best.match_id,
                )
            )
    return stats


def _min_candidate(
    current: PlayerMatchRecord | None, value: int, name: str, match_id: int
) -> PlayerMatchRecord | None:
    if value > 0 and (current is None or value < current.value):
        return PlayerMatchRecord(player=name, value=value, match_id=match_id)
    return current


def get_fastest_rank_5_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Fastest player ever to reach generals rank 5 in a single match."""
    fastest: tuple[SuperlativeData, str, float] | None = None
    for d in details:
        for name, minute in d.time_to_rank_5.items():
            resolved = _resolve_attacker(match_info_by_id, d, name)
            if not holds_records(resolved):
                continue
            if fastest is None or minute < fastest[2]:
                fastest = (d, resolved, minute)
    if fastest is None:
        return []
    return [
        Statistic(
            stat_name="🎖️ Fastest to Rank 5",
            date_computed=computed_at,
            value=_fmt_duration(fastest[2]),
            player=fastest[1],
            match_id=fastest[0].match_id,
        )
    ]


def get_fastest_search_destroy_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Fastest activation of USA Search & Destroy battle plan in a single match."""
    fastest: tuple[SuperlativeData, str, float] | None = None
    for d in details:
        for name, minute in d.time_to_search_destroy.items():
            resolved = _resolve_attacker(match_info_by_id, d, name)
            if not holds_records(resolved):
                continue
            if fastest is None or minute < fastest[2]:
                fastest = (d, resolved, minute)
    if fastest is None:
        return []
    return [
        Statistic(
            stat_name="🎯 Fastest Search & Destroy",
            date_computed=computed_at,
            value=_fmt_duration(fastest[2]),
            player=fastest[1],
            match_id=fastest[0].match_id,
        )
    ]


class HuntedOccurrence(NamedTuple):
    """One player going hunted in one match, alias-resolved."""

    data: SuperlativeData
    player: str
    at_minute: float


def _hunted_occurrences(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
) -> list[HuntedOccurrence]:
    """Every (player, match) where the player went hunted, once per match."""
    out: list[HuntedOccurrence] = []
    for d in details:
        for raw_name, minute in d.time_to_hunted.items():
            resolved = _resolve_attacker(match_info_by_id, d, raw_name)
            if not holds_records(resolved):
                continue
            out.append(HuntedOccurrence(data=d, player=resolved, at_minute=minute))
    return out


def get_hunted_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Who most often runs out of dozers with no way to build one."""
    occurrences = _hunted_occurrences(match_info_by_id, details)
    if not occurrences:
        return []

    stats: list[Statistic] = []

    player_counts: Counter[str] = Counter(o.player for o in occurrences)
    top_player, top_count = player_counts.most_common(1)[0]
    stats.append(
        Statistic(
            stat_name="🚜 Most Hunted",
            date_computed=computed_at,
            value=top_count,
            player=top_player,
        )
    )

    return stats


def get_superweapon_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Most base-superweapon launches in one match, and the earliest ever."""
    # Only `BASE_SUPERWEAPON_LAUNCHES`; about half of matches have any.
    most: PlayerMatchRecord | None = None
    earliest: tuple[SuperlativeData, str, SuperweaponLaunch] | None = None
    for d in details:
        for raw_name, count in d.superweapon_launches.items():
            resolved = _resolve_attacker(match_info_by_id, d, raw_name)
            if not holds_records(resolved):
                continue
            if most is None or count > most.value:
                most = PlayerMatchRecord(
                    player=resolved, value=count, match_id=d.match_id
                )
        for raw_name, launch in d.first_superweapon.items():
            resolved = _resolve_attacker(match_info_by_id, d, raw_name)
            if not holds_records(resolved):
                continue
            if earliest is None or launch.at_minute < earliest[2].at_minute:
                earliest = (d, resolved, launch)

    stats: list[Statistic] = []
    if most is not None:
        stats.append(
            Statistic(
                stat_name="☢️ Most Superweapons Launched",
                date_computed=computed_at,
                value=most.value,
                player=most.player,
                match_id=most.match_id,
            )
        )
    if earliest is not None:
        data, player, launch = earliest
        stats.append(
            Statistic(
                stat_name=f"☢️ Fastest Superweapon Launch ({launch.weapon})",
                date_computed=computed_at,
                value=_fmt_duration(launch.at_minute),
                player=player,
                match_id=data.match_id,
            )
        )
    return stats


def get_tech_capture_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Most tech buildings (oil derricks, hospitals, …) captured in one match."""
    best: PlayerMatchRecord | None = None
    for d in details:
        for raw_name, count in d.tech_captures.items():
            resolved = _resolve_attacker(match_info_by_id, d, raw_name)
            if not holds_records(resolved):
                continue
            if best is None or count > best.value:
                best = PlayerMatchRecord(
                    player=resolved, value=count, match_id=d.match_id
                )
    if best is None:
        return []
    return [
        Statistic(
            stat_name="🛢️ Most Tech Captures",
            date_computed=computed_at,
            value=best.value,
            player=best.player,
            match_id=best.match_id,
        )
    ]


@dataclass(slots=True)
class _XpTotals:
    xp: int = 0
    minutes: float = 0.0
    games: int = 0


def get_xp_rate_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """The highest XP-per-minute across all matches."""
    # Needs MIN_GAMES and enough play time, so one short match can't win.
    MIN_GAMES = 5
    MIN_MINUTES = 30.0
    totals: dict[str, _XpTotals] = {}
    for d in details:
        match_info = match_info_by_id.get(d.match_id)
        if match_info is None or match_info.duration_minutes <= 0:
            continue
        for name, xp in d.player_xp_final.items():
            if xp <= 0:
                continue
            resolved = _resolve_attacker(match_info_by_id, d, name)
            if not holds_records(resolved):
                continue
            entry = totals.setdefault(resolved, _XpTotals())
            entry.xp += xp
            entry.minutes += match_info.duration_minutes
            entry.games += 1
    eligible = {
        name: t.xp / t.minutes
        for name, t in totals.items()
        if t.games >= MIN_GAMES and t.minutes >= MIN_MINUTES
    }
    if not eligible:
        return []
    top = max(eligible, key=eligible.__getitem__)
    return [
        Statistic(
            stat_name="⭐ Highest XP Rate (per minute)",
            date_computed=computed_at,
            value=round(eligible[top], 1),
            player=top,
        )
    ]


# A shorter win is often a rage-quit, which says nothing about efficiency.
MIN_EFFICIENCY_MINUTES = 10.0


def get_efficiency_stats(
    match_info_by_id: dict[int, MatchInfo],
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Fewest units, fewest buildings and least money spent in a complete win."""
    best_units: PlayerMatchRecord | None = None
    best_buildings: PlayerMatchRecord | None = None
    best_money: PlayerMatchRecord | None = None

    for d in details:
        match_info = match_info_by_id.get(d.match_id)
        if match_info is None or match_info.incomplete:
            continue
        if match_info.duration_minutes < MIN_EFFICIENCY_MINUTES:
            continue
        for ps in d.player_summary:
            if not ps.won:
                continue
            name = resolve_player_name(ps.name, ps.color)
            if not holds_records(name):
                continue
            best_units = _min_candidate(
                best_units,
                ps.units_created_count,
                name,
                d.match_id,
            )
            best_buildings = _min_candidate(
                best_buildings,
                ps.buildings_built_count,
                name,
                d.match_id,
            )
            best_money = _min_candidate(best_money, ps.money_spent, name, d.match_id)

    stats: list[Statistic] = []
    if best_units:
        stats.append(
            Statistic(
                stat_name="Fewest Units to Win",
                date_computed=computed_at,
                value=best_units.value,
                player=best_units.player,
                match_id=best_units.match_id,
            )
        )
    if best_buildings:
        stats.append(
            Statistic(
                stat_name="Fewest Buildings to Win",
                date_computed=computed_at,
                value=best_buildings.value,
                player=best_buildings.player,
                match_id=best_buildings.match_id,
            )
        )
    if best_money:
        stats.append(
            Statistic(
                stat_name="Least Money to Win",
                date_computed=computed_at,
                value=_fmt_money(best_money.value),
                player=best_money.player,
                match_id=best_money.match_id,
            )
        )
    return stats


def get_money_stats(
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Most money one player spent in one match."""
    # No "least spent": the low values are replays where `moneySpent` is missing.
    best = _best_player_in_match(
        details, lambda d: {ps.name: ps.money_spent for ps in d.player_summary}
    )
    if best is None:
        return []
    return [
        Statistic(
            stat_name="💰 Most Money Spent in a Match",
            date_computed=computed_at,
            value=_fmt_money(best.value),
            player=best.player,
            match_id=best.match_id,
        ),
    ]


def get_player_money_stats(
    details: list[SuperlativeData],
    computed_at: date,
) -> list[Statistic]:
    """Top 3 players by career money collected; spending ranks the same."""
    player_collected: Counter[str] = Counter()

    for d in details:
        color_map = {ps.name: ps.color for ps in d.player_summary}
        for player_name, amount in d.player_money_collected.items():
            resolved = resolve_player_name(player_name, color_map.get(player_name, ""))
            if not holds_records(resolved):
                continue
            player_collected[resolved] += amount

    MEDALS = ["🥇", "🥈", "🥉"]
    return [
        Statistic(
            stat_name=f"💰 Most Money Collected {MEDALS[i]}",
            date_computed=computed_at,
            value=_fmt_money(amount),
            player=name,
        )
        for i, (name, amount) in enumerate(player_collected.most_common(3))
    ]


def get_monthly_stats(
    games: list[MatchInfo],
    daily_changes: dict[str, list[RatingDailyChange]],
    computed_at: date,
) -> list[Statistic]:
    """Best/worst W-L record and biggest rating swing over the last 30 days."""
    thirty_days_ago = computed_at - timedelta(days=30)
    recent_games = [g for g in games if g.date >= thirty_days_ago]

    wl: dict[str, tuple[int, int]] = {}
    for g in recent_games:
        # Competitors only, for the same reason as get_win_streak_stats: a
        # spectator's slot has won=False and would book them a loss.
        for p in g.roster().competitors:
            name = resolve_player_name(p.name, p.color)
            if not holds_records(name):
                continue
            w, l = wl.get(name, (0, 0))
            wl[name] = (w + 1, l) if p.won else (w, l + 1)

    MIN_GAMES = 5
    eligible_wl = {n: (w, l) for n, (w, l) in wl.items() if w + l >= MIN_GAMES}

    stats: list[Statistic] = []

    if eligible_wl:
        best = max(eligible_wl, key=lambda n: eligible_wl[n][0] / sum(eligible_wl[n]))
        worst = min(eligible_wl, key=lambda n: eligible_wl[n][0] / sum(eligible_wl[n]))
        bw, bl = eligible_wl[best]
        ww, worst_losses = eligible_wl[worst]
        stats.append(
            Statistic(
                stat_name="🔥 Best Record (30d)",
                date_computed=computed_at,
                value=f"{bw}-{bl}",
                player=best,
            )
        )
        stats.append(
            Statistic(
                stat_name="❄️ Worst Record (30d)",
                date_computed=computed_at,
                value=f"{ww}-{worst_losses}",
                player=worst,
            )
        )

    monthly_deltas: dict[str, float] = {
        name: sum(c.delta for c in changes if c.date >= thirty_days_ago)
        for name, changes in daily_changes.items()
        if holds_records(name)
    }
    monthly_deltas = {n: d for n, d in monthly_deltas.items() if d != 0.0}

    if monthly_deltas:
        biggest_gain = max(monthly_deltas, key=monthly_deltas.__getitem__)
        biggest_drop = min(monthly_deltas, key=monthly_deltas.__getitem__)
        stats.append(
            Statistic(
                stat_name="📈 Biggest Rating Gain (30d)",
                date_computed=computed_at,
                value=round(monthly_deltas[biggest_gain] * 10),
                player=biggest_gain,
            )
        )
        stats.append(
            Statistic(
                stat_name="📉 Biggest Rating Drop (30d)",
                date_computed=computed_at,
                value=round(monthly_deltas[biggest_drop] * 10),
                player=biggest_drop,
            )
        )

    return stats


class _GroupResult(NamedTuple):
    stats: list[Statistic]
    failed: str | None


class SuperlativeComputation(NamedTuple):
    """Records plus the producers that raised, so a caller can refuse to publish."""

    superlatives: Superlatives
    failed_groups: tuple[str, ...]


def _safe_compute(fn: Callable[..., list[Statistic]], *args: object) -> _GroupResult:
    # One bad producer must not sink the other 22, but the caller still has to
    # learn it happened - an empty group is indistinguishable from a real one.
    try:
        return _GroupResult(fn(*args), None)
    except Exception:
        logger.exception("error computing superlative stat group", group=fn.__name__)
        return _GroupResult([], fn.__name__)


def get_superlatives(
    games: list[MatchInfo],
    details: list[SuperlativeData] | None = None,
    ratings: RatingsAndCounts | None = None,
) -> SuperlativeComputation:
    """Every record, from the corpus plus whatever derived inputs are available."""
    # Never read `ordinal_high`/`ordinal_low`: rating levels are private.
    computed_at = datetime.now(UTC).date()
    match_info_by_id = {g.id: g for g in games}

    producers: list[tuple[Callable[..., list[Statistic]], tuple[object, ...]]] = [
        (get_game_count_stats, (games, computed_at)),
        (get_win_streak_stats, (games, computed_at)),
        (get_map_duration_stats, (games, computed_at)),
        (get_match_duration_extremes, (games, computed_at)),
        (get_calendar_stats, (games, computed_at)),
        (get_attendance_stats, (games, computed_at)),
        (get_duo_stats, (games, computed_at)),
    ]
    if ratings is not None:
        producers += [
            (get_monthly_stats, (games, ratings.daily_changes, computed_at)),
            (get_upset_stats, (ratings.upsets, computed_at)),
        ]
    if details:
        producers += [
            (get_first_blood_stats, (match_info_by_id, details, computed_at)),
            (get_building_first_blood_stats, (match_info_by_id, details, computed_at)),
            (get_apm_stats, (details, computed_at)),
            (get_comeback_stats, (details, computed_at)),
            (get_money_stats, (details, computed_at)),
            (get_player_money_stats, (details, computed_at)),
            (get_activity_stats, (details, computed_at)),
            (get_efficiency_stats, (match_info_by_id, details, computed_at)),
            (get_fastest_rank_5_stats, (match_info_by_id, details, computed_at)),
            (
                get_fastest_search_destroy_stats,
                (match_info_by_id, details, computed_at),
            ),
            (get_hunted_stats, (match_info_by_id, details, computed_at)),
            (get_xp_rate_stats, (match_info_by_id, details, computed_at)),
            (get_superweapon_stats, (match_info_by_id, details, computed_at)),
            (get_tech_capture_stats, (match_info_by_id, details, computed_at)),
        ]

    results = [_safe_compute(fn, *args) for fn, args in producers]
    return SuperlativeComputation(
        superlatives=Superlatives(
            stats=[stat for result in results for stat in result.stats],
            computed_at=computed_at,
        ),
        failed_groups=tuple(r.failed for r in results if r.failed is not None),
    )
