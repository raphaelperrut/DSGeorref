"""The matching profile (EPIC-023, ADR-044, ADR-045): every parameter of the classical
pipeline, versioned and hashed, so a candidate always says exactly how it was made.

`parse_profile` fails closed. Spatial quota and CLAHE may be explicitly null (not
applied); nothing is defaulted in code. Matching-profile 1.1.0 (EPIC-047) adds the
coarse-to-fine `pyramid` (explicitly null for one level); a 1.0.0 profile is read as it
always was, with no pyramid, so its digest and every result made with it stay valid.
RANSAC is accepted only because the profile names it; the estimator never falls back to it
on its own (REQ-FS1-006). Matching-profile 1.2.0 (EPIC-051, ADR-045, decision D2 of the
Owner) adds `estimation.benchmark` (null, or the path and SHA-256 of the benchmark the
estimator choice rests on): a profile that is not provisional may name RANSAC only with
one. Earlier versions read as before; in them a non-provisional RANSAC is refused.
Matching-profile 1.3.0 (EPIC-052, ADR-045, REQ-GCP-001) adds `gcp_selection` (null, or how
the final GCPs are chosen: gcps/settings.py); it never changes the homography.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..gcps.settings import GcpSelectionSettings, parse_gcp_selection
from ..pyramid.settings import Pyramid, parse_pyramid
from .errors import GeoreferencingError
from .fields import choice, field, integer, number, optional, section

PROFILE_SCHEMA_VERSION = "1.3.0"
BENCHMARK_VERSIONS = ("1.2.0", PROFILE_SCHEMA_VERSION)  # versions with estimation.benchmark
PYRAMID_VERSIONS = ("1.1.0", *BENCHMARK_VERSIONS)  # versions with `pyramid`
SCHEMA_VERSIONS = ("1.0.0", *PYRAMID_VERSIONS)
HEX64 = re.compile(r"^[a-f0-9]{64}$")
ESTIMATORS = ("USAC_MAGSAC", "RANSAC")
INDEXES = ("flann_kdtree", "brute_force")


@dataclass(frozen=True)
class Preparation:
    working_gsd_m: float
    clahe: tuple[float, int] | None  # clip limit, tile grid
    target_border_ratio: float
    reference_nodata_erode_px: int


@dataclass(frozen=True)
class Detection:
    tile_px: int
    tile_overlap_px: int
    max_features_per_tile: int


@dataclass(frozen=True)
class Matching:
    index: str
    trees: int
    checks: int
    ratio: float
    reciprocal: bool
    unique: bool
    spatial_quota: tuple[int, int] | None  # grid, max per cell


@dataclass(frozen=True)
class Estimation:
    method: str
    threshold_px: float
    max_iterations: int
    confidence: float
    min_correspondences: int
    benchmark: tuple[str, str] | None = None  # path, SHA-256 (matching-profile 1.2.0)


@dataclass(frozen=True)
class MatchingProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    preparation: Preparation
    detection: Detection
    matching: Matching
    estimation: Estimation
    seed_base: int
    pyramid: Pyramid | None
    sha256: str
    gcp_selection: GcpSelectionSettings | None = None  # matching-profile 1.3.0 (EPIC-052)


def profile_digest(document: Mapping[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _preparation(record: Mapping[str, Any]) -> Preparation:
    w = "perfil.preparation"
    choice(record, "grayscale", w, ("visible_bands_without_nir",))
    clahe = optional(record, "clahe", w)
    return Preparation(
        working_gsd_m=number(record, "working_gsd_m", w, 0, 1e4, open_low=True),
        clahe=None
        if clahe is None
        else (
            number(clahe, "clip_limit", w, 0, 1e3, open_low=True),
            integer(clahe, "tile_grid", w, 1),
        ),
        target_border_ratio=number(record, "target_border_ratio", w, 0, 0.4),
        reference_nodata_erode_px=integer(record, "reference_nodata_erode_px", w, 0),
    )


def _matching(record: Mapping[str, Any]) -> Matching:
    w = "perfil.matching"
    quota = optional(record, "spatial_quota", w)
    return Matching(
        index=choice(record, "index", w, INDEXES),
        trees=integer(record, "trees", w, 1),
        checks=integer(record, "checks", w, 1),
        ratio=number(record, "ratio", w, 0, 1, open_low=True),
        reciprocal=field(record, "reciprocal", bool, w),
        unique=field(record, "unique", bool, w),
        spatial_quota=None
        if quota is None
        else (integer(quota, "grid", w, 1), integer(quota, "max_per_cell", w, 1)),
    )


def _benchmark(record: Mapping[str, Any], w: str) -> tuple[str, str] | None:
    if "benchmark" not in record:
        raise GeoreferencingError(f"{w}: benchmark é obrigatório (null ou path e sha256)")
    raw = optional(record, "benchmark", w)
    if raw is None:
        return None
    path, sha = field(raw, "path", str, w), field(raw, "sha256", str, w)
    if set(raw) != {"path", "sha256"} or not path.strip() or not HEX64.match(sha):
        raise GeoreferencingError(f"{w}: benchmark é null ou tem path e sha256")
    return path, sha


def _estimation(record: Mapping[str, Any], version: str) -> Estimation:
    w = "perfil.estimation"
    confidence = number(record, "confidence", w, 0, 1, open_low=True)
    if confidence >= 1:
        raise GeoreferencingError(f"{w}: confidence deve ser menor que 1")
    return Estimation(
        method=choice(record, "method", w, ESTIMATORS),
        threshold_px=number(record, "threshold_px", w, 0, 1e4, open_low=True),
        max_iterations=integer(record, "max_iterations", w, 1),
        confidence=confidence,
        min_correspondences=integer(record, "min_correspondences", w, 4),
        benchmark=_benchmark(record, w) if version in BENCHMARK_VERSIONS else None,
    )


def parse_profile(document: Any) -> MatchingProfile:
    w = "perfil"
    version = field(document, "schema_version", str, w)
    if version not in SCHEMA_VERSIONS:
        raise GeoreferencingError(f"{w}: schema_version deve ser {' ou '.join(SCHEMA_VERSIONS)}")
    estimation = _estimation(section(document, "estimation", w), version)
    provisional = field(document, "provisional", bool, w)
    if estimation.method == "RANSAC" and not provisional and estimation.benchmark is None:
        raise GeoreferencingError(
            f"{w}: RANSAC num perfil não provisório exige estimation.benchmark (ADR-045)"
        )
    pyramid = None
    if version in PYRAMID_VERSIONS:
        raw = optional(document, "pyramid", w)
        pyramid = (
            None
            if raw is None
            else parse_pyramid(raw, f"{w}.pyramid", estimation.min_correspondences)
        )
    detection = section(document, "detection", w)
    choice(detection, "descriptor", f"{w}.detection", ("rootsift",))
    tile = integer(detection, "tile_px", f"{w}.detection", 256)
    overlap = integer(detection, "tile_overlap_px", f"{w}.detection", 0, tile // 2)
    return MatchingProfile(
        profile_id=field(document, "profile_id", str, w),
        profile_version=field(document, "profile_version", str, w),
        provisional=provisional,
        preparation=_preparation(section(document, "preparation", w)),
        detection=Detection(tile, overlap, integer(detection, "max_features_per_tile", w, 1)),
        matching=_matching(section(document, "matching", w)),
        estimation=estimation,
        seed_base=integer(section(document, "seed", w), "base", f"{w}.seed", 0),
        pyramid=pyramid,
        sha256=profile_digest(document),
        gcp_selection=_gcp_selection(document, version, w),
    )


def _gcp_selection(document: Any, version: str, w: str) -> GcpSelectionSettings | None:
    if version != PROFILE_SCHEMA_VERSION:
        return None
    raw = optional(document, "gcp_selection", w)
    return None if raw is None else parse_gcp_selection(raw, f"{w}.gcp_selection")
