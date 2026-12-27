"""How long a lot still takes: from the last lots of this server, or from a reference until
there is one (EPIC-113 Lote 3). An estimate, never a promise: it always says what it is."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

from .stages import SEARCH, STAGES

VERSION = "0.1.0"
RECENT = 5
AROUND = 0.1
MEASURED, REFERENCE = "measured", "reference"


@dataclass(frozen=True)
class Times:
    """Seconds of each stage: a fixed part and a part for each photo."""

    fixed: Mapping[str, float]
    per_photo: Mapping[str, float]

    def of(self, stage: str, photos: int) -> float:
        return self.fixed.get(stage, 0.0) + self.per_photo.get(stage, 0.0) * photos

    def around_a_region(self) -> "Times":
        """The search of some 25 sheets, each seen in more turns, in the place of 3.055."""
        return Times({**self.fixed, SEARCH: self.fixed.get(SEARCH, 0.0) * AROUND}, self.per_photo)


def reference(document: Mapping[str, Any], gpu: bool) -> Times:
    if document.get("version") != VERSION:
        raise ValueError("unknown reference times")
    chosen = document["gpu" if gpu else "cpu"]
    if set(chosen) != set(STAGES):
        raise ValueError("a stage without a reference time")
    return Times(
        {stage: float(chosen[stage]["fixed_s"]) for stage in STAGES},
        {stage: float(chosen[stage]["per_photo_s"]) for stage in STAGES},
    )


def seconds_of(
    stage: str, photos: int, last: Sequence[tuple[int, Mapping[str, float]]], start: Times
) -> tuple[float, str]:
    """Of the last lots that went through the stage. The search does not depend on how many
    photos there are; the other stages do."""
    seen = [(n, times[stage]) for n, times in last if stage in times and n > 0][:RECENT]
    if not seen:
        return start.of(stage, photos), REFERENCE
    if stage == SEARCH:
        return median(seconds for _n, seconds in seen), MEASURED
    return median(seconds / n for n, seconds in seen) * photos, MEASURED


@dataclass(frozen=True)
class Now:
    stage: str | None
    elapsed_s: float
    done: int | None = None
    total: int | None = None


def remaining(
    photos: int, now: Now, last: Sequence[tuple[int, Mapping[str, float]]], start: Times
) -> dict[str, Any]:
    """Seconds to the end. Inside the stage, what was counted is worth more than the estimate."""
    begun = STAGES.index(now.stage) if now.stage else 0
    left, basis = 0.0, MEASURED
    for stage in STAGES[begun:]:
        whole, source = seconds_of(stage, photos, last, start)
        if stage == now.stage:
            whole = max(whole - now.elapsed_s, whole * 0.05)
            if stage == SEARCH and now.done and now.total:
                whole = now.elapsed_s * (now.total - now.done) / now.done
        left += whole
        basis = REFERENCE if source == REFERENCE else basis
    return {"seconds": round(left), "basis": basis}
