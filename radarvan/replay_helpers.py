"""Helpers for the replay-extraction modules; import nothing internal here."""

from __future__ import annotations

import re

FACTION_PREFIX_RE = re.compile(r"^(China|America|GLA)")


def clean_object_name(name: str) -> str:
    """Strip general (`Chem_`) and side (`China`) prefixes from an object name."""
    if "_" in name:
        name = name.split("_", 1)[1]
    return FACTION_PREFIX_RE.sub("", name)


def is_initial_seed_frame(frame: int) -> bool:
    """True for events the engine emits at game start, before any player acts."""
    return frame <= 0
