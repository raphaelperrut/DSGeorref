"""The camera, the pose and the rule of the product (EPIC-111, ADR-062): the camera profile,
the pinhole model over a terrain model, and when the orthophoto is the product."""

from .document import CAMERA_POSE_VERSION, PoseRecord, parse_camera_pose, pose_document
from .pinhole import Elevation, Pose, pose_of
from .profile import CAMERA_PROFILE_VERSION, CameraProfile, parse_camera_profile
from .rule import (
    ORTHO_PROFILE_VERSION,
    REASONS,
    Decision,
    Fit,
    Gate,
    OrthoProfile,
    camera_gates,
    choose,
    parse_ortho_profile,
)

__all__ = [
    "CAMERA_POSE_VERSION",
    "CAMERA_PROFILE_VERSION",
    "ORTHO_PROFILE_VERSION",
    "REASONS",
    "CameraProfile",
    "Decision",
    "Elevation",
    "Fit",
    "Gate",
    "OrthoProfile",
    "Pose",
    "PoseRecord",
    "camera_gates",
    "choose",
    "parse_camera_pose",
    "parse_camera_profile",
    "parse_ortho_profile",
    "pose_document",
    "pose_of",
]
