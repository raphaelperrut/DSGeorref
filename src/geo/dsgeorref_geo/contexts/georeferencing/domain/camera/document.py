"""The `camera-pose` 1.0.0 document (EPIC-111 Lote 2, ADR-062, D6, REQ-ORT-002).

Written as `<pair>.camera.json` next to the homography candidate it names by SHA-256 (the
candidate and the SGV do not change). `pose_document` builds it from what the fit found;
`parse_camera_pose` reads it back, failing closed, for the renderer (Lote 4).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from .pinhole import Pose, pose_of
from .rule import Gate

CAMERA_POSE_VERSION = "1.0.0"
KEYS = {
    "schema_version",
    "pair_id",
    "candidate_sha256",
    "camera_profile",
    "crs",
    "image",
    "status",
    "failure",
    "focal_px",
    "principal_point",
    "rotation",
    "centre",
    "fit",
    "dem",
    "relief_m",
    "gates",
    "plausible",
}


@dataclass(frozen=True)
class PoseRecord:
    """What a fit left for one photo: the pose (None when it failed) and its evidence."""

    pair_id: str
    candidate_sha256: str
    profile: tuple[str, str]  # profile_id, SHA-256 of the camera profile file
    crs: str
    size: tuple[int, int]
    focal_px: float
    principal: tuple[float, float]
    pose: Pose | None
    failure: str | None
    fit: Mapping[str, Any] | None
    dem: Mapping[str, Any] | None
    relief_m: float | None
    gates: tuple[Gate, ...]

    @property
    def plausible(self) -> bool:
        return self.pose is not None and bool(self.gates) and all(g.passed for g in self.gates)


def _round(value: float | None, places: int = 3) -> float | None:
    return None if value is None else round(float(value), places)


def pose_document(record: PoseRecord) -> dict[str, Any]:
    pose = record.pose
    return {
        "schema_version": CAMERA_POSE_VERSION,
        "pair_id": record.pair_id,
        "candidate_sha256": record.candidate_sha256,
        "camera_profile": {"profile_id": record.profile[0], "sha256": record.profile[1]},
        "crs": record.crs,
        "image": {"width": record.size[0], "height": record.size[1]},
        "status": "failed" if pose is None else "estimated",
        "failure": record.failure,
        "focal_px": round(record.focal_px, 3),
        "principal_point": [record.principal[0], record.principal[1]],
        "rotation": None if pose is None else [[float(v) for v in row] for row in pose.rotation],
        "centre": None if pose is None else [round(float(v), 3) for v in pose.centre],
        "fit": None if pose is None else dict(record.fit or {}),
        "dem": None if record.dem is None else dict(record.dem),
        "relief_m": _round(record.relief_m, 1),
        "gates": [
            {"gate": g.gate, "value": _round(g.value), "passed": g.passed} for g in record.gates
        ],
        "plausible": record.plausible,
    }


def parse_camera_pose(document: Any) -> tuple[Mapping[str, Any], Pose | None]:
    """The document, checked, and its pose (None for a failed fit)."""
    w = "pose da câmera"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente as do camera-pose 1.0.0")
    if document["schema_version"] != CAMERA_POSE_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {CAMERA_POSE_VERSION}")
    if document["status"] == "failed":
        if document["rotation"] is not None or document["plausible"]:
            raise GeoreferencingError(f"{w}: ajuste falho não tem pose nem é plausível")
        return document, None
    if document["status"] != "estimated":
        raise GeoreferencingError(f"{w}: status deve ser estimated ou failed")
    pose = pose_of(
        document["rotation"],
        document["centre"],
        document["focal_px"],
        document["principal_point"],
    )
    return document, pose
