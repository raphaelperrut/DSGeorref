"""Offline simulation of recorded scheduler decisions (EPIC-104 Lote 2, REQ-SRP-002).

A scheduler-snapshot/1 carries the inputs and the outcome of one decision. `simulate`
computes the decision again from the inputs alone, with the profile the snapshot names,
and says whether it agrees with what was recorded. Nothing here touches a database, a
broker, a worker, a provider or an image: admission, fairness, breaker, quota, aging,
capacity (backpressure), GPU placement and fallback come from `scheduling.admission`, and
lease and retry outcomes from the retry policy.

The retry backoff carries jitter drawn at random, so a retry decision agrees when the
target is the same and the recorded delay lies in the range the policy allows.

Profiles are found by the SHA-256 the snapshot names (`Library`); a snapshot whose profile
is not in the library cannot be simulated and is `unresolved`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from .fairness import Candidate, Circuit, Contention, Quota, Waiting
from .governor import DIMENSIONS, Capacity, Demand, ResourceProfile
from .model import JobError, RetryPolicy
from .scheduling import SCHEMA, AdmissionInput, admission, admission_outcome

Record = dict[str, Any]
Profile = ResourceProfile | RetryPolicy


@dataclass(frozen=True)
class Simulated:
    """What a simulation found: `agrees` is None when it could not run (`unresolved`)."""

    kind: str
    recorded: Record
    computed: Record | None
    agrees: bool | None


class Library:
    """Profiles by the SHA-256 of their canonical JSON, as snapshots name them."""

    def __init__(self, profiles: Iterable[tuple[Record, Profile]] = ()) -> None:
        self.profiles: dict[str, Profile] = {}
        for ref, profile in profiles:
            self.add(ref, profile)

    def add(self, ref: Record, profile: Profile) -> None:
        digest = ref.get("digest")
        if isinstance(digest, str):
            self.profiles[digest] = profile

    def find(self, ref: Any, kind: type) -> Any:
        digest = ref.get("digest") if isinstance(ref, Mapping) else None
        found = self.profiles.get(digest) if isinstance(digest, str) else None
        return found if isinstance(found, kind) else None


def simulate(
    snapshot: Mapping[str, Any], library: Library, instead: ResourceProfile | None = None
) -> Simulated:
    """Compute the recorded decision again from its inputs; JobError for a snapshot that
    is not scheduler-snapshot/1. `instead` asks what an admission or deferral would have
    been under another resource profile (Lote 3, what-if)."""
    if not isinstance(snapshot, Mapping) or snapshot.get("schema") != SCHEMA:
        raise JobError("invalid_input")
    kind, recorded, profiles = (
        snapshot.get("kind"),
        snapshot.get("outcome"),
        snapshot.get("profiles"),
    )
    if not isinstance(recorded, Mapping) or not isinstance(profiles, Mapping):
        raise JobError("invalid_input")
    if kind in ("admission", "deferral"):
        resource = instead or library.find(profiles.get("resource"), ResourceProfile)
        if resource is None:
            return Simulated(kind, dict(recorded), None, None)
        computed = admission_outcome(admission(resource, decode_admission(snapshot)))
        return Simulated(kind, dict(recorded), computed, computed == dict(recorded))
    if kind == "retry":
        policy = library.find(profiles.get("retry"), RetryPolicy)
        if policy is None:
            return Simulated(kind, dict(recorded), None, None)
        computed = _retry(policy, snapshot["input"])
        low, high = computed["delayRange"]
        agrees = recorded.get("target") == computed["target"] and (
            low <= recorded.get("delaySeconds", -1) <= high
        )
        return Simulated(kind, dict(recorded), computed, agrees)
    raise JobError("invalid_input")


def decode_admission(snapshot: Mapping[str, Any]) -> AdmissionInput:
    """The inputs of an admission or deferral snapshot, as the governor held them."""
    try:
        given, now = snapshot["input"], _instant(snapshot["decidedAt"])
        devices = {int(index): int(used) for index, used in given["devices"].items()}
        return AdmissionInput(
            given["kind"], _candidate(given["candidate"]), _view(given["view"]),
            _capacity(given["capacity"]), devices, now,
        )  # fmt: skip
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise JobError("invalid_input") from error


def _retry(policy: RetryPolicy, given: Mapping[str, Any]) -> Record:
    failure, attempts = given["failureClass"], given["attempts"]
    target, _delay = policy.decide(failure, attempts)
    if target != "pending":
        return {"target": target, "delayRange": [0, 0]}
    low = replace(policy, uniform=lambda: 0.0).backoff(attempts)
    high = replace(policy, uniform=lambda: 1.0).backoff(attempts)
    return {"target": target, "delayRange": [low, high]}


def _instant(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError(value)
    return datetime.fromisoformat(value)


def _maybe(value: Any) -> datetime | None:
    return None if value is None else _instant(value)


def _demand(value: Mapping[str, Any]) -> Demand:
    return Demand(**{name: value[name] for name in DIMENSIONS})


def _candidate(value: Mapping[str, Any]) -> Candidate:
    return Candidate(
        value["unitId"], value["jobId"], value["projectId"], value["resourceClass"],
        _maybe(value["since"]), value["priority"],
    )  # fmt: skip


def _waiting(value: Mapping[str, Any]) -> Waiting:
    return Waiting(
        value["unitId"], value["jobId"], value["projectId"], value["resourceClass"],
        _demand(value["demand"]), _maybe(value["since"]), value["reason"], value["priority"],
    )  # fmt: skip


def _view(value: Mapping[str, Any]) -> Contention:
    circuit, quota = value["circuit"], value["quota"]
    return Contention(
        _demand(value["total"]),
        _demand(value["project"]),
        _demand(value["job"]),
        [_waiting(row) for row in value["waiting"]],
        Circuit(circuit["failures"], _maybe(circuit["lastFailure"]), circuit["running"]),
        Quota(quota["share"], quota["maxStages"]),
        value["projectStages"],
    )


def _capacity(value: Mapping[str, Any] | None) -> Capacity | None:
    if value is None:
        return None
    devices = tuple((int(index), int(budget)) for index, budget in value["devices"])
    return Capacity(_instant(value["recordedAt"]), _demand(value["budget"]), devices)
