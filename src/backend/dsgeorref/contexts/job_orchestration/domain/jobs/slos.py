"""EPIC-069 Lote 4: service level objectives of the scheduler, per class (REQ-SMO-003).

Owner decision 4 of #233: the limits are a versioned, provisional profile; they are
evaluated when read, with no background process, and a violation is state in the API (the
delivery of alerts belongs to EPIC-039). The five signals:

- wait: a stage waits for the governor longer than its class allows;
- starvation: a stage waits far longer, past its class's starvation limit;
- stalled_job: a running job, not paused, with nothing running and no attempt started or
  ended for too long;
- stuck_lease: a running stage whose lease expired long ago and was not recovered;
- breaker: a kind whose circuit is open and that has not run once successfully since its
  current streak of lost leases began, for too long.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .model import RESOURCE_CLASSES, JobError

SIGNALS = ("wait", "starvation", "stalled_job", "stuck_lease", "breaker")
MAX_SECONDS = 7 * 86400


def _seconds(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= MAX_SECONDS:
        raise JobError("invalid_input")
    return value


def _per_class(value: Any) -> dict[str, int]:
    if not isinstance(value, Mapping) or set(value) != set(RESOURCE_CLASSES):
        raise JobError("invalid_input")
    return {name: _seconds(value[name]) for name in sorted(RESOURCE_CLASSES)}


@dataclass(frozen=True)
class SloProfile:
    wait_seconds: Mapping[str, int]
    starvation_seconds: Mapping[str, int]
    stalled_job_seconds: int
    stuck_lease_seconds: int
    breaker_seconds: int

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "SloProfile":
        try:
            slos = document["slos"]
            wait, starvation = (
                _per_class(slos["wait_seconds"]),
                _per_class(slos["starvation_seconds"]),
            )
            singles = (
                slos["stalled_job_seconds"],
                slos["stuck_lease_seconds"],
                slos["breaker_seconds"],
            )
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error
        if any(starvation[name] <= wait[name] for name in RESOURCE_CLASSES):
            raise JobError("invalid_input")  # starvation is the worse of the two waits
        stalled, stuck, breaker = (_seconds(value) for value in singles)
        return cls(wait, starvation, stalled, stuck, breaker)

    def objectives(self) -> dict[str, Any]:
        return {
            "waitSeconds": dict(self.wait_seconds),
            "starvationSeconds": dict(self.starvation_seconds),
            "stalledJobSeconds": self.stalled_job_seconds,
            "stuckLeaseSeconds": self.stuck_lease_seconds,
            "breakerSeconds": self.breaker_seconds,
        }


@dataclass(frozen=True)
class Violation:
    signal: str
    count: int
    worst_seconds: float
    resource_class: str | None = None
    kind: str | None = None

    def view(self) -> dict[str, Any]:
        return {
            "signal": self.signal,
            "resourceClass": self.resource_class,
            "kind": self.kind,
            "count": self.count,
            "worstSeconds": round(self.worst_seconds, 1),
        }
