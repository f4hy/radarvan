"""The `@derived` decorator and the registry of everything wearing it."""
# Bounded, locked, versioned and keyed by construction; tests walk REGISTRY to check.
# No `ttl=` on purpose: the version token already says when an entry is stale.

from __future__ import annotations

import inspect
import threading
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from typing import Any, cast

import structlog
from cachetools import LRUCache, cached

from .versions import Dependency

logger = structlog.get_logger(__name__)

# Distinct from any value a caller could pass, so "argument omitted" is
# distinguishable from "argument passed as None" when building a key.
_MISSING = object()


@dataclass(frozen=True, slots=True)
class Parameter:
    """One key-carrying parameter, resolved once at decoration time."""

    name: str
    index: int
    default: Any

    def extract(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        if self.name in kwargs:
            return kwargs[self.name]
        if self.index < len(args):
            return args[self.index]
        # A required parameter that is genuinely absent still reaches the wrapped
        # function, which raises the normal TypeError. Keying it as _MISSING just
        # keeps that call from colliding with a real one in the meantime.
        return self.default


@dataclass(frozen=True, slots=True)
class Derivation:
    """One registered derivation, as the enforcement tests see it."""

    name: str
    module: str
    dependency: Dependency
    # The parameter the dependency observes its generation through, or None (MODEL).
    bound_param: str | None
    # The parameters that make up the per-call key: everything the dependency
    # does not bind. Empty for the many derivations that take only a manager.
    key_params: tuple[Parameter, ...]
    lock: threading.Lock = field(compare=False)
    cache_clear: Callable[[], None] = field(compare=False)
    cache: LRUCache[Any, Any] = field(compare=False)

    @property
    def qualified_name(self) -> str:
        return f"{self.module}.{self.name}"

    @property
    def maxsize(self) -> int:
        # cachetools types maxsize as float (it allows inf for a getsizeof cache);
        # every cache here is built with an int.
        return int(self.cache.maxsize)


REGISTRY: list[Derivation] = []
_registry_lock = threading.Lock()


def _resolve_binding(
    func: Callable[..., Any], on: Dependency
) -> tuple[Parameter | None, tuple[Parameter, ...]]:
    """Split a signature into the parameter the dependency binds, and the rest."""
    # Runs at import, so a renamed parameter fails there and not on a request.
    where = f"{func.__module__}.{func.__name__}"
    parameters = list(inspect.signature(func).parameters.values())
    for p in parameters:
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            raise TypeError(
                f"{where} takes *args/**kwargs, which cannot be keyed by "
                f"position. Give it explicit parameters."
            )

    names = [p.name for p in parameters]
    bound_names = [n for n in (on.probe_param, on.value_param) if n is not None]
    present = [n for n in bound_names if n in names]

    if bound_names and not present:
        raise TypeError(
            f"{where} derives from {on.name!r}, which is observed through a "
            f"{' or '.join(repr(n) for n in bound_names)} argument, but its "
            f"parameters are {names}. Rename the parameter to match."
        )
    if len(present) > 1:
        raise TypeError(
            f"{where} has both {present} in its signature; {on.name!r} cannot "
            f"tell which one carries its input. Keep exactly one."
        )

    bound = present[0] if present else None
    resolved = [
        Parameter(
            name=p.name,
            index=i,
            default=_MISSING if p.default is p.empty else p.default,
        )
        for i, p in enumerate(parameters)
    ]
    binding = next((p for p in resolved if p.name == bound), None)
    key_params = tuple(p for p in resolved if p.name != bound)
    return binding, key_params


def derived[F: Callable[..., Any]](*, on: Dependency, maxsize: int) -> Callable[[F], F]:
    """Memoize a derivation over the versioned input `on`."""
    # The key is (dependency token, every other argument).
    if maxsize < 1:
        raise ValueError(f"maxsize must be at least 1, got {maxsize}")

    def decorate(func: F) -> F:
        cache_obj: LRUCache[Any, Any] = LRUCache(maxsize=maxsize)
        lock = threading.Lock()
        binding, key_params = _resolve_binding(func, on)
        # Decided once from the signature: CORPUS offers both bindings, and guessing per
        # call goes wrong.
        token_of = (
            on.token_from_value
            if binding is not None and binding.name == on.value_param
            else on.token_from_probe
        )

        def full_key(*args: Any, **kwargs: Any) -> Hashable:
            source = binding.extract(args, kwargs) if binding is not None else None
            return (
                token_of(source),
                tuple(p.extract(args, kwargs) for p in key_params),
            )

        # condition= makes concurrent misses of one key wait for the first. The warm
        # thread and a request always race after an invalidate. The key is computed
        # outside the lock because that can hit the database.
        wrapper = cached(
            cache=cache_obj,
            key=full_key,
            lock=lock,
            condition=threading.Condition(lock),
        )(func)

        with _registry_lock:
            if any(
                d.name == func.__name__ and d.module == func.__module__
                for d in REGISTRY
            ):
                raise RuntimeError(
                    f"derivation {func.__module__}.{func.__name__} registered twice"
                )
            REGISTRY.append(
                Derivation(
                    name=func.__name__,
                    module=func.__module__,
                    dependency=on,
                    bound_param=binding.name if binding is not None else None,
                    key_params=key_params,
                    lock=lock,
                    cache_clear=wrapper.cache_clear,
                    cache=cache_obj,
                )
            )
        return cast(F, wrapper)

    return decorate


def invalidate(*dependencies: Dependency) -> None:
    """Mark inputs as changed; every derivation over them re-derives on next read."""
    # The epoch bump is what makes it correct. Emptying the caches only saves memory: a
    # superseded generation of matches is ~20 MB on a 512 MB dyno.
    for dependency in dependencies:
        epoch = dependency.bump()
        swept = 0
        for derivation in REGISTRY:
            if derivation.dependency is dependency:
                derivation.cache_clear()
                swept += 1
        logger.debug(
            "invalidated", dependency=dependency.name, epoch=epoch, swept=swept
        )


def clear_all() -> None:
    """Empty every registered cache. Tests only; production uses `invalidate()`."""
    for derivation in REGISTRY:
        derivation.cache_clear()


def describe() -> list[str]:
    """One line per derivation. For debugging and the registry tests' failure output."""
    return [
        f"{d.qualified_name} on={d.dependency.name} maxsize={d.maxsize} "
        f"key={[p.name for p in d.key_params]} size={len(d.cache)}"
        for d in sorted(REGISTRY, key=lambda d: d.qualified_name)
    ]
