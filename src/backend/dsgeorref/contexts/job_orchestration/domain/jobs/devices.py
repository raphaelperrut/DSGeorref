"""EPIC-019 Lote 3 rules: GPU device placement and the recorded CPU fallback (REQ-RES-001).

VRAM is not pooled: a stage's VRAM is reserved on one device, the one with the most
room left. A gpu stage that no device can take may run on CPU instead, with the
demand of the fallback class, when the machine has no GPU at all or after it waited
for VRAM longer than allowed; kinds that cannot run on CPU are denied and keep waiting.
"""

from collections.abc import Mapping
from datetime import datetime

from .governor import Capacity, ResourceProfile


def place(capacity: Capacity, reserved: Mapping[int, int], vram: int) -> int | None:
    """The device index that can hold `vram` more bytes with most room left, or None."""
    best: tuple[int, int] | None = None
    for index, budget in capacity.devices:
        room = budget - reserved.get(index, 0)
        if room >= vram and (best is None or room > best[1]):
            best = (index, room)
    return None if best is None else best[0]


def fallback_due(
    profile: ResourceProfile,
    capacity: Capacity | None,
    unit: Mapping[str, object],
    reason: str | None,
    now: datetime,
) -> bool:
    """A gpu stage held back by VRAM falls back to CPU: at once without any GPU, else
    after waiting `after_seconds`; never for a denied kind or another reason."""
    fallback = profile.fallback
    if reason != "vram" or capacity is None or unit["resource_class"] != "gpu":
        return False
    if unit["kind"] in fallback.denied_kinds:
        return False
    if not capacity.devices:
        return True
    since = unit.get("waiting_since")
    if not isinstance(since, datetime):
        return False
    return (now - since).total_seconds() >= fallback.after_seconds
