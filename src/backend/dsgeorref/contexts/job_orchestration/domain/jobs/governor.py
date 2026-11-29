"""EPIC-019 Resource Governor rules: demands, capacity and the admission decision.

Pure domain: no I/O (REQ-RES-001, ADR-039). A stage starts only if what the running
stages reserve plus its own demand fits the capacity of the machine. Capacity comes
from the latest hardware snapshot (BC-014) minus a headroom; a missing or stale
snapshot admits nothing (fail-closed).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.jobs.model import RESOURCE_CLASSES, JobError

DIMENSIONS = ("memory_bytes", "cpu_millicores", "temp_disk_bytes", "vram_bytes")
PRIORITIES = ("low", "normal", "high")  # a job's priority (EPIC-068)


@dataclass(frozen=True)
class Demand:
    """Peak resources one stage holds while it runs."""

    memory_bytes: int = 0
    cpu_millicores: int = 0
    temp_disk_bytes: int = 0
    vram_bytes: int = 0

    def __post_init__(self) -> None:
        for name in DIMENSIONS:
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise JobError("invalid_input")

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "Demand":
        if not isinstance(document, Mapping) or set(document) != set(DIMENSIONS):
            raise JobError("invalid_input")
        return cls(**{name: document[name] for name in DIMENSIONS})

    def __add__(self, other: "Demand") -> "Demand":
        return Demand(*(getattr(self, n) + getattr(other, n) for n in DIMENSIONS))

    def record(self) -> dict[str, int]:
        return {f"reserved_{name}": getattr(self, name) for name in DIMENSIONS}


@dataclass(frozen=True)
class Capacity:
    recorded_at: datetime
    budget: Demand
    # VRAM budget per present GPU device, by index: a stage's VRAM lives on one device.
    devices: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class Fallback:
    """A gpu stage may run on CPU with the demand of `to`, when no device can take it."""

    to: str
    after_seconds: int
    denied_kinds: frozenset[str]

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "Fallback":
        try:
            to, after = document["to"], document["after_seconds"]
            denied = frozenset(document["denied_kinds"])
        except (KeyError, TypeError) as error:
            raise JobError("invalid_input") from error
        if to not in RESOURCE_CLASSES or to == "gpu" or type(after) is not int or after < 1:
            raise JobError("invalid_input")
        return cls(to, after, denied)


@dataclass(frozen=True)
class Fairness:
    weights: Mapping[str, int]
    aging_seconds: int
    project_share: float
    job_share: float
    interactive_reserve_ratio: float
    circuit_failures: int
    circuit_window_seconds: int
    circuit_cooldown_seconds: int
    fresh_defers: int
    # EPIC-068: the aging of a job's stages is multiplied by its priority's factor.
    priorities: Mapping[str, float] = field(
        default_factory=lambda: MappingProxyType({"low": 0.25, "normal": 1.0, "high": 4.0})
    )

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "Fairness":
        try:
            weights, circuit = dict(document["weights"]), document["circuit"]
            ratios = (document["project_share"], document["job_share"])
            reserve = document["interactive_reserve_ratio"]
            counts = (
                document["aging_seconds"],
                circuit["failures"],
                circuit["window_seconds"],
                circuit["cooldown_seconds"],
                document["contention_fresh_defers"],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise JobError("invalid_input") from error
        if set(weights) != set(RESOURCE_CLASSES):
            raise JobError("invalid_input")
        if any(type(v) is not int or v < 1 for v in (*weights.values(), *counts)):
            raise JobError("invalid_input")
        if any(type(v) not in (int, float) or not 0 < v <= 1 for v in ratios):
            raise JobError("invalid_input")
        if type(reserve) not in (int, float) or not 0 <= reserve < 1:
            raise JobError("invalid_input")
        return cls(
            weights,
            counts[0],
            float(ratios[0]),
            float(ratios[1]),
            float(reserve),
            *counts[1:],
            priorities=_priorities(document.get("priority_factors")),
        )

    def age(
        self, resource_class: str, since: datetime | None, now: datetime, priority: str = "normal"
    ) -> float:
        """Waiting seconds times the class weight and the job's priority factor: interactive
        ages fastest, and a high-priority job's stages age faster than a normal one's."""
        if since is None:
            return 0.0
        waited = (now - since).total_seconds()
        return waited * self.weights[resource_class] * self.priorities[priority]


def _priorities(document: Any) -> Mapping[str, float]:
    """EPIC-068: one factor per priority; normal is 1, low at most 1, high at least 1."""
    if not isinstance(document, Mapping) or set(document) != set(PRIORITIES):
        raise JobError("invalid_input")
    factors = {name: document[name] for name in PRIORITIES}
    if any(type(v) not in (int, float) or v <= 0 for v in factors.values()):
        raise JobError("invalid_input")
    if factors["normal"] != 1 or not factors["low"] <= 1 <= factors["high"]:
        raise JobError("invalid_input")
    return MappingProxyType({name: float(value) for name, value in factors.items()})


@dataclass(frozen=True)
class ResourceProfile:
    """The resource profile contract: demands per class (and per kind), headroom, freshness."""

    classes: Mapping[str, Demand]
    kinds: Mapping[str, Demand]
    headroom_ratio: float
    max_snapshot_age_seconds: int
    temp_disk_label: str
    defer_seconds: int
    fairness: Fairness
    fallback: Fallback
    wake: int = 4  # deferred stages offered again when a reservation is returned

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "ResourceProfile":
        try:
            classes = {name: Demand.load(value) for name, value in document["classes"].items()}
            kinds = {name: Demand.load(value) for name, value in document["kinds"].items()}
            capacity, admission = document["capacity"], document["admission"]
            headroom = capacity["headroom_ratio"]
            age, label = capacity["max_snapshot_age_seconds"], capacity["temp_disk_label"]
            defer, wake = admission["defer_seconds"], admission["wake_on_release"]
            fairness = Fairness.load(document["fairness"])
            fallback = Fallback.load(document["fallback"])
        except (KeyError, TypeError, AttributeError) as error:
            raise JobError("invalid_input") from error
        if set(classes) != set(RESOURCE_CLASSES):
            raise JobError("invalid_input")  # every unit has a class: none runs undeclared
        if type(headroom) not in (int, float) or not 0 <= headroom < 1:
            raise JobError("invalid_input")
        if any(type(v) is not int or v < 1 for v in (age, defer, wake)) or not label:
            raise JobError("invalid_input")
        return cls(classes, kinds, float(headroom), age, label, defer, fairness, fallback, wake)

    def demand(self, kind: str, resource_class: str) -> Demand:
        """A kind declared on its own wins; otherwise its resource class decides."""
        if kind in self.kinds:
            return self.kinds[kind]
        if resource_class not in self.classes:
            raise JobError("invalid_input")
        return self.classes[resource_class]

    def capacity(self, recorded_at: datetime, resources: Mapping[str, Any]) -> Capacity:
        """Budget from a ResourceSnapshot document (OpenAPI API-010), minus the headroom.

        A dimension the snapshot does not report (the temp disk label, a GPU) has no
        budget: a stage that needs it waits."""
        keep = 1 - self.headroom_ratio
        disk = (resources.get("disk") or {}).get(self.temp_disk_label) or {}
        gpu = resources.get("gpu") or {}
        devices = gpu.get("devices") if gpu.get("state") == "present" else []
        vram = sum(int(device["memoryTotalBytes"]) for device in devices or [])
        per_device = tuple(  # BC-014 names each device by index; else its position
            (int(device.get("index", position)), int(int(device["memoryTotalBytes"]) * keep))
            for position, device in enumerate(devices or [])
        )
        budget = Demand(
            memory_bytes=int(int(resources["memory"]["totalBytes"]) * keep),
            cpu_millicores=int(int(resources["cpu"]["logicalCores"]) * 1000 * keep),
            temp_disk_bytes=int(int(disk.get("freeBytes", 0)) * keep),
            vram_bytes=int(vram * keep),
        )
        return Capacity(recorded_at, budget, per_device)


def decide(
    profile: ResourceProfile,
    capacity: Capacity | None,
    reserved: Demand,
    need: Demand,
    now: datetime,
) -> str | None:
    """None admits the stage; otherwise the reason it waits (REQ-DIS-002).

    `capacity_unknown`: no snapshot; `capacity_stale`: older than allowed; otherwise
    the first dimension that does not fit, in DIMENSIONS order."""
    if capacity is None:
        return "capacity_unknown"
    if now - capacity.recorded_at > timedelta(seconds=profile.max_snapshot_age_seconds):
        return "capacity_stale"
    total = reserved + need
    for name in DIMENSIONS:
        if getattr(need, name) and getattr(total, name) > getattr(capacity.budget, name):
            return name.rsplit("_", 1)[0] if name != "cpu_millicores" else "cpu"
    return None
