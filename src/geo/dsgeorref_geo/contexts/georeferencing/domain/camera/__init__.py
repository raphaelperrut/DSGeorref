"""The camera, the pose and the rule of the product (EPIC-111, ADR-062): the camera profile,
the pinhole model over a terrain model, and when the orthophoto is the product."""

from .document import CAMERA_POSE_VERSION, PoseRecord, parse_camera_pose, pose_document
from .pinhole import Elevation, Pose, pose_of
from .profile import CAMERA_PROFILE_VERSION, CameraProfile, parse_camera_profile
from .project import (
    GEOREF_PROJECT_VERSION,
    GeorefProject,
    canonical_sha256,
    parse_georef_project,
)
from .rule import (
    ORTHO_PROFILE_VERSION,
    REASONS,
    Decision,
    Fit,
    Gate,
    OrthoProfile,
    Refine,
    camera_gates,
    choose,
    parse_ortho_profile,
)

__all__ = [
    "CAMERA_POSE_VERSION",
    "CAMERA_PROFILE_VERSION",
    "GEOREF_PROJECT_VERSION",
    "ORTHO_PROFILE_VERSION",
    "REASONS",
    "CameraProfile",
    "Decision",
    "Elevation",
    "Fit",
    "Gate",
    "GeorefProject",
    "OrthoProfile",
    "Pose",
    "PoseRecord",
    "Refine",
    "camera_gates",
    "canonical_sha256",
    "choose",
    "parse_camera_pose",
    "parse_camera_profile",
    "parse_georef_project",
    "parse_ortho_profile",
    "pose_document",
    "pose_of",
]
