"""Per-player opening build order, with runs of identical builds collapsed."""

from __future__ import annotations

from collections import defaultdict

from .api_types import BuildOrder, BuildOrderEntry, Upgrades
from .cncstats_model.zhreplay import EnhancedReplayV2
from .replay_helpers import clean_object_name, is_initial_seed_frame
from .utils import minutes_per_step

# Number of (collapsed) rows kept per category.
_MAX_ROWS = 10

# Name substrings marking economy units, which flood the early list and are dimmed.
_ECONOMY_UNIT_KEYWORDS = ("worker", "dozer", "supplytruck", "chinook")


def is_economy_unit(cleaned_name: str) -> bool:
    low = cleaned_name.lower()
    return any(keyword in low for keyword in _ECONOMY_UNIT_KEYWORDS)


def _collapse_runs(entries: list[BuildOrderEntry], limit: int) -> list[BuildOrderEntry]:
    """Collapse consecutive same-name entries, then cap at `limit` rows."""
    # `entries` must be chronological. Cost stays per unit.
    collapsed: list[BuildOrderEntry] = []
    for entry in entries:
        if collapsed and collapsed[-1].name == entry.name:
            prev = collapsed[-1]
            collapsed[-1] = BuildOrderEntry(
                at_minute=prev.at_minute,
                end_minute=entry.at_minute,
                name=prev.name,
                cost=prev.cost,
                count=prev.count + 1,
                is_economy=prev.is_economy,
            )
        else:
            collapsed.append(entry)
    return collapsed[:limit]


def build_order_from_replay(
    replay: EnhancedReplayV2,
    name_by_idx: dict[int, str],
    upgrades_by_player: dict[str, Upgrades],
) -> dict[str, BuildOrder]:
    """First `_MAX_ROWS` collapsed buildings, units and upgrades per player."""
    scale = minutes_per_step(replay)
    buildings: dict[str, list[BuildOrderEntry]] = defaultdict(list)
    units: dict[str, list[BuildOrderEntry]] = defaultdict(list)
    if replay.stats is not None:
        for bev in sorted(replay.stats.build_events, key=lambda e: e.frame):
            if is_initial_seed_frame(bev.frame):
                continue
            name = name_by_idx.get(bev.player)
            if name is None:
                continue
            cleaned = clean_object_name(bev.object)
            if bev.object_type == "structure":
                buildings[name].append(
                    BuildOrderEntry(
                        at_minute=bev.frame * scale, name=cleaned, cost=bev.cost
                    )
                )
            else:
                units[name].append(
                    BuildOrderEntry(
                        at_minute=bev.frame * scale,
                        name=cleaned,
                        cost=bev.cost,
                        is_economy=is_economy_unit(cleaned),
                    )
                )

    upgrades: dict[str, list[BuildOrderEntry]] = {}
    for player_name, ups in upgrades_by_player.items():
        ordered = sorted(ups.upgrades, key=lambda u: u.at_minute)
        upgrades[player_name] = [
            BuildOrderEntry(
                at_minute=u.at_minute,
                name=clean_object_name(u.upgrade_name),
                cost=u.cost,
            )
            for u in ordered
        ]

    all_names = set(buildings) | set(units) | set(upgrades)
    return {
        name: BuildOrder(
            buildings=_collapse_runs(buildings.get(name, []), _MAX_ROWS),
            units=_collapse_runs(units.get(name, []), _MAX_ROWS),
            upgrades=_collapse_runs(upgrades.get(name, []), _MAX_ROWS),
        )
        for name in all_names
    }
