"""The one registry for in-process derivations: declare the input, get the rest."""
# @derived(on=CORPUS, maxsize=1) supplies the bound, the lock and a versioned key.
# `invalidate(CORPUS)` then covers every derivation over it.

from .registry import REGISTRY, Derivation, clear_all, derived, describe, invalidate
from .versions import CORPUS, DEPENDENCIES, DURABLE_VERSIONS, MAPS, MODEL, Dependency

__all__ = [
    "CORPUS",
    "DEPENDENCIES",
    "DURABLE_VERSIONS",
    "MAPS",
    "MODEL",
    "REGISTRY",
    "Dependency",
    "Derivation",
    "clear_all",
    "derived",
    "describe",
    "invalidate",
]
