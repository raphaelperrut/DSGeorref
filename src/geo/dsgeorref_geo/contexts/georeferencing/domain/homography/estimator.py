"""Which robust estimator made a candidate, and how (EPIC-051 Lote 1, ADR-045, REQ-EST-001;
decision D1 of the Owner, 11/12/2026).

The matching profile names the method and its numbers (threshold, iterations, confidence,
minimum correspondences). How OpenCV is driven for that method (score, local
optimisation, polisher, sampler, how the seed enters, how points are normalised) is code,
not profile: it is written down here, once, as an implementation with an id, a version and
the SHA-256 of its settings. The adapter builds its OpenCV call from these settings, so the
code cannot drift from what the candidate says. Changing any setting is a new version of
the implementation, and a candidate written before still names the one that made it.

USAC_MAGSAC is the default (the example profiles use it); RANSAC runs only when the
profile names it, and nothing switches from one to the other.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import GeoreferencingError
from .fields import choice, field, integer, number, section
from .profile import ESTIMATORS, Estimation

Settings = Mapping[str, str | bool]


def settings_digest(settings: Settings) -> str:
    canonical = json.dumps(dict(settings), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Implementation:
    implementation_id: str
    version: str
    settings: Settings

    @property
    def sha256(self) -> str:
        return settings_digest(self.settings)


IMPLEMENTATIONS = {
    "USAC_MAGSAC": Implementation(
        "opencv-usac-magsac",
        "1.0.0",
        {
            "score": "MAGSAC",
            "local_optimization": "SIGMA",
            "final_polisher": "MAGSAC",
            "sampler": "UNIFORM",
            "parallel": False,
            "seed": "usac_random_generator_state",
            "normalization": "centroid_translation",
        },
    ),
    "RANSAC": Implementation(
        "opencv-ransac",
        "1.0.0",
        {
            "refinement": "levenberg_marquardt_on_inliers",
            "seed": "opencv_rng",
            "normalization": "centroid_translation",
        },
    ),
}


@dataclass(frozen=True)
class EstimatorUse:
    """What a candidate says about its estimator."""

    method: str
    threshold_px: float
    max_iterations: int
    confidence: float
    min_correspondences: int
    implementation: Implementation


def estimator_use(estimation: Estimation) -> EstimatorUse:
    return EstimatorUse(
        method=estimation.method,
        threshold_px=estimation.threshold_px,
        max_iterations=estimation.max_iterations,
        confidence=estimation.confidence,
        min_correspondences=estimation.min_correspondences,
        implementation=IMPLEMENTATIONS[estimation.method],
    )


def estimator_use_document(use: EstimatorUse) -> dict[str, Any]:
    impl = use.implementation
    return {
        "method": use.method,
        "threshold_px": use.threshold_px,
        "max_iterations": use.max_iterations,
        "confidence": use.confidence,
        "min_correspondences": use.min_correspondences,
        "implementation": {
            "implementation_id": impl.implementation_id,
            "version": impl.version,
            "settings": dict(impl.settings),
            "sha256": impl.sha256,
        },
    }


def parse_estimator_use(record: Any, where: str) -> EstimatorUse:
    """Fails closed: the implementation must be exactly the one this code runs for the
    method (id, version, settings and their SHA-256)."""
    keys = {"method", "threshold_px", "max_iterations", "confidence", "min_correspondences"}
    if not isinstance(record, Mapping) or set(record) != keys | {"implementation"}:
        raise GeoreferencingError(f"{where}: estimation com chaves faltando ou inesperadas")
    method = choice(record, "method", where, ESTIMATORS)
    raw = section(record, "implementation", where)
    known = IMPLEMENTATIONS[method]
    found = (
        field(raw, "implementation_id", str, where),
        field(raw, "version", str, where),
        dict(field(raw, "settings", Mapping, where)),
        field(raw, "sha256", str, where),
    )
    expected = (known.implementation_id, known.version, dict(known.settings), known.sha256)
    if set(raw) != {"implementation_id", "version", "settings", "sha256"} or found != expected:
        raise GeoreferencingError(
            f"{where}: implementação do estimador desconhecida para {method} "
            f"(esperada {known.implementation_id}@{known.version})"
        )
    confidence = number(record, "confidence", where, 0, 1, open_low=True)
    if confidence >= 1:
        raise GeoreferencingError(f"{where}: confidence deve ser menor que 1")
    return EstimatorUse(
        method=method,
        threshold_px=number(record, "threshold_px", where, 0, 1e4, open_low=True),
        max_iterations=integer(record, "max_iterations", where, 1),
        confidence=confidence,
        min_correspondences=integer(record, "min_correspondences", where, 4),
        implementation=known,
    )
