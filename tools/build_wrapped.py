#!/usr/bin/env python
"""Computes each player's Wrapped and writes radarvan/wrapped_data/<year>/<player>.json.

    uv run python tools/build_wrapped.py

Reads the database in .env and the dev API on :8000 (for the bracket). Counts
team games and tournament 1v1s only. Commander types and special cards are
written by hand below: re-read them after every rerun.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import groupby
from typing import NamedTuple

from dotenv import load_dotenv

load_dotenv()

from radarvan import cache, player_rating, player_synergy, win_curve, wrapped  # noqa: E402
from radarvan.api_types import (  # noqa: E402
    General,
    MatchDetails,
    MatchInfo,
    PlayerWrapped,
    WrappedCard,
    WrappedGuess,
    WrappedRow,
)
from radarvan.dependencies import db_manager  # noqa: E402
from radarvan.game_night import decided_team_game  # noqa: E402
from radarvan.match_details import load_match_details_threadsafe  # noqa: E402
from radarvan.mvp import DEFAULTS as MVP_RULE  # noqa: E402
from radarvan.night_awards import zone_values  # noqa: E402
from radarvan.player_ids import resolve_player_name  # noqa: E402
from radarvan.queries import mvp as mvp_queries  # noqa: E402
from radarvan.queries import night_awards as award_queries  # noqa: E402
from radarvan.replay_files import map_display_name  # noqa: E402
from radarvan.repositories.details import AwardData  # noqa: E402

# Everyone who has logged in, plus the two regulars who haven't yet.
PLAYERS = (
    "Modus",
    "OneThree111",
    "Skip",
    "Gorn",
    "Syn",
    "WildCard",
    "Pancake",
    "Neo",
    "Tytan",
    "CoreDawg",
)
API = "http://localhost:8000"

# Win rates are ranked after adding this many games at the player's own average,
# so a 4-0 doesn't beat a 30-15.
PRIOR_GAMES = 10
MIN_GENERAL_GAMES = 8
MIN_MAP_GAMES = 5
MIN_OPPONENT_GAMES = 15
MIN_COMEBACK_MINUTES = 10
# Fired from a building or a unit rather than bought with a generals point.
NOT_GENERALS_POWERS = {
    "Neutron Missile",
    "Particle Uplink Cannon",
    "Radar Van Scan",
    "Scud Storm",
    "Spy Satellite",
}
ECONOMY_UNITS = ("Worker", "Dozer", "SupplyTruck", "Chinook")

GENERAL_NAMES = {
    General.USA: "USA",
    General.AIR: "Air Force",
    General.LASER: "Laser",
    General.SUPER: "Superweapon",
    General.CHINA: "China",
    General.NUKE: "Nuke",
    General.TANK: "Tank",
    General.INFANTRY: "Infantry",
    General.GLA: "GLA",
    General.TOXIN: "Toxin",
    General.STEALTH: "Stealth",
    General.DEMO: "Demolition",
}

# Where the object's own name isn't what players call it.
OBJECT_NAMES = {
    "InfantryAngryMobNexus": "Angry Mob",
    "InfantryMiniGunner": "Minigunner",
    "InfantryRedguard": "Red Guard",
    "JetMIG": "MiG",
    "TankBattleMaster": "Battlemaster",
    "TankDragon": "Dragon Tank",
    "TankECM": "ECM Tank",
    "TankGattling": "Gattling Tank",
    "TankOverlordGattlingCannon": "Gattling Overlord",
    "VehicleMedic": "Ambulance",
    "FakeGLABlackMarket": "Fake Black Market",
    "VehicleNukeLauncher": "Nuke Cannon",
    "NeutronMissile": "Nuclear Missile",
    "Upgrade_AmericaBattleDrone": "Battle Drone",
    "Upgrade_AmericaHellfireDrone": "Hellfire Drone",
    "Upgrade_AmericaScoutDrone": "Scout Drone",
    "Upgrade_ChinaEMPMines": "EMP Mines",
    "Upgrade_ChinaMines": "Mines",
    "Upgrade_GLACamoNetting": "Camo Netting",
}


def canonical(raw: str) -> str:
    """One name per object: general, campaign and map-script variants merged."""
    return re.sub(r"^(?!Upgrade_)(?:[A-Za-z]+_)+(?=China|America|GLA|Fake)", "", raw)


def object_name(raw: str) -> str:
    raw = canonical(raw)
    if raw in OBJECT_NAMES:
        return OBJECT_NAMES[raw]
    name = re.sub(r"^(Upgrade_)?(China|America|GLA)", "", raw)
    if name in OBJECT_NAMES:
        return OBJECT_NAMES[name]
    name = re.sub(r"^(Infantry|Vehicle|Tank|Jet)(?=[A-Z])", "", name)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def plural(noun: str) -> str:
    return noun if noun.endswith(("s", "ing")) else f"{noun}s"


def money(value: float) -> str:
    if value >= 1e6:
        return f"${value / 1e6:.1f}M"
    return f"${value / 1e3:.0f}K"


# Map names are stored lowercase; these read wrong when capitalized word by word.
MAP_NAMES = {"td nobugscars": "TD NoBugsCars", "defcon6": "Defcon 6"}


def clean_map(name: str) -> str:
    name = re.sub(r"\[[^\]]*\]\s*", "", map_display_name(name))
    name = re.sub(r"\s+(zh\s+)?v\d+$", "", name, flags=re.IGNORECASE).strip()
    return MAP_NAMES.get(name.lower(), name.title())


def join(names: Iterable[str]) -> str:
    *rest, last = names
    return f"{', '.join(rest)} and {last}" if rest else last


def day(d: date | datetime) -> str:
    return f"{d:%B} {d.day}"


@dataclass(frozen=True)
class Appearance:
    """One player's side of one counted game."""

    game: MatchInfo
    general: General
    won: bool
    allies: frozenset[str]
    foes: frozenset[str]
    foe_generals: frozenset[General]
    units: Counter[str] = field(default_factory=Counter)
    # Units, buildings and upgrades together.
    built: Counter[str] = field(default_factory=Counter)
    dealt: Counter[str] = field(default_factory=Counter)
    taken: Counter[str] = field(default_factory=Counter)
    powers: Counter[str] = field(default_factory=Counter)
    spent: int = 0
    destroyed: int = 0
    # Whole-game totals of every habit we compare players on.
    habits: dict[str, float] = field(default_factory=dict)
    # The winners' lowest win probability.
    low: float | None = None

    @property
    def is_team_game(self) -> bool:
        return bool(self.allies)


def counts(game: MatchInfo) -> bool:
    if game.winning_team <= 0 or game.date.year != wrapped.YEAR:
        return False
    comp = game.composition
    return comp is not None and (
        not comp.is_1v1 or player_rating.is_tournament_1v1(game)
    )


def merged(objects: dict[str, int]) -> Counter[str]:
    out: Counter[str] = Counter()
    for name, count in objects.items():
        # Neutral map buildings are logged as built by whoever takes them.
        if re.match(r"(Upgrade_)?(Fake)?(China|America|GLA)", canonical(name)):
            out[canonical(name)] += count
    return out


def habits_of(
    details: MatchDetails, raw: str, zones: dict[str, int]
) -> dict[str, float]:
    summary = next(p for p in details.player_summary if p.Name == raw)
    out: dict[str, float] = dict(zones)
    if summary.Academy:
        out |= summary.Academy.model_dump()
    for source in ("oil_derrick", "black_market", "hacker", "crate"):
        series = details.income_by_source.get(source, {})
        out[source] = max((row.get(raw, 0) for row in series.values()), default=0)
    out["actions"] = next(
        (a.action_count for a in details.apms if a.player_name == raw), 0
    )
    out["spent"] = details.player_money_spent.get(raw, 0)
    out["units"] = sum(u.Count for u in summary.UnitsCreated.values())
    return out


def appearances(game: MatchInfo) -> dict[str, Appearance]:
    roster = game.roster()
    details = load_match_details_threadsafe(game.id, db_manager)
    humans = {
        h.name: resolve_player_name(h.name, h.color) for h in roster.human_participants
    }
    zones: dict[str, dict[str, int]] = {}
    if details and details.kill_events:
        builds = [e for e in details.map_events if e.kind == "build"]
        zones = {
            name: dict(z)
            for name, z in zone_values(
                game, AwardData(kill_events=details.kill_events, builds=builds)
            ).items()
        }
    curve = win_curve.winner_curve(details.win_prob_over_time) if details else None
    out = {}
    for me in roster.human_participants:
        name = humans[me.name]
        if name not in PLAYERS or not me.has_known_general:
            continue
        foes = [p for p in roster.participants if p.team != me.team]
        seen = Appearance(
            game=game,
            general=General(me.general),
            won=me.won,
            allies=frozenset(
                resolve_player_name(p.name, p.color)
                for p in roster.participants
                if p.team == me.team and p is not me
            ),
            foes=frozenset(humans[p.name] for p in foes if p.name in humans),
            foe_generals=frozenset(
                General(p.general) for p in foes if p.has_known_general
            ),
            low=min(curve.probs) if curve else None,
        )
        summary = (
            next((p for p in details.player_summary if p.Name == me.name), None)
            if details
            else None
        )
        if details and summary:
            units = merged({k: v.Count for k, v in summary.UnitsCreated.items()})
            # A GLA fake turning real is logged as an upgrade of its own.
            others = merged(
                {k: v.Count for k, v in summary.BuildingsBuilt.items()}
                | {
                    k: v.Count
                    for k, v in summary.UpgradesBuilt.items()
                    if "Become" not in k
                }
            )
            dealt: Counter[str] = Counter()
            taken: Counter[str] = Counter()
            for k in details.kill_events:
                if k.killer_player == k.victim_player:
                    continue
                if k.killer_player == me.name:
                    dealt[canonical(k.killer)] += k.value
                if k.victim_player == me.name:
                    taken[canonical(k.killer)] += k.value
            powers: Counter[str] = Counter()
            for p in details.powers.players if details.powers else []:
                if p.player_name == name:
                    for use in p.uses:
                        if use.name not in NOT_GENERALS_POWERS:
                            powers[use.name] += use.count
            seen = Appearance(
                **{
                    **seen.__dict__,
                    "units": units,
                    "built": units + others,
                    "dealt": dealt,
                    "taken": taken,
                    "powers": powers,
                    "spent": details.player_money_spent.get(me.name, 0),
                    "destroyed": sum(
                        v.TotalSpent
                        for d in (summary.UnitsDestroyed, summary.BuildingsDestroyed)
                        for v in d.values()
                    ),
                    "habits": habits_of(details, me.name, zones.get(name, {})),
                }
            )
        out[name] = seen
    return out


class Record(NamedTuple):
    wins: int
    games: int

    def __str__(self) -> str:
        return f"{self.wins}–{self.games - self.wins}"


type Year = dict[str, list[Appearance]]


def tally[K](
    mine: list[Appearance], keys: Callable[[Appearance], Iterable[K]]
) -> dict[K, Record]:
    out: dict[K, Record] = defaultdict(lambda: Record(0, 0))
    for a in mine:
        for k in keys(a):
            out[k] = Record(out[k].wins + a.won, out[k].games + 1)
    return out


def ranked[K](
    records: dict[K, Record], mine: list[Appearance], least: int
) -> list[tuple[K, Record]]:
    """Best win rate first, shrunk toward the player's own average."""
    base = sum(a.won for a in mine) / len(mine)
    eligible = [(k, r) for k, r in records.items() if r.games >= least]
    return sorted(
        eligible,
        key=lambda kr: -(kr[1].wins + PRIOR_GAMES * base) / (kr[1].games + PRIOR_GAMES),
    )


class Use(NamedTuple):
    total: int
    # Against what the others would have done.
    ratio: float


class Overused(NamedTuple):
    name: str
    total: int
    ratio: float


class Partner(NamedTuple):
    name: str
    record: str
    why: str


def overuse(
    year: Year, player: str, of: Callable[[Appearance], Counter[str]]
) -> dict[str, Use]:
    """{object: (my total, my total / what the others would have built or used)}.

    Expectations come from the other players' per-game rate on the same general,
    so being dealt a general often doesn't count as a habit.
    """
    games = Counter(a.general for a in year[player])
    mine: Counter[str] = Counter()
    for a in year[player]:
        mine.update(of(a))
    peer_games: Counter[General] = Counter()
    peer_total: dict[General, Counter[str]] = defaultdict(Counter)
    for name, seen in year.items():
        if name == player:
            continue
        for a in seen:
            peer_games[a.general] += 1
            peer_total[a.general].update(of(a))
    out = {}
    for obj, total in mine.items():
        expected = sum(
            peer_total[g][obj] / max(1, peer_games[g]) * n for g, n in games.items()
        )
        out[obj] = Use(total, (total + 3) / (expected + 3))
    return out


type Habits = dict[str, dict[str, Use]]


def most_overused(rates: Habits, player: str, least: int) -> Overused | None:
    """What they do most beyond the others, among the things they lead the group in."""
    leads = [
        Overused(obj, use.total, use.ratio)
        for obj, use in rates[player].items()
        if use.total >= least
        and use.ratio >= 1.3
        and use.ratio == max(r[obj].ratio for r in rates.values() if obj in r)
    ]
    return max(leads, key=lambda o: o.ratio, default=None)


def similar(year: Year) -> dict[str, str]:
    """Who plays most like each player, if the answer holds in both halves of the year."""

    def closest(nights: set[date]) -> dict[str, list[str]]:
        rates: dict[str, dict[str, float]] = defaultdict(dict)
        for name, seen in year.items():
            team = [
                a for a in seen if a.is_team_game and a.habits and a.game.date in nights
            ]
            minutes = sum(a.game.duration_minutes for a in team)
            for habit in {h for a in team for h in a.habits}:
                rates[habit][name] = sum(a.habits.get(habit, 0) for a in team) / minutes
        vectors: dict[str, dict[str, float]] = defaultdict(dict)
        for habit, by_player in rates.items():
            spread = statistics.pstdev(by_player.values())
            if spread:
                mean = statistics.fmean(by_player.values())
                for name, rate in by_player.items():
                    vectors[name][habit] = (rate - mean) / spread

        def cosine(a: str, b: str) -> float:
            shared = vectors[a].keys() & vectors[b].keys()
            dot = sum(vectors[a][h] * vectors[b][h] for h in shared)
            return dot / (
                math.hypot(*vectors[a].values()) * math.hypot(*vectors[b].values())
            )

        return {
            name: sorted(
                (o for o in PLAYERS if o != name and cosine(name, o) > 0.1),
                key=lambda o: -cosine(name, o),
            )[:3]
            for name in PLAYERS
        }

    nights = sorted({a.game.date for seen in year.values() for a in seen})
    first, second = closest(set(nights[::2])), closest(set(nights[1::2]))
    overall = closest(set(nights))
    return {
        name: pick
        for name in PLAYERS
        if (
            pick := next(
                (o for o in overall[name] if o in first[name] and o in second[name]),
                None,
            )
        )
    }


def partners(games: list[MatchInfo], year: Year) -> dict[str, Partner]:
    ids = {a.game.id for seen in year.values() for a in seen if a.is_team_game}
    # (wins, expected wins, variance)
    pairs: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for row in player_synergy.pregame_expectations(games):
        if row.match_id not in ids:
            continue
        for team, p, won in zip(
            row.teams, row.probabilities, row.outcomes, strict=True
        ):
            for a in team:
                for b in team:
                    if a != b:
                        pairs[a, b][0] += won
                        pairs[a, b][1] += p
                        pairs[a, b][2] += p * (1 - p)
    out = {}
    for name, seen in year.items():
        records = tally(
            [a for a in seen if a.is_team_game], lambda a: a.allies & set(PLAYERS)
        )
        extra = {
            b: won - p
            for (a, b), (won, p, _) in pairs.items()
            if a == name and b in PLAYERS
        }
        surprise = {
            b: extra[b] / math.sqrt(pairs[name, b][2]) for b in extra if extra[b] >= 4
        }
        if surprise:
            best = max(surprise, key=lambda b: surprise[b])
            out[name] = Partner(
                best,
                str(records[best]),
                f"About {extra[best]:.0f} more wins together than the pregame odds expected.",
            )
        else:
            winning = {b: r for b, r in records.items() if r.wins * 2 > r.games}
            best = max(winning, key=lambda b: winning[b].games)
            out[name] = Partner(
                best,
                str(winning[best]),
                "Your most frequent teammate with a winning record.",
            )
    return out


def guess(question: str, answer: str, others: Iterable[str]) -> WrappedGuess:
    # Sorted, so the answer's position gives nothing away.
    return WrappedGuess(
        question=question, options=sorted([answer, *list(others)[:3]]), answer=answer
    )


def bars(
    values: list[tuple[str, float]], show: Callable[[float], str]
) -> list[WrappedRow]:
    top = max(v for _, v in values)
    return [
        WrappedRow(label=k, value=show(v), share=round(v / top, 3)) for k, v in values
    ]


# --- Written by hand: one habit that is unmistakably theirs ---------------------


class Group(NamedTuple):
    year: Year
    built: Habits
    powers: Habits
    predictions: dict[str, tuple[int, int]]

    def total(self, player: str, obj: str) -> int:
        return sum(a.built[obj] for a in self.year[player])

    def share(self, player: str, obj: str) -> str:
        everyone = sum(self.total(p, obj) for p in PLAYERS)
        return f"{self.total(player, obj) / everyone:.0%}"

    def habit(self, player: str, habit: str) -> float:
        return sum(a.habits.get(habit, 0) for a in self.year[player])

    def per_game(self, player: str, habit: str) -> float:
        return self.habit(player, habit) / len(self.year[player])

    def per_minute(self, player: str, habit: str) -> float:
        # Only games with replay stats have actions to count.
        seen = [a for a in self.year[player] if a.habits.get(habit)]
        minutes = sum(a.game.duration_minutes for a in seen)
        return sum(a.habits[habit] for a in seen) / minutes

    def others_per_game(self, player: str, habit: str) -> float:
        return statistics.fmean(self.per_game(p, habit) for p in PLAYERS if p != player)


TYPES: dict[str, tuple[str, Callable[[Group], str]]] = {
    "Modus": (
        "The Micromanager",
        lambda g: (
            f"You gave {g.habit('Modus', 'guard_ability_used_count'):,.0f} guard orders and used control groups {g.habit('Modus', 'control_groups_used'):,.0f} times. Both are the most in the group."
        ),
    ),
    "OneThree111": (
        "The Demolitionist",
        lambda g: (
            f"You built {g.total('OneThree111', 'GLAInfantryTerrorist'):,} Terrorists, {g.share('OneThree111', 'GLAInfantryTerrorist')} of the group's total."
        ),
    ),
    "Skip": (
        "The Mob Boss",
        lambda g: (
            f"You raised {g.share('Skip', 'GLAInfantryAngryMobNexus')} of the group's Angry Mobs."
        ),
    ),
    "Gorn": (
        "The Oracle",
        lambda g: (
            "You called {} of {} bracket matches correctly, then won the bracket yourself.".format(
                *g.predictions["Gorn"]
            )
        ),
    ),
    "Syn": (
        "The Gadgeteer",
        lambda g: (
            f"You bought {g.share('Syn', 'Upgrade_ChinaEMPMines')} of the group's EMP Mines and {g.share('Syn', 'Upgrade_AmericaHellfireDrone')} of its Hellfire Drones."
        ),
    ),
    "WildCard": (
        "The Wrecking Ball",
        lambda g: (
            f"You destroyed {money(sum(a.destroyed for a in g.year['WildCard']))} of enemy units and buildings, more than anyone else."
        ),
    ),
    "Pancake": (
        "The Artillerist",
        lambda g: (
            f"You built {g.share('Pancake', 'GLAVehicleScudLauncher')} of the group's Scud Launchers."
        ),
    ),
    "Neo": (
        "The Landlord",
        lambda g: (
            f"You garrison {g.per_game('Neo', 'structures_garrisoned'):.0f} buildings a game; everyone else averages {g.others_per_game('Neo', 'structures_garrisoned'):.0f}. And you used a control group {g.habit('Neo', 'control_groups_used'):.0f} times all year."
        ),
    ),
    "Tytan": (
        "The Scavenger",
        lambda g: (
            f"You pick up {g.per_game('Tytan', 'salvage_collected'):.1f} pieces of salvage a game; everyone else averages {g.others_per_game('Tytan', 'salvage_collected'):.1f}."
        ),
    ),
    "CoreDawg": (
        "The Speedster",
        lambda g: (
            f"You averaged {g.per_minute('CoreDawg', 'actions'):.0f} actions a minute, the fastest hands in the group."
        ),
    ),
}

GRAND_FINAL = {
    "Gorn": (
        "Champion",
        "In the deciding set of the 1v1 bracket you went up 4–0, Modus tied it 4–4, and you won game 9.",
    ),
    "Modus": (
        "So close",
        "In the deciding set of the 1v1 bracket you were down 4–0, won four straight, and lost game 9 to Gorn.",
    ),
}


# --- Cards ---------------------------------------------------------------------


def game_of_the_year(year: Year) -> int:
    long_comebacks = [
        a
        for seen in year.values()
        for a in seen
        if a.is_team_game and a.low is not None and a.low < 0.15
    ]
    return max(long_comebacks, key=lambda a: a.game.duration_minutes).game.id


def build(
    player: str,
    group: Group,
    trophies: list[WrappedRow],
    partner: Partner,
    twin: str | None,
    epic: int,
) -> PlayerWrapped:
    year, mine = group.year, group.year[player]
    record = Record(sum(a.won for a in mine), len(mine))
    hours = sum(a.game.duration_minutes for a in mine) / 60
    nights = Counter(a.game.date for a in mine)
    busiest, busiest_games = nights.most_common(1)[0]
    cards = [
        WrappedCard(
            id="year",
            eyebrow="You were at war for",
            headline=f"{hours:.0f} hours",
            caption=f"{len(mine)} games over {len(nights)} nights, with a record of {record}. Your busiest night was {day(busiest)}: {busiest_games} games.",
        ),
        WrappedCard(
            id="bill",
            eyebrow="You spent",
            headline=money(sum(a.spent for a in mine)),
            caption=f"And destroyed {money(sum(a.destroyed for a in mine))} of everyone else's army.",
        ),
    ]

    units: Counter[str] = Counter()
    dealt: Counter[str] = Counter()
    taken: Counter[str] = Counter()
    for a in mine:
        units.update(
            {k: n for k, n in a.units.items() if not any(e in k for e in ECONOMY_UNITS)}
        )
        dealt.update(a.dealt)
        taken.update(a.taken)
    top = units.most_common(5)
    cards.append(
        WrappedCard(
            id="top-units",
            eyebrow="Your top units",
            headline=object_name(top[0][0]),
            rows=bars([(object_name(k), n) for k, n in top], lambda v: f"{v:,.0f}"),
        )
    )
    if habit := most_overused(group.built, player, 40):
        cards.append(
            WrappedCard(
                id="signature",
                eyebrow="Your signature build",
                headline=plural(object_name(habit.name)),
                caption=f"You built {habit.total:,} of them, {habit.ratio:.1f}× as many as the others would have with the same generals.",
            )
        )
    best = dealt.most_common(5)
    cards.append(
        WrappedCard(
            id="damage",
            eyebrow="Your deadliest unit",
            headline=object_name(best[0][0]),
            caption=f"It destroyed {money(best[0][1])} for you this year.",
            rows=bars([(object_name(k), v) for k, v in best], money),
        )
    )
    # Not everyone leads the group in one, so fall back to their biggest lean.
    power = most_overused(group.powers, player, 8) or max(
        (Overused(k, *u) for k, u in group.powers[player].items() if u.total >= 8),
        key=lambda o: o.ratio,
        default=None,
    )
    if power and power.ratio < 1.1:
        power = None
    if power:
        cards.append(
            WrappedCard(
                id="power",
                eyebrow="Your signature generals power",
                headline=power.name,
                caption=f"You used it {power.total:,} times, {power.ratio:.1f}× as often as the others with the same generals.",
            )
        )

    generals = ranked(tally(mine, lambda a: [a.general]), mine, MIN_GENERAL_GAMES)
    general, general_record = generals[0]
    cards.append(
        WrappedCard(
            id="best-general",
            eyebrow="Your best general",
            headline=GENERAL_NAMES[general],
            caption=f"{general_record} when the draw gave you {GENERAL_NAMES[general]}.",
            general=general,
            guess=guess(
                "Which general went best for you?",
                GENERAL_NAMES[general],
                (GENERAL_NAMES[g] for g, _ in generals[1:4]),
            ),
        )
    )
    against = ranked(tally(mine, lambda a: a.foe_generals), mine, MIN_OPPONENT_GAMES)
    hard, hard_record = against[-1]
    cards.append(
        WrappedCard(
            id="hardest-general",
            eyebrow="The general that gave you the most trouble",
            headline=GENERAL_NAMES[hard],
            caption=f"You went {hard_record} when the other side had {GENERAL_NAMES[hard]}.",
            general=hard,
        )
    )
    # Raw rates, because the card says "lowest win rate".
    foes = sorted(
        (
            (name, r)
            for name, r in tally(mine, lambda a: a.foes & set(PLAYERS)).items()
            if r.games >= MIN_OPPONENT_GAMES
        ),
        key=lambda foe: foe[1].wins / foe[1].games,
    )
    nemesis, nemesis_record = foes[0]
    cards.append(
        WrappedCard(
            id="nemesis",
            eyebrow="Your nemesis",
            headline=nemesis,
            caption=f"You went {nemesis_record} against them, your lowest win rate against any regular opponent.",
            guess=guess("Who was hardest to beat?", nemesis, (n for n, _ in foes[1:4])),
        )
    )

    others: Counter[str] = Counter()
    for name, seen in year.items():
        if name != player:
            for a in seen:
                others.update(a.taken)
    my_losses, their_losses = taken.total(), others.total()
    pain = {
        k: (v / my_losses) / ((others[k] + 1) / their_losses)
        for k, v in taken.items()
        if v >= my_losses * 0.012
    }
    worst = max(pain, key=lambda k: pain[k])
    most = taken.most_common(1)[0]
    cards.append(
        WrappedCard(
            id="kryptonite",
            eyebrow="Your kryptonite",
            headline=object_name(worst),
            caption=f"It hits you {pain[worst]:.1f}× as hard as everyone else. The unit that cost you most overall was the {object_name(most[0])}: {money(most[1])}.",
        )
    )

    maps = ranked(tally(mine, lambda a: [a.game.map]), mine, MIN_MAP_GAMES)
    home, home_record = maps[0]
    cards.append(
        WrappedCard(
            id="map",
            eyebrow="Your home map",
            headline=clean_map(home),
            caption=f"You went {home_record} here.",
            map_name=home,
        )
    )
    cards.append(
        WrappedCard(
            id="partner",
            eyebrow="Your best teammate",
            headline=partner.name,
            caption=f"{partner.record} together. {partner.why}",
        )
    )
    cards.append(
        WrappedCard(
            id="twin",
            eyebrow="Plays most like you",
            headline=twin,
            caption="Closest match across about 30 habits, from how you make money to where you fight.",
        )
        if twin
        else WrappedCard(
            id="twin",
            eyebrow="Plays most like you",
            headline="Nobody",
            caption="We compared about 30 habits and no one was a steady match. You're one of a kind.",
        )
    )

    comebacks = [
        a
        for a in mine
        if a.won
        and a.low is not None
        and a.game.duration_minutes >= MIN_COMEBACK_MINUTES
        and a.game.id != epic
    ]
    if comebacks:
        c = min(comebacks, key=lambda a: a.low or 1)
        side = join(["You", *sorted(c.allies)])
        cards.append(
            WrappedCard(
                id="comeback",
                eyebrow="Your greatest comeback",
                headline=f"{c.low or 0:.1%}",
                caption=f"That's how low your odds got on {day(c.game.date)}. {side} beat {join(sorted(c.foes))} anyway, in {c.game.duration_minutes:.0f} minutes.",
            )
        )
    if seen_epic := next((a for a in mine if a.game.id == epic), None):
        low = f"{seen_epic.low or 0:.0%}"
        cards.append(
            WrappedCard(
                id="game-of-the-year",
                eyebrow="You were in the game of the year",
                headline=f"{seen_epic.game.duration_minutes:.0f} minutes",
                caption=f"On {day(seen_epic.game.date)} "
                + (
                    f"your side was down to a {low} chance and won."
                    if seen_epic.won
                    else f"the other side was down to a {low} chance and somehow got out of it."
                ),
                map_name=seen_epic.game.map,
            )
        )
    if player in GRAND_FINAL:
        headline, caption = GRAND_FINAL[player]
        cards.append(
            WrappedCard(
                id="grand-final",
                eyebrow="The grand final",
                headline=headline,
                caption=caption,
            )
        )
    if trophies:
        cards.append(
            WrappedCard(
                id="trophies",
                eyebrow="Your trophy shelf",
                headline=trophies[0].value,
                caption=trophies[0].label,
                rows=trophies[1:],
            )
        )
    title, line = TYPES[player]
    cards.append(
        WrappedCard(
            id="type",
            eyebrow="Your commander type",
            headline=title,
            caption=line(group),
        )
    )

    return PlayerWrapped(
        player=player,
        year=wrapped.YEAR,
        through=max(nights),
        commander_type=title,
        cards=cards,
        highlights=[
            WrappedRow(label="Hours at war", value=f"{hours:.0f}"),
            WrappedRow(label="Top unit", value=object_name(top[0][0])),
            WrappedRow(
                label="Best general", value=f"{GENERAL_NAMES[general]} {general_record}"
            ),
            *([WrappedRow(label="Signature power", value=power.name)] if power else []),
            WrappedRow(label="Best teammate", value=partner.name),
            WrappedRow(label="Nemesis", value=nemesis),
        ],
    )


AWARD_LABELS = {
    "bombardment": "Bombardment awards",
    "hold_the_line": "Hold the Line awards",
    "search_and_destroy": "Search & Destroy awards",
}


def get_json(path: str) -> object:
    with urllib.request.urlopen(API + path) as response:
        return json.load(response)


def main() -> None:
    with db_manager.get_replay_manager() as rm:
        competitive = list(cache.competitive_matches(rm).values())
    games = sorted((g for g in competitive if counts(g)), key=lambda g: g.timestamp)
    nights = {g.date for g in games}

    year: Year = defaultdict(list)
    with ThreadPoolExecutor(6) as pool:
        # MVP expectations learn from every earlier night, so those need details too.
        earlier = [g.id for g in competitive if decided_team_game(g)]
        for _ in pool.map(
            lambda i: load_match_details_threadsafe(i, db_manager) and None, earlier
        ):
            pass
        for seen in pool.map(appearances, games):
            for name, a in seen.items():
                year[name].append(a)

    awards: dict[str, Counter[str]] = defaultdict(Counter)
    with db_manager.get_replay_manager() as rm:
        mvps = Counter(
            m.mvp
            for m in mvp_queries.recent_mvps(rm, 10_000, MVP_RULE)
            if m.mvp and m.night in nights
        )
        for night in nights:
            result = award_queries.game_night_awards(rm, night)
            for award in result.awards if result else []:
                if award.leaders:
                    awards[award.leaders[0].name][award.kind] += 1

    board = get_json("/api/bracket_prediction_leaderboard")
    assert isinstance(board, list)
    group = Group(
        year,
        {p: overuse(year, p, lambda a: a.built) for p in PLAYERS},
        {p: overuse(year, p, lambda a: a.powers) for p in PLAYERS},
        {row["user_name"]: (row["correct"], row["total"]) for row in board},
    )
    epic = game_of_the_year(year)
    partner, twin = partners(competitive, year), similar(year)

    for player in PLAYERS:
        streak = max(
            (
                len(list(run))
                for won, run in groupby(year[player], key=lambda a: a.won)
                if won
            ),
            default=0,
        )
        trophies = []
        if mvps[player]:
            trophies.append(WrappedRow(label="nights as MVP", value=str(mvps[player])))
        if awards[player]:
            kind, n = awards[player].most_common(1)[0]
            trophies.append(WrappedRow(label=AWARD_LABELS[kind], value=str(n)))
        trophies.append(WrappedRow(label="Longest win streak", value=str(streak)))
        if player in group.predictions:
            trophies.append(
                WrappedRow(
                    label="Bracket predictions right",
                    value="{} of {}".format(*group.predictions[player]),
                )
            )
        data = build(player, group, trophies, partner[player], twin.get(player), epic)
        path = wrapped.DATA_DIR / f"{player}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            data.model_dump_json(by_alias=True, exclude_defaults=True, indent=2) + "\n"
        )
        print(f"\n=== {player}: {data.commander_type}")
        for c in data.cards:
            print(
                f"  {c.id:17} {c.headline:22} {c.caption} {' | '.join(f'{r.label} {r.value}' for r in c.rows)}"
            )


if __name__ == "__main__":
    main()
