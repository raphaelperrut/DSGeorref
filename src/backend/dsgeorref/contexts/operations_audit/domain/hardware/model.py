"""Hardware snapshot, ExecutionProfiles and eligibility (EPIC-082; REQ-HW-001, REQ-SDR-003).

Pure domain: no I/O. A profile is eligible only if the snapshot satisfies every
requirement; otherwise the decision names the first unmet requirement. A declared
fallback is reported as an option, never applied: switching profiles is a decision
the caller records explicitly (no silent GPU-to-CPU fallback).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

SUPPORTED = "1.0.0"
KINDS = ("cpu", "gpu", "hybrid")
GPU_STATES = ("present", "absent", "probe_failed")
EQUIVALENCE = "same_algorithm_same_quality"


class ProfileError(ValueError):
    """The ExecutionProfiles document cannot be trusted; nothing is evaluated."""


@dataclass(frozen=True)
class GpuDevice:
    index: int
    name: str
    memory_total_bytes: int
    memory_free_bytes: int
    driver: str


@dataclass(frozen=True)
class Snapshot:
    captured_at: datetime
    logical_cores: int
    architecture: str
    cpu_model: str
    memory_total_bytes: int
    memory_available_bytes: int
    disks: Mapping[str, tuple[int, int]]  # label -> (total, free)
    gpu_state: str
    gpus: tuple[GpuDevice, ...] = ()

    def __post_init__(self) -> None:
        if self.gpu_state not in GPU_STATES:
            raise ValueError("unknown gpu state")
        if self.gpu_state != "present" and self.gpus:
            raise ValueError("devices without a present gpu state")

    def document(self) -> dict[str, Any]:
        """ResourceSnapshot (OpenAPI API-010) shape."""
        return {
            "capturedAt": self.captured_at.isoformat(),
            "cpu": {
                "logicalCores": self.logical_cores,
                "architecture": self.architecture,
                "model": self.cpu_model,
            },
            "memory": {
                "totalBytes": self.memory_total_bytes,
                "availableBytes": self.memory_available_bytes,
            },
            "disk": {
                label: {"totalBytes": total, "freeBytes": free}
                for label, (total, free) in sorted(self.disks.items())
            },
            "gpu": None
            if self.gpu_state == "absent"
            else {
                "state": self.gpu_state,
                "devices": [
                    {
                        "index": device.index,
                        "name": device.name,
                        "memoryTotalBytes": device.memory_total_bytes,
                        "memoryFreeBytes": device.memory_free_bytes,
                        "driver": device.driver,
                    }
                    for device in self.gpus
                ],
            },
        }


@dataclass(frozen=True)
class Profile:
    id: str
    kind: str
    min_logical_cores: int
    min_memory_bytes: int
    min_disk_free_bytes: Mapping[str, int]
    min_gpu_devices: int
    vram_budget_bytes: int
    determinism: Mapping[str, Any]
    fallback_to: str | None
    fallback_reason: str | None


@dataclass(frozen=True)
class Catalog:
    version: str
    baseline: str
    profiles: tuple[Profile, ...]

    def get(self, profile_id: str) -> Profile:
        for profile in self.profiles:
            if profile.id == profile_id:
                return profile
        raise ProfileError("unknown profile")

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "Catalog":
        try:
            if document["version"] != SUPPORTED:
                raise ProfileError("unsupported profiles version")
            profiles = tuple(_profile(item) for item in document["profiles"])
            catalog = cls(SUPPORTED, document["baseline"], profiles)
        except (KeyError, TypeError, AttributeError) as error:
            raise ProfileError("malformed profiles") from error
        catalog.validate()
        return catalog

    def validate(self) -> None:
        ids = [profile.id for profile in self.profiles]
        if not self.profiles or len(set(ids)) != len(ids):
            raise ProfileError("profiles must be non-empty and uniquely named")
        base = self.get(self.baseline) if self.baseline in ids else None
        # REQ-HW-001: every release runs on CPU alone.
        if base is None or base.kind != "cpu" or base.fallback_to is not None:
            raise ProfileError("baseline must be a CPU profile without fallback")
        for profile in self.profiles:
            if profile.fallback_to is not None:
                self._check_fallback(profile.fallback_to, ids)

    def _check_fallback(self, target_id: str, ids: list[str]) -> None:
        target = self.get(target_id) if target_id in ids else None
        # One hop to a CPU profile: no chains, no cycles, no GPU-to-GPU swaps.
        if target is None or target.kind != "cpu" or target.fallback_to is not None:
            raise ProfileError("fallback must point at a CPU profile")


def _positive(value: Any, *, zero: bool = False) -> int:
    if type(value) is not int or value < (0 if zero else 1):
        raise ProfileError("invalid quantity")
    return value


def _profile(item: Mapping[str, Any]) -> Profile:
    if not isinstance(item["id"], str) or not item["id"] or item["kind"] not in KINDS:
        raise ProfileError("invalid profile identity")
    requires = item["requires"]
    gpu = requires.get("gpu")
    if (item["kind"] == "cpu") != (gpu is None):
        # CPU profiles never need a GPU; GPU and hybrid profiles must budget one.
        raise ProfileError("gpu requirement does not match the profile kind")
    target, reason = _fallback(item["fallback"])
    return Profile(
        item["id"],
        item["kind"],
        _positive(requires["min_logical_cores"]),
        _positive(requires["min_memory_bytes"]),
        _disks(requires.get("min_disk_free_bytes", {})),
        _positive(gpu["min_devices"]) if gpu else 0,
        _positive(gpu["vram_budget_bytes"]) if gpu else 0,
        _determinism(item["determinism"]),
        target,
        reason,
    )


def _disks(declared: Any) -> dict[str, int]:
    if not isinstance(declared, Mapping) or not all(isinstance(key, str) for key in declared):
        raise ProfileError("invalid disk requirement")
    return {label: _positive(value) for label, value in declared.items()}


def _fallback(declared: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Fallback is opt-in, one hop, equivalent by declaration and explained."""
    if declared["allowed"] is False and set(declared) == {"allowed"}:
        return None, None
    if declared["allowed"] is not True:
        raise ProfileError("invalid fallback declaration")
    if declared.get("equivalence") != EQUIVALENCE or not declared.get("reason"):
        raise ProfileError("fallback must be declared equivalent and explained")
    if not isinstance(declared["to"], str):
        raise ProfileError("invalid fallback target")
    return declared["to"], str(declared["reason"])


def _determinism(declared: Mapping[str, Any]) -> dict[str, Any]:
    """REQ-SDR-003: nondeterministic profiles declare repeatability probes and a budget."""
    if declared["class"] == "deterministic" and set(declared) == {"class"}:
        return {"class": "deterministic"}
    if declared["class"] == "nondeterministic" and set(declared) == {
        "class",
        "repeatability_probes",
        "max_consensus_runs",
    }:
        probes = _positive(declared["repeatability_probes"])
        runs = _positive(declared["max_consensus_runs"])
        if probes < 2 or runs < probes:
            raise ProfileError("probes must repeat and fit the consensus budget")
        return {
            "class": "nondeterministic",
            "repeatability_probes": probes,
            "max_consensus_runs": runs,
        }
    raise ProfileError("invalid determinism declaration")


def unmet(profile: Profile, snapshot: Snapshot) -> str | None:
    """First unmet requirement, as a stable reason code; None when eligible."""
    if snapshot.logical_cores < profile.min_logical_cores:
        return "insufficient_cores"
    if snapshot.memory_total_bytes < profile.min_memory_bytes:
        return "insufficient_memory"
    for label, needed in sorted(profile.min_disk_free_bytes.items()):
        if label not in snapshot.disks:
            return "disk_unavailable"
        if snapshot.disks[label][1] < needed:
            return "insufficient_disk"
    if profile.kind == "cpu":
        return None
    if snapshot.gpu_state == "probe_failed":
        return "gpu_probe_failed"
    if snapshot.gpu_state == "absent":
        return "gpu_absent"
    fitting = [d for d in snapshot.gpus if d.memory_total_bytes >= profile.vram_budget_bytes]
    if len(snapshot.gpus) < profile.min_gpu_devices:
        return "insufficient_gpu_devices"
    if len(fitting) < profile.min_gpu_devices:
        return "insufficient_vram"
    return None


def eligibility(catalog: Catalog, snapshot: Snapshot) -> list[dict[str, Any]]:
    """One decision per profile; fallbacks are offered, never taken."""
    decisions = []
    for profile in catalog.profiles:
        reason = unmet(profile, snapshot)
        offered = None
        if reason is not None and profile.fallback_to is not None:
            target = catalog.get(profile.fallback_to)
            if unmet(target, snapshot) is None:
                offered = {"profileId": target.id, "reason": profile.fallback_reason}
        decisions.append(
            {
                "profileId": profile.id,
                "kind": profile.kind,
                "available": reason is None,
                "reasonCode": reason,
                "fallback": offered,
                "determinism": dict(profile.determinism),
                "profileVersions": [catalog.version],
            }
        )
    return decisions
