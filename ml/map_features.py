"""Numeric map features, an alternative to the per-map embedding."""
# Log-scaled because the right tails are heavy; standardised later in `Vocab`.

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

# Order is fixed: it defines the model's map_feat input layout. Don't reorder.
FEATURE_NAMES = ("log_size", "log_money_per_player", "log_oil_per_player")
N_MAP_FEATURES = len(FEATURE_NAMES)


def normalize_map_name(name: str) -> str:
    """Bridge a replay map path to a `MapData` key: basename, folded case, spaces."""
    base = name.rsplit("/", 1)[-1]
    return " ".join(base.strip().lower().split())


def raw_features_from_payload(data: Mapping[str, Any]) -> list[float] | None:
    """Log-scaled, unstandardised features for a map; None without usable geometry."""
    extent = data.get("extent") or {}
    width = extent.get("width")
    height = extent.get("height")
    n_players = len(data.get("player_starts") or [])
    if not width or not height or n_players <= 0:
        return None
    n_supply = len(data.get("supply") or [])
    n_tech = len(data.get("tech") or [])
    return [
        math.log(float(width) * float(height)),
        math.log1p(n_supply / n_players),
        math.log1p(n_tech / n_players),
    ]


def build_table(rows: Iterable[tuple[str, Mapping[str, Any]]]) -> dict[str, list[float]]:
    """`{normalized_map_name: raw_features}` for every map with usable geometry."""
    table: dict[str, list[float]] = {}
    for name, data in rows:
        feats = raw_features_from_payload(data)
        if feats is not None:
            table[normalize_map_name(name)] = feats
    return table
