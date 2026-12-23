"""Version tokens: which generation of an input is this?"""
# A token is (epoch, probe). The epoch is bumped by `invalidate()` and catches changed
# content; the probe is a polled DB read that catches changes from outside this process.
# CORPUS's probe sees only new matches, so in-process reparses and overrides must call
# `invalidate()`.

from __future__ import annotations

import functools
import hashlib
import json
import threading
import time
from collections.abc import Callable, Hashable, Sequence
from typing import Any

from pydantic import BaseModel

from ..api_types import MatchInfo
from ..db_utils import ReplayManager

# How long a probe's value is reused before the DB is asked again. Only ever
# delays picking up an *out-of-process* change: anything this process does routes
# through invalidate(), which bumps the epoch and drops the probe immediately.
PROBE_TTL_SECONDS = 60.0

# Distinct from any value a probe can return, so "" (an empty match corpus) is a
# cached answer rather than a cache miss.
_UNPROBED = object()


class Dependency:
    """A named input whose generation a token identifies. Thread-safe."""

    def __init__(
        self,
        name: str,
        probe: Callable[..., Any],
        *,
        probe_param: str | None = None,
        value_param: str | None = None,
        value_revision: Callable[[Any], Hashable] | None = None,
    ) -> None:
        self.name = name
        self._probe = probe
        # The parameter that binds this input: probe_param for a function that reads it
        # itself, value_param for one handed it. Matched by name, so test stubs work and
        # a rename fails at import.
        if (value_param is None) != (value_revision is None):
            raise ValueError(
                f"{name}: value_param and value_revision go together - a value "
                f"binding is a parameter plus the function that reduces it"
            )
        self.probe_param = probe_param
        self.value_param = value_param
        self._value_revision = value_revision
        self._lock = threading.Lock()
        self._epoch = 0
        # _UNPROBED rather than None: an empty database makes _corpus_probe return
        # "", and a falsy-or-None check would treat that as "never probed" and
        # re-query on every single derivation call.
        self._probed: Any = _UNPROBED
        self._probed_at = 0.0

    @property
    def epoch(self) -> int:
        with self._lock:
            return self._epoch

    def bump(self) -> int:
        """Mark this input as changed and return the new epoch."""
        # Also drops the memoized probe, so the next token is current.
        with self._lock:
            self._epoch += 1
            # _probed_at needs no reset: probe() ignores it while _probed is _UNPROBED.
            self._probed = _UNPROBED
            return self._epoch

    def probe(self, source: Any = None) -> Any:
        """The current probe value, re-read at most once per ``PROBE_TTL_SECONDS``."""
        now = time.monotonic()
        with self._lock:
            if (
                self._probed is not _UNPROBED
                and now - self._probed_at < PROBE_TTL_SECONDS
            ):
                return self._probed
        # Outside the lock, which would serialize every derivation behind a DB call. A
        # race only costs a duplicate query.
        value = self._probe() if self.probe_param is None else self._probe(source)
        with self._lock:
            self._probed = value
            self._probed_at = time.monotonic()
        return value

    # Which of these two applies depends on the call, not the dependency. `registry`
    # picks one from the signature at decoration time.

    def token_from_probe(self, source: Any = None) -> tuple[int, Any]:
        """``(epoch, probe)``, for a call that reads this input from the database."""
        return (self.epoch, self.probe(source))

    def token_from_value(self, value: Any) -> tuple[int, Any]:
        """`(epoch, revision(value))`, for a call handed this input directly."""
        if self._value_revision is None:
            raise TypeError(f"{self.name} has no value binding to reduce")
        return (self.epoch, self._value_revision(value))

    def __repr__(self) -> str:
        return f"<Dependency {self.name} epoch={self.epoch}>"


def _corpus_probe(replay_manager: ReplayManager) -> str:
    """Latest match creation time, as a string. Moves when a match is registered."""
    ts = replay_manager.latest_match_created_at()
    return ts.isoformat() if ts else ""


def _maps_probe(replay_manager: ReplayManager) -> str:
    """Row count plus newest `updated_at`, which moves on every map edit."""
    rev = replay_manager.map_registry_revision()
    return f"{rev.rows}:{rev.updated_at.isoformat() if rev.updated_at else ''}"


@functools.cache
def _model_probe() -> str:
    """Fingerprint of the ONNX ensemble's files, read once per process."""
    # Imported here because `ml/` reaches this module, and onnxruntime must stay out of
    # its venv.
    from ..ml_inference import ENSEMBLE_DIR

    parts = []
    for path in sorted(ENSEMBLE_DIR.glob("model-*.onnx")):
        try:
            stat = path.stat()
        except OSError:
            continue
        parts.append(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}")
    # Digested rather than joined: a 30-model ensemble makes a ~2 KB string, and
    # this ends up inside every key of a 256-entry cache.
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


# The matches in the database, and everything that reads like a match: winners,
# rosters, durations, overrides. Bumped by cache.invalidate_match_caches().
def _match_ids(games: Sequence[MatchInfo]) -> frozenset[int]:
    """A corpus's revision by value: its match ids."""
    # Not enough alone, since a reparse keeps the id; the epoch covers that.
    return frozenset(g.id for g in games)


CORPUS = Dependency(
    "corpus",
    _corpus_probe,
    probe_param="replay_manager",
    value_param="games",
    value_revision=_match_ids,
)

# Stored map geometry. Bumped with CORPUS: the same operations change both.
MAPS = Dependency("maps", _maps_probe, probe_param="replay_manager")

# The ONNX ensemble on disk. Cannot change within a process (the sessions are
# lru_cached), so this exists to keep model-derived results from surviving a
# deploy that swaps the ensemble.
MODEL = Dependency("model", _model_probe)

DEPENDENCIES: tuple[Dependency, ...] = (CORPUS, MAPS, MODEL)


def _without_descriptions(node: Any) -> Any:
    """A JSON schema minus its docstrings, keeping any field called description."""
    if isinstance(node, dict):
        return {
            key: _without_descriptions(value)
            for key, value in node.items()
            if not (key == "description" and isinstance(value, str))
        }
    if isinstance(node, list):
        return [_without_descriptions(item) for item in node]
    return node


def schema_hash(model: type[BaseModel]) -> str:
    """A hash of the model's shape, for versioning stored rows."""
    schema = _without_descriptions(model.model_json_schema())
    return hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()[:12]


# The durable tables' versions, listed so one place names every token; the registry
# doesn't manage them. Each is "<logic version>-<schema hash>": bump the logic version
# by hand when a derivation changes.
DURABLE_VERSIONS: tuple[str, ...] = (
    "match_details.DETAILS_VERSION",
    "player_profile.PROFILE_VERSION",
)

# matchup_commentary_cache is absent on purpose: a version bump would re-bill every row.
