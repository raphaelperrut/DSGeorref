"""The homography candidate of a target-reference pair (EPIC-023, ADR-045, REQ-HOM-001).

A candidate is what the estimator produced, never a verdict: the SGV (BC-007) accepts or
rejects it. It says which inputs (SHA-256), which profile (hash) and which seed made it,
and with which libraries. A failed estimation is a candidate with `status` failed, a
coded reason and no homography; nothing falls back to another model.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import GeoreferencingError
from .fields import choice, field, integer, number, optional, section
from .spaces import Homography, MapFrame

CANDIDATE_SCHEMA_VERSION = "1.0.0"
FAILURES = (
    "no_overlap",
    "too_few_features",
    "too_few_correspondences",
    "degenerate_configuration",
    "estimation_failed",
    "non_invertible",
)
HEX64 = re.compile(r"^[a-f0-9]{64}$")
COUNTS = ("target_features", "reference_features", "candidates", "inliers")


@dataclass(frozen=True)
class HomographyCandidate:
    candidate_id: str
    target_sha256: str
    target_size: tuple[int, int]  # width, height
    reference_sha256: str
    frame: MapFrame
    window: tuple[float, float, float, float]
    profile: tuple[str, str, str]  # id, version, sha256
    homography: Homography | None
    failure: tuple[str, str] | None  # code, detail
    counts: tuple[int, int, int, int]  # see COUNTS
    residuals: tuple[float, float] | None  # inlier RMSE: target px, reference m
    seed: int
    libraries: Mapping[str, str]

    @property
    def status(self) -> str:
        return "estimated" if self.homography is not None else "failed"


def _sha(record: Mapping[str, Any], where: str) -> str:
    value: str = field(record, "sha256", str, where)
    if not HEX64.match(value):
        raise GeoreferencingError(f"{where}: sha256 inválido")
    return value


def _window(reference: Mapping[str, Any], where: str) -> tuple[float, float, float, float]:
    raw = field(reference, "window", list, where)
    values = [number({"v": v}, "v", where, -1e12, 1e12) for v in raw]
    if len(values) != 4 or not (values[0] < values[2] and values[1] < values[3]):
        raise GeoreferencingError(f"{where}: window deve ser xmin, ymin, xmax, ymax")
    return values[0], values[1], values[2], values[3]


def _outcome(document: Mapping[str, Any], frame: MapFrame) -> tuple[Any, Any, Any]:
    w = "candidato"
    status = choice(document, "status", w, ("estimated", "failed"))
    failure, residuals = optional(document, "failure", w), optional(document, "residuals", w)
    if status == "failed":
        if failure is None or document.get("homography") is not None or residuals is not None:
            raise GeoreferencingError(f"{w}: falha exige failure e nenhuma homografia ou resíduo")
        reason = (choice(failure, "code", w, FAILURES), field(failure, "detail", str, w))
        return None, reason, None
    if failure is not None or residuals is None:
        raise GeoreferencingError(f"{w}: candidato estimado exige resíduos e nenhuma falha")
    errors = (
        number(residuals, "inlier_rmse_target_px", w, 0, 1e12),
        number(residuals, "inlier_rmse_reference_m", w, 0, 1e12),
    )
    return Homography.of(field(document, "homography", list, w), frame), None, errors


def parse_candidate(document: Any) -> HomographyCandidate:
    w = "candidato"
    if field(document, "schema_version", str, w) != CANDIDATE_SCHEMA_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {CANDIDATE_SCHEMA_VERSION}")
    target, reference = section(document, "target", w), section(document, "reference", w)
    profile, counts = section(document, "profile", w), section(document, "correspondences", w)
    determinism = section(document, "determinism", w)
    choice(target, "pixel_space", w, ("target_pixel_corner_origin",))
    choice(reference, "axis_order", w, ("easting_northing",))
    choice(reference, "unit", w, ("metre",))
    frame = MapFrame(field(reference, "crs", str, w))
    homography, failure, residuals = _outcome(document, frame)
    libraries = field(determinism, "libraries", Mapping, w)
    if not libraries or not all(isinstance(v, str) and v for v in libraries.values()):
        raise GeoreferencingError(f"{w}: libraries deve listar as versões usadas")
    found = tuple(integer(counts, k, w, 0) for k in COUNTS)
    return HomographyCandidate(
        candidate_id=field(document, "candidate_id", str, w),
        target_sha256=_sha(target, w),
        target_size=(integer(target, "width", w, 1), integer(target, "height", w, 1)),
        reference_sha256=_sha(reference, w),
        frame=frame,
        window=_window(reference, w),
        profile=(
            field(profile, "profile_id", str, w),
            field(profile, "profile_version", str, w),
            _sha(profile, w),
        ),
        homography=homography,
        failure=failure,
        counts=(found[0], found[1], found[2], found[3]),
        residuals=residuals,
        seed=integer(determinism, "seed", w, 0),
        libraries=dict(libraries),
    )


def candidate_document(candidate: HomographyCandidate) -> dict[str, Any]:
    """The JSON document of a candidate; `parse_candidate` reads it back unchanged."""
    width, height = candidate.target_size
    failure = candidate.failure
    residuals = candidate.residuals
    return {
        "schema_version": CANDIDATE_SCHEMA_VERSION,
        "candidate_id": candidate.candidate_id,
        "status": candidate.status,
        "target": {
            "sha256": candidate.target_sha256,
            "width": width,
            "height": height,
            "pixel_space": "target_pixel_corner_origin",
        },
        "reference": {
            "sha256": candidate.reference_sha256,
            "crs": candidate.frame.crs,
            "axis_order": "easting_northing",
            "unit": "metre",
            "window": list(candidate.window),
        },
        "profile": dict(
            zip(("profile_id", "profile_version", "sha256"), candidate.profile, strict=True)
        ),
        "homography": None if candidate.homography is None else candidate.homography.rows(),
        "failure": None if failure is None else {"code": failure[0], "detail": failure[1]},
        "correspondences": dict(zip(COUNTS, candidate.counts, strict=True)),
        "residuals": None
        if residuals is None
        else {"inlier_rmse_target_px": residuals[0], "inlier_rmse_reference_m": residuals[1]},
        "determinism": {"seed": candidate.seed, "libraries": dict(candidate.libraries)},
    }
