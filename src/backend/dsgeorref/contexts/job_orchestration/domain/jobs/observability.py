"""EPIC-069: the scheduler's own signals, read from PostgreSQL (REQ-SMO-001/002, ADR-040).

Metrics carry only labels from closed sets (Owner decision 2 of #233): a kind the resource
profile does not declare counts as `other`, so a plan with new kinds never adds series.

The ETA (Owner decision 3) is a range with a confidence, from the observed duration of
stages of the same kind on this machine; with too few samples it is unknown, never a guess.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .model import JobError

MIN_WINDOW, MAX_WINDOW = 60, 86400


@dataclass(frozen=True)
class ObservabilityProfile:
    window_seconds: int
    other_kind: str

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "ObservabilityProfile":
        try:
            metrics = document["metrics"]
            window, other = metrics["window_seconds"], metrics["other_kind"]
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error
        if type(window) is not int or not MIN_WINDOW <= window <= MAX_WINDOW:
            raise JobError("invalid_input")
        if other != "other":
            raise JobError("invalid_input")
        return cls(window, other)


CONFIDENCES = ("low", "medium", "high")


@dataclass(frozen=True)
class EtaProfile:
    window_seconds: int
    min_samples: int
    medium_samples: int
    high_samples: int

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "EtaProfile":
        try:
            eta = document["eta"]
            values = (
                eta["window_seconds"],
                eta["min_samples"],
                eta["medium_samples"],
                eta["high_samples"],
            )
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error
        if any(type(value) is not int for value in values):
            raise JobError("invalid_input")
        window, least, medium, high = values
        if not MIN_WINDOW <= window <= 7 * MAX_WINDOW or not 1 <= least <= medium <= high:
            raise JobError("invalid_input")
        return cls(window, least, medium, high)

    def confidence(self, samples: int) -> str:
        if samples >= self.high_samples:
            return "high"
        return "medium" if samples >= self.medium_samples else "low"


@dataclass(frozen=True)
class Remaining:
    """A stage of the job still to run: its kind, and how long it has run if it runs now."""

    kind: str
    running_seconds: float | None = None


@dataclass(frozen=True)
class Sample:
    """Succeeded attempts of a kind inside the window, and their p50 and p95 seconds."""

    count: int
    p50: float
    p95: float


@dataclass(frozen=True)
class Eta:
    state: str  # known, unknown or done
    reason: str | None = None  # why it is unknown: paused or insufficient_samples
    low_seconds: float | None = None
    high_seconds: float | None = None
    confidence: str | None = None
    samples: int = 0


def estimate(
    profile: EtaProfile,
    remaining: Iterable[Remaining],
    samples: Mapping[str, Sample],
    running_now: int,
    slots: int,
    paused: bool = False,
) -> Eta:
    """The time the job still needs, as a range.

    Optimistic: each stage takes its kind's p50 and the job runs `slots` stages at once (its
    admission window, never more than it has left). Pessimistic: each takes the p95 and the
    job keeps only the parallelism it has now (at least one stage). A running stage counts
    what it still has left of that duration. The confidence is the weakest of its kinds."""
    stages = list(remaining)
    if not stages:
        return Eta("done", low_seconds=0.0, high_seconds=0.0)
    if paused:
        return Eta("unknown", "paused")
    kinds = {stage.kind for stage in stages}
    counts = [samples[kind].count if kind in samples else 0 for kind in kinds]
    if min(counts) < profile.min_samples:
        return Eta("unknown", "insufficient_samples", samples=min(counts))
    low = high = 0.0
    for stage in stages:
        sample, ran = samples[stage.kind], stage.running_seconds or 0.0
        low += max(0.0, sample.p50 - ran)
        high += max(0.0, sample.p95 - ran)
    fastest = max(1, min(slots, len(stages)))
    slowest = max(1, min(running_now, len(stages)))
    weakest = min(counts)
    return Eta(
        "known",
        None,
        round(low / fastest, 1),
        round(high / slowest, 1),
        profile.confidence(weakest),
        weakest,
    )
