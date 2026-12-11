"""Matches found once, estimated many times (EPIC-051 Lote 3, decision D4 of the Owner).

Inside `shared_matches()`, the MatchSet of a pair is computed the first time and reused by
every later call with the same inputs and the same matching (preparation, detection,
matching, seed base and, for an AI matcher, the same matcher and pack). Only the
estimation may differ between those calls: that is what `ops georef-estimation-sweep`
varies. Outside the context nothing is kept and every call matches anew, as always.

The matching of a shared pair runs with the seed of the first profile that asked for it
(the seed is derived from the whole profile, estimation included); each estimation still
uses its own profile's seed. A sweep is a calibration tool: the profile it chooses is then
run again from scratch with `ops georef-run`, which reproduces it exactly.
"""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_SHARED: ContextVar[dict[Any, Any] | None] = ContextVar("shared_matches", default=None)


@contextmanager
def shared_matches() -> Iterator[Mapping[Any, Any]]:
    store: dict[Any, Any] = {}
    token = _SHARED.set(store)
    try:
        yield store
    finally:
        _SHARED.reset(token)


def reuse[T](key: Any, compute: Callable[[], T]) -> T:
    store = _SHARED.get()
    if store is None:
        return compute()
    if key not in store:
        store[key] = compute()
    found: T = store[key]
    return found
