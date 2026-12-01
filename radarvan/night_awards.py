"""Battle-plan awards of the night: enemy value destroyed, split by whose base it died in."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date
from typing import NamedTuple, get_args

from .api_types import (
    AwardKind,
    AwardStanding,
    GameNightAwards,
    KillEventOutput,
    MapEventOutput,
    MatchInfo,
    NightAward,
)
from .game_night import games_needed
from .player_ids import resolve_player_name
from .repositories.details import AwardData

# Tuned on real team games: allied home bases sit ~950 apart, and half of all
# structures go up within ~500 of a player's first ones.
HOME_RADIUS = 700.0
BASE_REACH = 300.0
HOME_SEED = 3

MIN_GAMES = 3
# Below this an award is a stray kill, not a role: left unawarded.
MIN_VALUE_PER_GAME = 1000.0
MIN_NIGHT_FRACTION = 0.5
# The winner and two runners-up.
LEADERS = 3

KINDS: tuple[AwardKind, ...] = get_args(AwardKind)


class _BaseStructure(NamedTuple):
    owner: str
    at_minute: float
    x: float
    y: float


def _home_bases(builds: list[MapEventOutput]) -> list[_BaseStructure]:
    """Each player's structures near their first few; forward bunkers and expansions are left out."""
    by_owner: defaultdict[str, list[MapEventOutput]] = defaultdict(list)
    for b in sorted(builds, key=lambda b: b.at_minute):
        by_owner[b.player_name].append(b)
    out: list[_BaseStructure] = []
    for owner, built in by_owner.items():
        seed = built[:HOME_SEED]
        home = (
            statistics.median(b.x for b in seed),
            statistics.median(b.y for b in seed),
        )
        out.extend(
            _BaseStructure(owner, b.at_minute, b.x, b.y)
            for b in built
            if math.dist(home, (b.x, b.y)) <= HOME_RADIUS
        )
    return out


def _base_owner(kill: KillEventOutput, bases: list[_BaseStructure]) -> str | None:
    reach = BASE_REACH**2
    nearest = min(
        (
            ((s.x - kill.x) ** 2 + (s.y - kill.y) ** 2, s.owner)
            for s in bases
            if s.at_minute <= kill.at_minute
        ),
        default=(math.inf, None),
    )
    return nearest[1] if nearest[0] <= reach else None


def zone_values(match: MatchInfo, data: AwardData) -> dict[str, dict[AwardKind, int]]:
    """Enemy value each human destroyed per award zone, keyed by resolved name."""
    roster = match.roster()
    team_of = {s.name: s.team for s in roster.participants}
    humans = {
        h.name: resolve_player_name(h.name, h.color) for h in roster.human_participants
    }
    bases = _home_bases([b for b in data.builds if b.player_name in team_of])
    out: dict[str, dict[AwardKind, int]] = {
        name: dict.fromkeys(KINDS, 0) for name in humans.values()
    }
    for kill in data.kill_events:
        killer, victim = kill.killer_player, kill.victim_player
        if killer not in humans or victim not in team_of:
            continue
        if team_of[killer] == team_of[victim]:
            continue
        owner = _base_owner(kill, bases)
        if owner is None:
            continue
        if owner == killer:
            kind: AwardKind = "hold_the_line"
        elif team_of[owner] == team_of[killer]:
            kind = "search_and_destroy"
        else:
            kind = "bombardment"
        out[humans[killer]][kind] += kill.value
    return out


class ScoredGame(NamedTuple):
    match_id: int
    values: dict[str, dict[AwardKind, int]]


def judge(night: date, counted: int, games: list[ScoredGame]) -> GameNightAwards:
    """Rank eligible players by average value per game in each zone."""
    played: defaultdict[str, list[ScoredGame]] = defaultdict(list)
    for g in games:
        for name in g.values:
            played[name].append(g)
    needed = games_needed(counted, MIN_GAMES, MIN_NIGHT_FRACTION)
    eligible = {name: gs for name, gs in played.items() if len(gs) >= needed}

    def leaders(kind: AwardKind) -> list[AwardStanding]:
        rows = [
            AwardStanding(
                name=name,
                value_per_game=sum(g.values[name][kind] for g in gs) / len(gs),
                best_match_id=max(gs, key=lambda g: g.values[name][kind]).match_id,
            )
            for name, gs in eligible.items()
        ]
        return sorted(
            (r for r in rows if r.value_per_game >= MIN_VALUE_PER_GAME),
            key=lambda r: (-r.value_per_game, r.name),
        )[:LEADERS]

    return GameNightAwards(
        night=night,
        awards=[NightAward(kind=k, leaders=leaders(k)) for k in KINDS],
    )
