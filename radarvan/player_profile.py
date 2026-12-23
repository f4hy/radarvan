"""Player profiles: what someone builds more than peers on the same general."""
# Rates are shrunk toward the pooled rate, so rare objects and small samples score
# neutral.
# `compute_all_profiles` needs full MatchDetails and is a batch, because percentiles are
# relative to everyone. `compute_live_profile` is cheap enough per request.

from __future__ import annotations

import asyncio
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, NamedTuple

import structlog

from .api_types import (
    AcademyStats,
    FavoriteObject,
    General,
    GeneralProfileStat,
    GeneralWinRatePoint,
    GeneralWinRateSeries,
    MapProfileStat,
    MatchDetails,
    MatchInfo,
    ObjectSummary,
    ObjectUsageStat,
    OpponentProfileStat,
    PlayerProfile,
    PlayerProfileComputed,
    ProfileBadge,
    TeammateProfileStat,
    UnitDamageStat,
)
from .build_order import is_economy_unit
from .db_utils import DatabaseManager
from .derived.versions import schema_hash
from .player_ids import CPU_NAMES, resolve_player_name
from .player_synergy import PairSynergy
from .replay_files import map_basename
from .replay_helpers import clean_object_name
from .generals_powers import clean_power_name

logger = structlog.get_logger(__name__)


# Bump when the profile logic changes without changing the PlayerProfileComputed schema;
# schema changes are picked up by themselves.
_PROFILE_LOGIC_VERSION = 17


def _compute_profile_version() -> str:
    return f"{_PROFILE_LOGIC_VERSION}-{schema_hash(PlayerProfileComputed)}"


PROFILE_VERSION = _compute_profile_version()

# Never profiled nor used as peers. The roster already drops AI slots; this catches rows
# that arrive by name.
_NON_HUMAN_PLAYERS: frozenset[str] = CPU_NAMES

# Deep stats need enough games for peer-normalized rates to mean anything.
DEFAULT_MIN_PROFILE_GAMES = 60

# APM samples shorter than this are unreliable (matches superlatives' rule).
_MIN_APM_MINUTES = 1.0

# Minimum matches carrying a given optional signal (academy block, APM sample)
# before that signal contributes percentiles/badges for a player.
_MIN_SIGNAL_GAMES = 10

# Academy-stat badges are medals: the top 3 players by per-game rate for each
# stat get gold/silver/bronze, not everyone above some percentile line.
_MEDAL_TIERS: tuple[Literal["gold", "silver", "bronze"], ...] = (
    "gold",
    "silver",
    "bronze",
)


class _BadgeMeta(NamedTuple):
    label: str
    description: str


_ACADEMY_BADGES: dict[str, _BadgeMeta] = {
    "cleared_garrisoned_buildings": _BadgeMeta(
        "Building Clearer",
        "Clears the most enemy-garrisoned buildings.",
    ),
    "control_groups_used": _BadgeMeta(
        "Control Group Pro",
        "Relies on control groups (Ctrl+number) the most.",
    ),
    "double_click_attack_move_orders_given": _BadgeMeta(
        "Attack-Move Spammer",
        "Issues the most double-click attack-move orders.",
    ),
    "firestorms_created": _BadgeMeta(
        "Firestarter",
        "Sets off the most Inferno Cannon firestorms.",
    ),
    "gatherers_built": _BadgeMeta(
        "Economy Builder",
        "Builds the most resource-gathering units per game.",
    ),
    "guard_ability_used_count": _BadgeMeta(
        "Guard Duty",
        "Uses the Guard ability the most.",
    ),
    "heroes_built": _BadgeMeta(
        "Hero Collector",
        "Builds the most hero units (Jarmen Kell, Colonel Burton, Black Lotus...).",
    ),
    "mines_cleared": _BadgeMeta(
        "Minesweeper",
        "Clears the most enemy mines.",
    ),
    "peons_built": _BadgeMeta(
        "Peon Factory",
        "Builds the most worker units.",
    ),
    "salvage_collected": _BadgeMeta(
        "Scrap Scavenger",
        "Collects the most battlefield salvage.",
    ),
    "secondary_income_units_built": _BadgeMeta(
        "Side Hustler",
        "Builds the most secondary income units (black markets, hackers...).",
    ),
    "special_powers_used": _BadgeMeta(
        "Power User",
        "Fires off the most generals powers.",
    ),
    "structures_captured": _BadgeMeta(
        "Capture Artist",
        "Captures the most enemy and neutral structures.",
    ),
    "structures_garrisoned": _BadgeMeta(
        "Garrison Commander",
        "Garrisons the most buildings with troops.",
    ),
    "supply_centers_built": _BadgeMeta(
        "Expansionist",
        "Builds the most supply centers per game.",
    ),
    "upgrades_purchased": _BadgeMeta(
        "Tech Enthusiast",
        "Purchases the most upgrades.",
    ),
    "vehicles_disguised": _BadgeMeta(
        "Master of Disguise",
        "Disguises the most vehicles.",
    ),
}


class ObjectCategory(StrEnum):
    UNITS = "units"
    BUILDINGS = "buildings"
    UPGRADES = "upgrades"
    POWERS = "powers"


@dataclass(frozen=True, slots=True)
class PlayerMatchProjection:
    """One player's contribution to one match, reduced from MatchDetails."""

    # Keyed by raw replay names, which are cleaned only for display.

    name: str  # canonical (alias + color resolved)
    general: General
    won: bool
    units: dict[str, int]
    buildings: dict[str, int]
    upgrades: dict[str, int]
    powers: dict[str, int]
    # Total money spent per raw object name, paired with units/buildings/
    # upgrades above (same keys) - used only to detect objects that never
    # cost anything (see _drop_zero_cost_objects). Powers have no cost field.
    unit_spent: dict[str, int]
    building_spent: dict[str, int]
    upgrade_spent: dict[str, int]
    apm: float | None
    got_first_blood: bool
    time_to_rank_5: float | None
    academy: AcademyStats | None
    superweapons_built: int
    # Kills and value destroyed per raw killer object name.
    unit_kills: dict[str, int] = dataclass_field(default_factory=dict)
    unit_damage_dealt: dict[str, int] = dataclass_field(default_factory=dict)

    def category_counts(self, category: ObjectCategory) -> dict[str, int]:
        return {
            ObjectCategory.UNITS: self.units,
            ObjectCategory.BUILDINGS: self.buildings,
            ObjectCategory.UPGRADES: self.upgrades,
            ObjectCategory.POWERS: self.powers,
        }[category]


@dataclass(frozen=True, slots=True)
class ProfileMatchData:
    match_id: int
    players: list[PlayerMatchProjection]


def profile_data_from_details(
    details: MatchDetails, info: MatchInfo
) -> ProfileMatchData:
    """Reduce one match's MatchDetails to the per-player projection."""
    # Drops observers, CPUs and excluded players, so they can't become peers.
    by_raw_name: dict[str, tuple[str, General, bool]] = {}
    for p in info.roster().human_participants:
        if not p.has_known_general:
            continue
        resolved = resolve_player_name(p.name, p.color)
        if resolved in _NON_HUMAN_PLAYERS:
            continue
        by_raw_name[p.name] = (resolved, General(p.general), p.won)

    apm_by_raw = {
        a.player_name: a.apm
        for a in details.apms
        if a.apm > 0 and a.minutes >= _MIN_APM_MINUTES
    }
    sw_built: dict[str, int] = defaultdict(int)
    for ev in details.timeline_events:
        if ev.event_type == "superweapon_built":
            sw_built[ev.player_name] += 1
    first_blood_attacker = details.first_blood.attacker if details.first_blood else None

    # kill_events carry raw (not alias-resolved) killer/victim names, same
    # raw-name space as player_summary - see match_details.py's name_by_idx.
    kills_by_raw: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    damage_by_raw: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for k in details.kill_events:
        kills_by_raw[k.killer_player][k.killer] += 1
        damage_by_raw[k.killer_player][k.killer] += k.value

    projections: list[PlayerMatchProjection] = []
    for ps in details.player_summary:
        resolved_info = by_raw_name.get(ps.Name)
        if resolved_info is None:
            continue
        resolved, general, won = resolved_info
        projections.append(
            PlayerMatchProjection(
                name=resolved,
                general=general,
                won=won,
                units={k: v.Count for k, v in ps.UnitsCreated.items()},
                buildings={k: v.Count for k, v in ps.BuildingsBuilt.items()},
                upgrades={k: v.Count for k, v in ps.UpgradesBuilt.items()},
                powers=dict(ps.PowersUsed),
                unit_spent={k: v.TotalSpent for k, v in ps.UnitsCreated.items()},
                building_spent={k: v.TotalSpent for k, v in ps.BuildingsBuilt.items()},
                upgrade_spent={k: v.TotalSpent for k, v in ps.UpgradesBuilt.items()},
                apm=apm_by_raw.get(ps.Name),
                got_first_blood=ps.Name == first_blood_attacker,
                time_to_rank_5=details.time_to_rank_5.get(ps.Name),
                academy=ps.Academy,
                superweapons_built=sw_built.get(ps.Name, 0),
                unit_kills=dict(kills_by_raw.get(ps.Name, {})),
                unit_damage_dealt=dict(damage_by_raw.get(ps.Name, {})),
            )
        )
    return ProfileMatchData(match_id=details.match_id, players=projections)


async def load_many_profile_data(
    games: list[MatchInfo],
    db_manager: DatabaseManager,
    max_concurrent: int = 2,
    chunk_size: int = 10,
) -> list[ProfileMatchData]:
    """Load profile projections for many matches with bounded concurrency."""
    # Each match's details are discarded once reduced, to keep peak memory low.
    # Imported here to break a cycle: match_details imports api_types which
    # this module also feeds; the DB-bound loader is the only coupling point.
    from .match_details import load_match_details_threadsafe

    semaphore = asyncio.Semaphore(max_concurrent)

    async def _bounded(info: MatchInfo) -> ProfileMatchData | None:
        async with semaphore:
            details = await asyncio.to_thread(
                load_match_details_threadsafe, info.id, db_manager
            )
        if details is None:
            return None
        return profile_data_from_details(details, info)

    all_results: list[ProfileMatchData] = []
    for i in range(0, len(games), chunk_size):
        chunk = games[i : i + chunk_size]
        chunk_results = await asyncio.gather(*[_bounded(info) for info in chunk])
        all_results.extend(r for r in chunk_results if r is not None)
    return all_results


# ---------------------------------------------------------------------------
# Peer-normalized favorites / aversions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CategoryAggregate:
    """Cross-match totals for one object category."""

    # counts: (player, general, raw object) -> total built. games: (player, general) ->
    # matches played.

    counts: dict[tuple[str, General, str], int]
    games: dict[tuple[str, General], int]


def aggregate_category(
    data: list[ProfileMatchData], category: ObjectCategory
) -> CategoryAggregate:
    counts: dict[tuple[str, General, str], int] = defaultdict(int)
    games: dict[tuple[str, General], int] = defaultdict(int)
    for match in data:
        for proj in match.players:
            games[(proj.name, proj.general)] += 1
            for obj, count in proj.category_counts(category).items():
                counts[(proj.name, proj.general, obj)] += count
    return CategoryAggregate(counts=dict(counts), games=dict(games))


# Ratios beyond this are all "way more than anyone else"; the exact number is
# noise (it blows up when the peer rate is ~0), so displayed scores cap here.
_MAX_SCORE = 100.0

# Bayesian shrinkage strength for _smoothed_rates: how many "pseudo-games" of
# the pooled rate to blend in, shared default for compute_favorites and
# compute_aversions.
_DEFAULT_PSEUDO_GAMES = 5.0


@dataclass(frozen=True, slots=True)
class ScoredObject:
    object_name: str  # cleaned, display-ready
    general: General
    score: float
    player_rate: float  # raw per-game evidence
    peer_rate: float
    player_games: int
    peer_games: int
    total_count: int

    def to_wire(self) -> FavoriteObject:
        # Rounding happens at the wire type (api_types.TwoDecimal), not here.
        return FavoriteObject(
            name=self.object_name,
            general=self.general,
            per_game=self.player_rate,
            peer_per_game=self.peer_rate,
            score=self.score,
            games_on_general=self.player_games,
            total_count=self.total_count,
        )


class SmoothedRates(NamedTuple):
    """A player's per-game rate and their peers', both shrunk to the same prior."""

    player: float
    peer: float


def _smoothed_rates(
    c_p: int, n_p: int, c_q: int, n_q: int, pseudo_games: float
) -> SmoothedRates:
    """Per-game rates shrunk toward the pooled rate by `pseudo_games`."""
    # Keeps ratios finite, and little evidence neutral.
    r0 = (c_p + c_q) / (n_p + n_q)
    player = (c_p + pseudo_games * r0) / (n_p + pseudo_games)
    peer = (c_q + pseudo_games * r0) / (n_q + pseudo_games)
    return SmoothedRates(player=player, peer=peer)


_CATEGORY_CLEANERS: dict[ObjectCategory, Callable[[str], str]] = {
    ObjectCategory.UNITS: clean_object_name,
    ObjectCategory.BUILDINGS: clean_object_name,
    ObjectCategory.UPGRADES: clean_object_name,
    ObjectCategory.POWERS: clean_power_name,
}

_FACTION_WORDS = ("America", "China", "GLA")

_GENERAL_FACTION: dict[General, str] = {
    General.USA: "America",
    General.AIR: "America",
    General.LASER: "America",
    General.SUPER: "America",
    General.CHINA: "China",
    General.NUKE: "China",
    General.TANK: "China",
    General.INFANTRY: "China",
    General.GLA: "GLA",
    General.TOXIN: "GLA",
    General.STEALTH: "GLA",
    General.DEMO: "GLA",
}


def _object_faction(raw: str) -> str | None:
    """The faction word in a raw replay object name, or None if it has none."""
    # It can follow `Token_` prefixes, as in `Lazr_AmericaInfantryRanger`.
    name = raw
    while True:
        for faction in _FACTION_WORDS:
            if name.startswith(faction):
                return faction
        if "_" not in name:
            return None
        name = name.split("_", 1)[1]


# An object belongs to a faction with at least this share of its uses. Chosen from our
# data: faction-locked objects are at 70% or more, shared ones never above ~55%.
_FACTION_DOMINANCE_THRESHOLD = 0.65


def _usage_faction_map(agg: CategoryAggregate) -> dict[str, str]:
    """Dominant faction per object, derived from who actually uses it."""
    # Captures and gifts make some cross-faction use normal. Shared objects get no
    # entry.
    totals: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for (_, general, obj), count in agg.counts.items():
        faction = _GENERAL_FACTION.get(general)
        if faction is not None:
            totals[obj][faction] += count
    result: dict[str, str] = {}
    for obj, by_faction in totals.items():
        total = sum(by_faction.values())
        faction, top = max(by_faction.items(), key=lambda kv: kv[1])
        if total > 0 and top / total >= _FACTION_DOMINANCE_THRESHOLD:
            result[obj] = faction
    return result


def _is_foreign_faction(
    obj: str,
    general: General,
    category: ObjectCategory,
    usage_factions: dict[str, str],
) -> bool:
    """Whether the object isn't clearly the general's own faction's."""
    # Foreign objects come only from captures and gifts, so they mustn't drive
    # favorites. Uses the faction word in the name, else usage dominance; powers never
    # have the word. An object with no dominant faction is excluded for everyone.
    faction = _GENERAL_FACTION.get(general)
    if faction is None:
        return False
    if category != ObjectCategory.POWERS:
        obj_faction = _object_faction(obj)
        if obj_faction is not None:
            return obj_faction != faction
    # No dominant faction (None) compares unequal to any real faction, so an
    # undetermined object is excluded, same as an actively-mismatched one -
    # it isn't specific to this general either way.
    dominant = usage_factions.get(obj)
    return dominant != faction


class PeerTotals(NamedTuple):
    """Population-wide totals a single player is scored against."""

    count_by_general_object: dict[tuple[General, str], int]
    games_by_general: dict[General, int]


def _peer_totals(agg: CategoryAggregate) -> PeerTotals:
    """Total counts per (general, object) and total games per general."""
    count_by_go: dict[tuple[General, str], int] = defaultdict(int)
    games_by_general: dict[General, int] = defaultdict(int)
    for (_, general, obj), count in agg.counts.items():
        count_by_go[(general, obj)] += count
    for (_, general), n in agg.games.items():
        games_by_general[general] += n
    return PeerTotals(
        count_by_general_object=dict(count_by_go),
        games_by_general=dict(games_by_general),
    )


# A favorite must be built regularly: without a floor, an object nobody else builds wins
# on ratio alone.
_MIN_FAVORITE_RATE: dict[ObjectCategory, float] = {
    ObjectCategory.UNITS: 0.4,
    ObjectCategory.BUILDINGS: 0.2,
    ObjectCategory.UPGRADES: 0.25,
    ObjectCategory.POWERS: 0.15,
}


def compute_favorites(
    agg: CategoryAggregate,
    category: ObjectCategory,
    *,
    min_games: int = 10,
    min_count: int = 5,
    min_peer_games: int = 20,
    pseudo_games: float = _DEFAULT_PSEUDO_GAMES,
    min_score: float = 1.25,
    min_rate: float | None = None,
    peer_totals: PeerTotals | None = None,
    usage_factions: dict[str, str] | None = None,
) -> dict[str, ScoredObject]:
    """Each player's signature object: highest peer-normalized build rate."""
    # Economy units are excluded. Pass `peer_totals`/`usage_factions` to reuse a scan.
    if min_rate is None:
        min_rate = _MIN_FAVORITE_RATE[category]
    count_by_go, games_by_general = peer_totals or _peer_totals(agg)
    cleaner = _CATEGORY_CLEANERS[category]
    usage_factions = (
        usage_factions if usage_factions is not None else _usage_faction_map(agg)
    )
    best: dict[str, ScoredObject] = {}
    for (player, general, obj), c_p in agg.counts.items():
        if c_p < min_count:
            continue
        n_p = agg.games[(player, general)]
        if n_p < min_games or c_p / n_p < min_rate:
            continue
        n_q = games_by_general[general] - n_p
        if n_q < min_peer_games:
            continue
        if _is_foreign_faction(obj, general, category, usage_factions):
            continue
        cleaned = cleaner(obj)
        if category == ObjectCategory.UNITS and is_economy_unit(cleaned):
            continue
        c_q = count_by_go[(general, obj)] - c_p
        player_s, peer_s = _smoothed_rates(c_p, n_p, c_q, n_q, pseudo_games)
        score = min(player_s / peer_s, _MAX_SCORE)
        if score < min_score:
            continue
        candidate = ScoredObject(
            object_name=cleaned,
            general=general,
            score=score,
            player_rate=c_p / n_p,
            peer_rate=c_q / n_q,
            player_games=n_p,
            peer_games=n_q,
            total_count=c_p,
        )
        current = best.get(player)
        if current is None or (score, c_p) > (current.score, current.total_count):
            best[player] = candidate
    return best


# Damage dealt (value destroyed by unit). Not an ObjectCategory: killers span units and
# structures, and this isn't a build count.


class DamageTotals(NamedTuple):
    value: int
    kills: int


@dataclass(frozen=True, slots=True)
class DamageAggregate:
    """Cross-match value-destroyed totals."""

    # totals: (player, general, raw killer object) -> (value, kills). games: (player,
    # general) -> matches played.

    totals: dict[tuple[str, General, str], DamageTotals]
    games: dict[tuple[str, General], int]


def aggregate_damage(data: list[ProfileMatchData]) -> DamageAggregate:
    value: dict[tuple[str, General, str], int] = defaultdict(int)
    kills: dict[tuple[str, General, str], int] = defaultdict(int)
    games: dict[tuple[str, General], int] = defaultdict(int)
    for match in data:
        for proj in match.players:
            games[(proj.name, proj.general)] += 1
            for obj, v in proj.unit_damage_dealt.items():
                value[(proj.name, proj.general, obj)] += v
            for obj, k in proj.unit_kills.items():
                kills[(proj.name, proj.general, obj)] += k
    totals = {
        key: DamageTotals(value=v, kills=kills.get(key, 0)) for key, v in value.items()
    }
    return DamageAggregate(totals=totals, games=dict(games))


# A floor in total dollars, so one lucky big kill doesn't win on rate alone.
_MIN_DAMAGE_VALUE = 2000
_MIN_DAMAGE_GAMES = 10
_MIN_DAMAGE_PEER_GAMES = 20


def compute_top_damage_dealer(
    agg: DamageAggregate,
    *,
    min_games: int = _MIN_DAMAGE_GAMES,
    min_value: int = _MIN_DAMAGE_VALUE,
) -> dict[str, UnitDamageStat]:
    """Each player's own highest value-destroyed rate for one unit, not vs peers."""
    best: dict[str, UnitDamageStat] = {}
    best_rate: dict[str, float] = {}
    for (player, general, obj), totals in agg.totals.items():
        if totals.value < min_value:
            continue
        n = agg.games[(player, general)]
        if n < min_games:
            continue
        rate = totals.value / n
        if player in best_rate and rate <= best_rate[player]:
            continue
        best_rate[player] = rate
        best[player] = UnitDamageStat(
            name=clean_object_name(obj),
            general=general,
            per_game=rate,
            total_value_destroyed=totals.value,
            kill_count=totals.kills,
            games_on_general=n,
        )
    return best


def compute_damage_favorites(
    agg: DamageAggregate,
    *,
    min_games: int = _MIN_DAMAGE_GAMES,
    min_value: int = _MIN_DAMAGE_VALUE,
    min_peer_games: int = _MIN_DAMAGE_PEER_GAMES,
    pseudo_games: float = _DEFAULT_PSEUDO_GAMES,
    min_score: float = 1.25,
) -> dict[str, ScoredObject]:
    """Each player's signature damage dealer, scored like `compute_favorites`."""
    # UNITS here only selects the name-based faction check; killers may be structures
    # too.
    value_by_key = {key: t.value for key, t in agg.totals.items()}
    category_view = CategoryAggregate(counts=value_by_key, games=agg.games)
    count_by_go, games_by_general = _peer_totals(category_view)
    usage_factions = _usage_faction_map(category_view)
    best: dict[str, ScoredObject] = {}
    for (player, general, obj), totals in agg.totals.items():
        c_p = totals.value
        if c_p < min_value:
            continue
        n_p = agg.games[(player, general)]
        if n_p < min_games:
            continue
        n_q = games_by_general[general] - n_p
        if n_q < min_peer_games:
            continue
        if _is_foreign_faction(obj, general, ObjectCategory.UNITS, usage_factions):
            continue
        c_q = count_by_go[(general, obj)] - c_p
        player_s, peer_s = _smoothed_rates(c_p, n_p, c_q, n_q, pseudo_games)
        score = min(player_s / peer_s, _MAX_SCORE)
        if score < min_score:
            continue
        candidate = ScoredObject(
            object_name=clean_object_name(obj),
            general=general,
            score=score,
            player_rate=c_p / n_p,
            peer_rate=c_q / n_q,
            player_games=n_p,
            peer_games=n_q,
            total_count=c_p,
        )
        current = best.get(player)
        if current is None or (score, c_p) > (current.score, current.total_count):
            best[player] = candidate
    return best


def _damage_by_unit_totals(agg: DamageAggregate) -> dict[str, dict[str, ObjectSummary]]:
    """Per-player, per-unit damage totals across every general played."""
    # Keyed by cleaned name (not raw), since cleaning can merge two raw names
    # onto the same display name across generals - accumulate rather than
    # build the per-player dict directly.
    merged: dict[str, dict[str, list[int]]] = defaultdict(
        lambda: defaultdict(lambda: [0, 0])
    )
    for (player, _general, obj), totals in agg.totals.items():
        if totals.value <= 0:
            continue
        entry = merged[player][clean_object_name(obj)]
        entry[0] += totals.kills
        entry[1] += totals.value
    return {
        player: {
            name: ObjectSummary(Count=kill_count, TotalSpent=value)
            for name, (kill_count, value) in by_obj.items()
        }
        for player, by_obj in merged.items()
    }


def _objects_by_general(
    agg: CategoryAggregate,
    category: ObjectCategory,
    usage_factions: dict[str, str],
) -> dict[General, set[str]]:
    """Every object anyone built per general, without foreign-faction ones."""
    # Lets a player's zero count for a real object show up.
    objects_by_general: dict[General, set[str]] = defaultdict(set)
    for _, general, obj in agg.counts:
        if not _is_foreign_faction(obj, general, category, usage_factions):
            objects_by_general[general].add(obj)
    return objects_by_general


def compute_aversions(
    agg: CategoryAggregate,
    category: ObjectCategory,
    *,
    min_games: int = 10,
    min_peer_games: int = 30,
    min_peer_rate: float = 0.5,
    pseudo_games: float = _DEFAULT_PSEUDO_GAMES,
    max_ratio: float = 0.5,
    peer_totals: PeerTotals | None = None,
    usage_factions: dict[str, str] | None = None,
) -> dict[str, list[ScoredObject]]:
    """Objects peers build regularly on a shared general that a player avoids."""
    # `score` is the inverted smoothed ratio. Returns all that qualify, sorted. Pass
    # `peer_totals`/`usage_factions` to reuse a scan.
    count_by_go, games_by_general = peer_totals or _peer_totals(agg)
    cleaner = _CATEGORY_CLEANERS[category]
    usage_factions = (
        usage_factions if usage_factions is not None else _usage_faction_map(agg)
    )
    objects_by_general = _objects_by_general(agg, category, usage_factions)

    result: dict[str, list[ScoredObject]] = defaultdict(list)
    for (player, general), n_p in agg.games.items():
        if n_p < min_games:
            continue
        n_q = games_by_general[general] - n_p
        if n_q < min_peer_games:
            continue
        for obj in objects_by_general[general]:
            c_p = agg.counts.get((player, general, obj), 0)
            c_q = count_by_go[(general, obj)] - c_p
            peer_rate = c_q / n_q
            if peer_rate < min_peer_rate:
                continue
            player_rate = c_p / n_p
            if player_rate >= max_ratio * peer_rate:
                continue
            player_s, peer_s = _smoothed_rates(c_p, n_p, c_q, n_q, pseudo_games)
            result[player].append(
                ScoredObject(
                    object_name=cleaner(obj),
                    general=general,
                    score=min(peer_s / player_s, _MAX_SCORE),
                    player_rate=player_rate,
                    peer_rate=peer_rate,
                    player_games=n_p,
                    peer_games=n_q,
                    total_count=c_p,
                )
            )
    return {
        player: sorted(items, key=lambda s: s.score, reverse=True)
        for player, items in result.items()
    }


# A player needs this many games on a general before their rate for any
# object on it is trusted enough to report - same floor compute_favorites/
# compute_aversions use for the subject side.
_MIN_USAGE_GAMES = 10
# Need at least this many *other* profiled players' rates to call a mean/
# stddev meaningful - below this a "population" is just noise.
_MIN_USAGE_PEERS = 3


def _object_usage_rates(
    agg: CategoryAggregate,
    category: ObjectCategory,
    usage_factions: dict[str, str],
) -> dict[tuple[General, str], dict[str, float]]:
    """Every profiled player's rate for each (general, object); 0 if never built."""
    objects_by_general = _objects_by_general(agg, category, usage_factions)

    result: dict[tuple[General, str], dict[str, float]] = defaultdict(dict)
    for (player, general), n_p in agg.games.items():
        for obj in objects_by_general[general]:
            result[(general, obj)][player] = (
                agg.counts.get((player, general, obj), 0) / n_p
            )
    return dict(result)


def _player_object_usage(
    name: str,
    usage_rates: dict[ObjectCategory, dict[tuple[General, str], dict[str, float]]],
    games_by_player_general: dict[tuple[str, General], int],
) -> list[ObjectUsageStat]:
    """Everything `name` has enough games to compare, z-scored against peers."""
    stats: list[ObjectUsageStat] = []
    for category, by_key in usage_rates.items():
        cleaner = _CATEGORY_CLEANERS[category]
        for (general, obj), rates in by_key.items():
            if games_by_player_general.get((name, general), 0) < _MIN_USAGE_GAMES:
                continue
            player_rate = rates.get(name)
            if player_rate is None:
                continue
            peer_rates = [rate for p, rate in rates.items() if p != name]
            if len(peer_rates) < _MIN_USAGE_PEERS:
                continue
            peer_mean = statistics.mean(peer_rates)
            peer_median = statistics.median(peer_rates)
            peer_stddev = statistics.pstdev(peer_rates)
            z_score = (
                (player_rate - peer_mean) / peer_stddev if peer_stddev > 0 else None
            )
            stats.append(
                ObjectUsageStat(
                    name=cleaner(obj),
                    general=general,
                    category=category.value,
                    per_game=player_rate,
                    peer_mean_per_game=peer_mean,
                    peer_median_per_game=peer_median,
                    peer_stddev_per_game=peer_stddev,
                    z_score=z_score,
                    games_on_general=games_by_player_general[(name, general)],
                    peer_count=len(peer_rates),
                )
            )
    return stats


# ---------------------------------------------------------------------------
# Percentiles / badges
# ---------------------------------------------------------------------------


def _percentile(
    values: list[float], mine: float, higher_is_better: bool = True
) -> float:
    """Percent of the population this value beats (100 = best, 0 = worst)."""
    if len(values) <= 1:
        return 100.0
    if higher_is_better:
        beaten = sum(1 for v in values if v < mine)
    else:
        beaten = sum(1 for v in values if v > mine)
    return round(100.0 * beaten / (len(values) - 1), 1)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _map_projections(
    data: list[ProfileMatchData],
    fix: Callable[[PlayerMatchProjection], PlayerMatchProjection],
) -> list[ProfileMatchData]:
    """Rebuild every match's player list through `fix`, preserving match_id."""
    return [
        ProfileMatchData(
            match_id=match.match_id, players=[fix(p) for p in match.players]
        )
        for match in data
    ]


# Cosmetic prefixes cncstats puts on some builds of the 9 non-base generals. They can
# disagree with the player's general. "Upgrade_" marks a type, not a general, so it
# isn't here.
_GENERAL_FLAVOR_PREFIXES = (
    "AirF_",
    "Lazr_",
    "SupW_",
    "Infa_",
    "Tank_",
    "Nuke_",
    "Chem_",
    "Demo_",
    "Slth_",
)


def _canonical_object_name(name: str) -> str:
    for prefix in _GENERAL_FLAVOR_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _merge_by_canonical_name(counts: dict[str, int]) -> dict[str, int]:
    if not any(_canonical_object_name(k) != k for k in counts):
        return counts
    merged: dict[str, int] = defaultdict(int)
    for name, count in counts.items():
        merged[_canonical_object_name(name)] += count
    return dict(merged)


def _merge_general_flavor_variants(
    data: list[ProfileMatchData],
) -> list[ProfileMatchData]:
    """Collapse general-flavor-prefixed raw names into their canonical form."""
    # Otherwise a mistagged build has no peers and looks like a unique favorite. Run
    # before the other reconciliation passes.

    def fix(proj: PlayerMatchProjection) -> PlayerMatchProjection:
        units = _merge_by_canonical_name(proj.units)
        buildings = _merge_by_canonical_name(proj.buildings)
        upgrades = _merge_by_canonical_name(proj.upgrades)
        powers = _merge_by_canonical_name(proj.powers)
        unit_kills = _merge_by_canonical_name(proj.unit_kills)
        unit_damage_dealt = _merge_by_canonical_name(proj.unit_damage_dealt)
        if (
            units is proj.units
            and buildings is proj.buildings
            and upgrades is proj.upgrades
            and powers is proj.powers
            and unit_kills is proj.unit_kills
            and unit_damage_dealt is proj.unit_damage_dealt
        ):
            return proj
        return replace(
            proj,
            units=units,
            unit_spent=_merge_by_canonical_name(proj.unit_spent),
            buildings=buildings,
            building_spent=_merge_by_canonical_name(proj.building_spent),
            upgrades=upgrades,
            upgrade_spent=_merge_by_canonical_name(proj.upgrade_spent),
            powers=powers,
            unit_kills=unit_kills,
            unit_damage_dealt=unit_damage_dealt,
        )

    return _map_projections(data, fix)


def _reconcile_unit_building_split(
    data: list[ProfileMatchData],
) -> list[ProfileMatchData]:
    """Move each object cncstats logs as both unit and building to its usual one."""
    unit_totals: dict[str, int] = defaultdict(int)
    building_totals: dict[str, int] = defaultdict(int)
    for match in data:
        for proj in match.players:
            for obj, count in proj.units.items():
                unit_totals[obj] += count
            for obj, count in proj.buildings.items():
                building_totals[obj] += count
    ambiguous = set(unit_totals) & set(building_totals)
    if not ambiguous:
        return data
    belongs_in_units = {
        obj for obj in ambiguous if unit_totals[obj] >= building_totals[obj]
    }

    def fix(proj: PlayerMatchProjection) -> PlayerMatchProjection:
        touched = ambiguous & (proj.units.keys() | proj.buildings.keys())
        if not touched:
            return proj
        units = dict(proj.units)
        buildings = dict(proj.buildings)
        unit_spent = dict(proj.unit_spent)
        building_spent = dict(proj.building_spent)
        for obj in touched:
            if obj in belongs_in_units:
                moved_count = buildings.pop(obj, 0)
                moved_spent = building_spent.pop(obj, 0)
                if moved_count:
                    units[obj] = units.get(obj, 0) + moved_count
                    unit_spent[obj] = unit_spent.get(obj, 0) + moved_spent
            else:
                moved_count = units.pop(obj, 0)
                moved_spent = unit_spent.pop(obj, 0)
                if moved_count:
                    buildings[obj] = buildings.get(obj, 0) + moved_count
                    building_spent[obj] = building_spent.get(obj, 0) + moved_spent
        return replace(
            proj,
            units=units,
            buildings=buildings,
            unit_spent=unit_spent,
            building_spent=building_spent,
        )

    return _map_projections(data, fix)


def _free_objects(
    data: list[ProfileMatchData],
    counts_of: Callable[[PlayerMatchProjection], dict[str, int]],
    spent_of: Callable[[PlayerMatchProjection], dict[str, int]],
) -> set[str]:
    """Raw object names with builds recorded but zero total spend across all of them."""
    total_count: dict[str, int] = defaultdict(int)
    total_spent: dict[str, int] = defaultdict(int)
    for match in data:
        for proj in match.players:
            for obj, count in counts_of(proj).items():
                total_count[obj] += count
            for obj, spent in spent_of(proj).items():
                total_spent[obj] += spent
    return {
        obj
        for obj, count in total_count.items()
        if count > 0 and total_spent.get(obj, 0) == 0
    }


def _without(d: dict[str, int], drop: set[str]) -> dict[str, int]:
    return {k: v for k, v in d.items() if k not in drop} if d.keys() & drop else d


def _drop_zero_cost_objects(data: list[ProfileMatchData]) -> list[ProfileMatchData]:
    """Drop objects that never cost anything: they spawn by themselves."""
    # Run after `_reconcile_unit_building_split`. Powers have no cost and are untouched.
    free_units = _free_objects(data, lambda p: p.units, lambda p: p.unit_spent)
    free_buildings = _free_objects(
        data, lambda p: p.buildings, lambda p: p.building_spent
    )
    free_upgrades = _free_objects(data, lambda p: p.upgrades, lambda p: p.upgrade_spent)
    if not (free_units or free_buildings or free_upgrades):
        return data

    def fix(proj: PlayerMatchProjection) -> PlayerMatchProjection:
        units = _without(proj.units, free_units)
        buildings = _without(proj.buildings, free_buildings)
        upgrades = _without(proj.upgrades, free_upgrades)
        if (
            units is proj.units
            and buildings is proj.buildings
            and upgrades is proj.upgrades
        ):
            return proj
        return replace(
            proj,
            units=units,
            unit_spent=_without(proj.unit_spent, free_units),
            buildings=buildings,
            building_spent=_without(proj.building_spent, free_buildings),
            upgrades=upgrades,
            upgrade_spent=_without(proj.upgrade_spent, free_upgrades),
        )

    return _map_projections(data, fix)


def _compute_academy_badges(
    academy_means: dict[str, dict[str, float]],
) -> dict[str, list[ProfileBadge]]:
    """Gold, silver and bronze per academy stat, by per-game rate."""
    # Only nonzero rates get a medal; ties break by name.
    badges_by_player: dict[str, list[ProfileBadge]] = defaultdict(list)
    for field, meta in _ACADEMY_BADGES.items():
        candidates = sorted(
            ((name, m[field]) for name, m in academy_means.items() if m[field] > 0),
            key=lambda nv: (-nv[1], nv[0]),
        )
        for rank, (name, value) in enumerate(candidates[:3], start=1):
            badges_by_player[name].append(
                ProfileBadge(
                    key=field,
                    label=meta.label,
                    description=meta.description,
                    value=value,
                    rank=rank,
                    tier=_MEDAL_TIERS[rank - 1],
                    total_players=len(candidates),
                )
            )
    return dict(badges_by_player)


def compute_all_profiles(
    data: list[ProfileMatchData],
    *,
    min_profile_games: int = DEFAULT_MIN_PROFILE_GAMES,
) -> dict[str, PlayerProfileComputed]:
    """Batch-compute the persisted deep stats for every profiled player."""
    # Must run over everyone, because percentiles are relative. Peers are only players
    # with `min_profile_games`, so an occasional guest can't set the bar.
    data = _merge_general_flavor_variants(data)
    data = _reconcile_unit_building_split(data)
    data = _drop_zero_cost_objects(data)
    projections_by_player: dict[str, list[PlayerMatchProjection]] = defaultdict(list)
    for match in data:
        for proj in match.players:
            projections_by_player[proj.name].append(proj)
    profiled = {
        name
        for name, projs in projections_by_player.items()
        if len(projs) >= min_profile_games
    }
    if not profiled:
        return {}

    active_data = [
        ProfileMatchData(
            match_id=match.match_id,
            players=[p for p in match.players if p.name in profiled],
        )
        for match in data
    ]
    favorites: dict[ObjectCategory, dict[str, ScoredObject]] = {}
    aversions: dict[ObjectCategory, dict[str, list[ScoredObject]]] = {}
    usage_rates: dict[ObjectCategory, dict[tuple[General, str], dict[str, float]]] = {}
    games_by_player_general: dict[tuple[str, General], int] = {}
    for category in ObjectCategory:
        agg = aggregate_category(active_data, category)
        # Games played per (player, general) don't depend on category (every
        # aggregate_category call counts the same match appearances), so this
        # only needs capturing once.
        if not games_by_player_general:
            games_by_player_general = agg.games
        # Shared by favorites and aversions, so each is computed once per category.
        peer_totals = _peer_totals(agg)
        usage_factions = _usage_faction_map(agg)
        min_count = 3 if category == ObjectCategory.POWERS else 5
        favorites[category] = compute_favorites(
            agg,
            category,
            min_count=min_count,
            peer_totals=peer_totals,
            usage_factions=usage_factions,
        )
        aversions[category] = compute_aversions(
            agg, category, peer_totals=peer_totals, usage_factions=usage_factions
        )
        # The full unit/building/upgrade breakdown - powers excluded (their
        # names are ability-based and read poorly outside a favorite/aversion
        # framing where clean_power_name already resolves that ambiguity).
        if category != ObjectCategory.POWERS:
            usage_rates[category] = _object_usage_rates(agg, category, usage_factions)

    damage_agg = aggregate_damage(active_data)
    top_damage_dealers = compute_top_damage_dealer(damage_agg)
    damage_favorites = compute_damage_favorites(damage_agg)
    damage_by_unit = _damage_by_unit_totals(damage_agg)

    # Per-player means for every percentile-ranked signal.
    apm_means: dict[str, float] = {}
    fb_rates: dict[str, float] = {}
    rank5_means: dict[str, float] = {}
    sw_built_rates: dict[str, float] = {}
    academy_means: dict[str, dict[str, float]] = {}
    for name in profiled:
        projs = projections_by_player[name]
        apms = [p.apm for p in projs if p.apm is not None]
        if len(apms) >= _MIN_SIGNAL_GAMES:
            apm_means[name] = sum(apms) / len(apms)
        fb_rates[name] = sum(1 for p in projs if p.got_first_blood) / len(projs)
        rank5s = [p.time_to_rank_5 for p in projs if p.time_to_rank_5 is not None]
        if len(rank5s) >= _MIN_SIGNAL_GAMES:
            rank5_means[name] = sum(rank5s) / len(rank5s)
        sw_built_rates[name] = sum(p.superweapons_built for p in projs) / len(projs)
        academies = [p.academy for p in projs if p.academy is not None]
        if len(academies) >= _MIN_SIGNAL_GAMES:
            academy_means[name] = {
                field: sum(getattr(a, field) for a in academies) / len(academies)
                for field in AcademyStats.model_fields
            }

    academy_badges = _compute_academy_badges(academy_means)
    computed_at = datetime.now(UTC).date()
    result: dict[str, PlayerProfileComputed] = {}
    for name in profiled:
        # The same object can qualify on several generals (e.g. a shared
        # faction unit); keep only the strongest instance per object name.
        best_by_object: dict[str, ScoredObject] = {}
        for category in ObjectCategory:
            for item in aversions[category].get(name, []):
                current = best_by_object.get(item.object_name)
                if current is None or item.score > current.score:
                    best_by_object[item.object_name] = item
        top_aversions = sorted(
            best_by_object.values(), key=lambda s: s.score, reverse=True
        )[:3]

        badges = sorted(academy_badges.get(name, []), key=lambda b: b.rank)

        my_apm = apm_means.get(name)
        my_rank5 = rank5_means.get(name)
        result[name] = PlayerProfileComputed(
            favorite_unit=_wire_or_none(favorites[ObjectCategory.UNITS].get(name)),
            favorite_building=_wire_or_none(
                favorites[ObjectCategory.BUILDINGS].get(name)
            ),
            favorite_upgrade=_wire_or_none(
                favorites[ObjectCategory.UPGRADES].get(name)
            ),
            favorite_power=_wire_or_none(favorites[ObjectCategory.POWERS].get(name)),
            aversions=[s.to_wire() for s in top_aversions],
            avg_apm=round(my_apm, 1) if my_apm is not None else None,
            apm_percentile=(
                _percentile(list(apm_means.values()), my_apm)
                if my_apm is not None
                else None
            ),
            first_blood_rate=round(fb_rates[name], 3),
            first_blood_percentile=_percentile(list(fb_rates.values()), fb_rates[name]),
            avg_time_to_rank_5=round(my_rank5, 2) if my_rank5 is not None else None,
            rank_5_percentile=(
                _percentile(
                    list(rank5_means.values()), my_rank5, higher_is_better=False
                )
                if my_rank5 is not None
                else None
            ),
            superweapons_built_per_game=round(sw_built_rates[name], 2),
            superweapon_percentile=_percentile(
                list(sw_built_rates.values()), sw_built_rates[name]
            ),
            badges=badges,
            object_usage=_player_object_usage(
                name, usage_rates, games_by_player_general
            ),
            top_damage_dealer=top_damage_dealers.get(name),
            signature_damage_dealer=_wire_or_none(damage_favorites.get(name)),
            damage_by_unit=damage_by_unit.get(name, {}),
            games_analyzed=len(projections_by_player[name]),
            computed_at=computed_at,
        )
    return result


def _wire_or_none(scored: ScoredObject | None) -> FavoriteObject | None:
    return scored.to_wire() if scored is not None else None


# ---------------------------------------------------------------------------
# Live (MatchInfo-only) profile parts
# ---------------------------------------------------------------------------

_MIN_BEST_GENERAL_GAMES = 10
_MIN_BEST_MAP_GAMES = 5
_MIN_OPPONENT_MEETINGS = 10
_MIN_TEAMMATE_GAMES = 5


def compute_live_profile(
    games: list[MatchInfo],
    player: str,
    synergy_pairs: list[PairSynergy] | None = None,
) -> PlayerProfile:
    """The cheap MatchInfo-derived profile: W/L, generals, maps, people, tempo."""
    # `player` must be canonical. `computed` stays None for the route to attach. The
    # favorite teammate falls back to most games together.
    wins = 0
    losses = 0
    general_wl: dict[General, list[int]] = defaultdict(lambda: [0, 0])
    map_wl: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    opponent_wl: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    teammate_games: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    win_durations: list[float] = []
    loss_durations: list[float] = []
    general_win_rate_points: dict[General, list[GeneralWinRatePoint]] = defaultdict(
        list
    )

    # Chronological order so the per-general running series below traces the
    # record as it actually evolved; every other aggregate here is
    # order-independent so sorting doesn't change them.
    for game in sorted(games, key=lambda g: g.timestamp):
        roster = game.roster()
        me = None
        for p in roster.participants:
            if resolve_player_name(p.name, p.color) == player:
                me = p
                break
        # The known-general check matches the Player Stats page's W/L rule, so
        # the profile record and per-general numbers agree with that page.
        if me is None or not me.has_known_general:
            continue

        my_general = General(me.general)
        wins += me.won
        losses += not me.won
        wl = general_wl[my_general]
        wl[0 if me.won else 1] += 1
        total_on_general = wl[0] + wl[1]
        general_win_rate_points[my_general].append(
            GeneralWinRatePoint(
                date=game.date,
                game_number=total_on_general,
                wins=wl[0],
                losses=wl[1],
                win_rate=round(wl[0] / total_on_general, 3),
            )
        )
        map_name = map_basename(game.map)
        mwl = map_wl[map_name]
        mwl[0 if me.won else 1] += 1
        (win_durations if me.won else loss_durations).append(game.duration_minutes)

        for p in roster.human_participants:
            if p is me:
                continue
            other = resolve_player_name(p.name, p.color)
            if other == player or other in _NON_HUMAN_PLAYERS:
                continue
            if p.team == me.team:
                tg = teammate_games[other]
                tg[0] += 1
                tg[1] += me.won
            else:
                owl = opponent_wl[other]
                owl[0 if me.won else 1] += 1

    def general_stat(general: General, wl: list[int]) -> GeneralProfileStat:
        total = wl[0] + wl[1]
        return GeneralProfileStat(
            general=general,
            games=total,
            wins=wl[0],
            losses=wl[1],
            win_rate=round(wl[0] / total, 3) if total else 0.0,
        )

    generals = sorted(
        (general_stat(g, wl) for g, wl in general_wl.items()),
        key=lambda s: s.games,
        reverse=True,
    )
    most_played_general = generals[0] if generals else None
    general_win_rate_over_time = sorted(
        (
            GeneralWinRateSeries(general=g, points=points)
            for g, points in general_win_rate_points.items()
        ),
        key=lambda s: len(s.points),
        reverse=True,
    )
    eligible_generals = [g for g in generals if g.games >= _MIN_BEST_GENERAL_GAMES]
    best_general = (
        max(eligible_generals, key=lambda s: (s.win_rate, s.games))
        if eligible_generals
        else None
    )

    def map_stat(name: str, wl: list[int]) -> MapProfileStat:
        return MapProfileStat(map=name, games=wl[0] + wl[1], wins=wl[0], losses=wl[1])

    maps = [map_stat(name, wl) for name, wl in map_wl.items()]
    favorite_map = max(maps, key=lambda m: m.games) if maps else None
    eligible_maps = [m for m in maps if m.games >= _MIN_BEST_MAP_GAMES]
    best_map = (
        max(eligible_maps, key=lambda m: (m.wins / m.games, m.games))
        if eligible_maps
        else None
    )

    def opponent_stat(name: str, wl: list[int]) -> OpponentProfileStat:
        return OpponentProfileStat(name=name, wins=wl[0], losses=wl[1])

    frequent_opponents = [
        opponent_stat(name, wl)
        for name, wl in opponent_wl.items()
        if wl[0] + wl[1] >= _MIN_OPPONENT_MEETINGS
    ]
    nemesis = (
        min(
            frequent_opponents,
            key=lambda o: (o.wins / (o.wins + o.losses), -(o.wins + o.losses)),
        )
        if frequent_opponents
        else None
    )
    favorite_victim = (
        max(
            frequent_opponents,
            key=lambda o: (o.wins / (o.wins + o.losses), o.wins + o.losses),
        )
        if frequent_opponents
        else None
    )

    favorite_teammate = _pick_favorite_teammate(player, teammate_games, synergy_pairs)

    return PlayerProfile(
        player=player,
        games=wins + losses,
        wins=wins,
        losses=losses,
        generals=generals,
        general_win_rate_over_time=general_win_rate_over_time,
        most_played_general=most_played_general,
        best_general=best_general,
        favorite_map=favorite_map,
        best_map=best_map,
        favorite_teammate=favorite_teammate,
        nemesis=nemesis,
        favorite_victim=favorite_victim,
        avg_win_duration_minutes=_round_or_none(_mean(win_durations)),
        avg_loss_duration_minutes=_round_or_none(_mean(loss_durations)),
        computed=None,
    )


def _round_or_none(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


def _pick_favorite_teammate(
    player: str,
    teammate_games: dict[str, list[int]],  # name -> [games together, wins together]
    synergy_pairs: list[PairSynergy] | None,
) -> TeammateProfileStat | None:
    """Highest-z synergy pair when one qualifies, otherwise the most frequent teammate."""
    if synergy_pairs:
        mine = [p for p in synergy_pairs if player in (p.player_a, p.player_b)]
        if mine:
            best = max(mine, key=lambda p: p.z_score)
            other = best.player_b if best.player_a == player else best.player_a
            counts = teammate_games.get(
                other, [best.games_together, best.wins_together]
            )
            return TeammateProfileStat(
                name=other,
                games_together=counts[0],
                wins_together=counts[1],
                synergy=round(best.win_rate_delta, 3),
            )
    frequent = {
        name: counts
        for name, counts in teammate_games.items()
        if counts[0] >= _MIN_TEAMMATE_GAMES
    }
    if not frequent:
        return None
    name, counts = max(frequent.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    return TeammateProfileStat(
        name=name, games_together=counts[0], wins_together=counts[1], synergy=None
    )
