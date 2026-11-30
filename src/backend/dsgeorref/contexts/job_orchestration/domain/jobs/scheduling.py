"""Scheduler decisions as pure functions of recorded inputs (EPIC-104 Lote 1, REQ-SRP-001).

`admission` is the whole Resource Governor decision for one stage: the arbitration
(capacity, breaker, quota, shares, interactive reserve, aging), the GPU device and the CPU
fallback. The governor gathers the inputs under its lock and asks this function; the
inputs and the outcome are recorded as a scheduler snapshot (scheduler-snapshot/1), so the
same decision can be computed again offline, without the database or any image (Lote 2).

A snapshot is selective: identifiers, demands, times, counts and the versions and digests
of the profiles. No payload or result reference, no actor, no secret.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from .devices import fallback_due, place
from .fairness import Candidate, Contention, Waiting, arbitrate
from .governor import DIMENSIONS, Capacity, Demand, ResourceProfile

SCHEMA = "scheduler-snapshot/1"
KINDS = ("admission", "deferral", "retry")
Record = dict[str, Any]


@dataclass(frozen=True)
class AdmissionInput:
    """What the governor saw when it decided about one stage."""

    kind: str
    candidate: Candidate
    view: Contention
    capacity: Capacity | None
    devices: Mapping[int, int]  # VRAM already reserved per device index
    now: datetime


@dataclass(frozen=True)
class Admission:
    """None admits the stage with `need` (on `device`, or on CPU after `fallback`);
    otherwise `reason` says why it waits. `first_reason` is what held the GPU stage
    back before it fell back."""

    reason: str | None
    need: Demand
    device: int | None = None
    fallback: str | None = None
    first_reason: str | None = None


def admission(profile: ResourceProfile, given: AdmissionInput) -> Admission:
    who, capacity, now = given.candidate, given.capacity, given.now
    need = profile.demand(given.kind, who.resource_class)
    reason = arbitrate(profile, capacity, given.view, need, who, now)
    device = None
    if reason is None and need.vram_bytes:
        device = None if capacity is None else place(capacity, given.devices, need.vram_bytes)
        reason = "vram" if device is None else None
    if reason is None:
        return Admission(None, need, device)
    unit = {"resource_class": who.resource_class, "kind": given.kind, "waiting_since": who.since}
    if fallback_due(profile, capacity, unit, reason, now):
        target = profile.fallback.to
        cpu = profile.classes[target]
        moved = replace(who, resource_class=target)
        fallback_reason = arbitrate(profile, capacity, given.view, cpu, moved, now)
        if fallback_reason is None:
            return Admission(None, cpu, None, "cpu", reason)
        reason = fallback_reason
    return Admission(reason, need)


def profile_ref(document: Mapping[str, Any]) -> Record:
    """A profile by version and the SHA-256 of its canonical JSON, never by content."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {"version": document.get("version"), "digest": hashlib.sha256(text.encode()).hexdigest()}


def admission_snapshot(given: AdmissionInput, outcome: Admission, context: Record) -> Record:
    """scheduler-snapshot/1 of an admission or a deferral. `context` carries `profiles`,
    `plan` and `runner`, which the governor's caller knows."""
    return {
        "schema": SCHEMA,
        "kind": "admission" if outcome.reason is None else "deferral",
        "decidedAt": given.now.isoformat(),
        **context,
        "input": {
            "kind": given.kind,
            "candidate": _candidate(given.candidate),
            "view": _view(given.view),
            "capacity": _capacity(given.capacity),
            "devices": {str(index): used for index, used in sorted(given.devices.items())},
        },
        "outcome": admission_outcome(outcome),
    }


def admission_outcome(outcome: Admission) -> Record:
    """The outcome of an admission as a snapshot records it (and a replay compares it)."""
    return {
        "reason": outcome.reason,
        "need": _demand(outcome.need),
        "device": outcome.device,
        "fallback": outcome.fallback,
        "firstReason": outcome.first_reason,
    }


def retry_snapshot(
    failure_class: str, attempts: int, target: str, delay: int, now: datetime, context: Record
) -> Record:
    """scheduler-snapshot/1 of what the retry policy decided when an attempt ended."""
    return {
        "schema": SCHEMA,
        "kind": "retry",
        "decidedAt": now.isoformat(),
        **context,
        "input": {"failureClass": failure_class, "attempts": attempts},
        "outcome": {"target": target, "delaySeconds": delay},
    }


def _demand(demand: Demand) -> Record:
    return {name: getattr(demand, name) for name in DIMENSIONS}


def _instant(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _candidate(who: Candidate) -> Record:
    return {
        "unitId": str(who.unit_id),
        "jobId": str(who.job_id),
        "projectId": str(who.project_id),
        "resourceClass": who.resource_class,
        "since": _instant(who.since),
        "priority": who.priority,
    }


def _waiting(row: Waiting) -> Record:
    return {
        "unitId": str(row.unit_id),
        "jobId": str(row.job_id),
        "projectId": str(row.project_id),
        "resourceClass": row.resource_class,
        "demand": _demand(row.demand),
        "since": _instant(row.since),
        "reason": row.reason,
        "priority": row.priority,
    }


def _view(view: Contention) -> Record:
    return {
        "total": _demand(view.total),
        "project": _demand(view.project),
        "job": _demand(view.job),
        "waiting": [_waiting(row) for row in view.waiting],
        "circuit": {
            "failures": view.circuit.failures,
            "lastFailure": _instant(view.circuit.last_failure),
            "running": view.circuit.running,
        },
        "quota": {"share": view.quota.share, "maxStages": view.quota.max_stages},
        "projectStages": view.project_stages,
    }


def _capacity(capacity: Capacity | None) -> Record | None:
    if capacity is None:
        return None
    return {
        "recordedAt": capacity.recorded_at.isoformat(),
        "budget": _demand(capacity.budget),
        "devices": [[index, budget] for index, budget in capacity.devices],
    }
