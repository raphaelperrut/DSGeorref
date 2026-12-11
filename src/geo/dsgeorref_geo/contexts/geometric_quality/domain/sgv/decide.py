"""The Strong Geometric Verifier decision (EPIC-024 Lote 3, ADR-046, REQ-FS1-007).

`verify` measures the evidence (16 metrics), runs the 7 hard gates, places every metric
that exists against its two thresholds, and derives the tri-state verdict and the
failure class with the rules in verdict.py; nothing is decided by hand and nothing can
override a hard gate. Metrics are rounded to 6 decimals before any comparison, so the
stored verdict re-reads exactly (parse_verdict recomputes each outcome from the stored
value). `evidence_digest` is the SHA-256 of everything that decided: the candidate's
SHA-256, the profile's, the verifier version, the context, the gates and the metrics.
"""

import json
from collections.abc import Mapping
from typing import Any

import numpy as np

from .catalog import VERIFIER_VERSION
from .checks import hard_gates
from .evidence import Box
from .intake import evidence_of
from .measures import measure
from .profile import SgvProfile, digest
from .verdict import HardGate, ReviewGate, Verdict, failure_class_of, outcome, verdict_of

DECIMALS = 6


def _plain(value: Any) -> Any:
    """JSON-safe: numpy scalars to Python, floats rounded."""
    if isinstance(value, np.generic):
        value = value.item()
    return round(value, DECIMALS) if isinstance(value, float) else value


def _digest(
    candidate_sha: str,
    profile: SgvProfile,
    context: Box | None,
    hard: tuple[HardGate, ...],
    metrics: Mapping[str, float | None],
    terrain: Box | None = None,
) -> str:
    body: dict[str, Any] = {
        "candidate_sha256": candidate_sha,
        "profile_sha256": profile.sha256,
        "verifier_version": VERIFIER_VERSION,
        "context": None if context is None else list(context),
        "hard_gates": [[g.name, g.passed, g.value, g.limit] for g in hard],
        "metrics": dict(metrics),
    }
    if terrain is not None:  # EPIC-050 Lote 4: the mask's terrain the area came from
        body["terrain"] = list(terrain)
    return digest(json.loads(json.dumps(body)))


def verify(
    candidate: Mapping[str, Any],
    profile: SgvProfile,
    gsd_m: float,
    reference_crs: str,
    context: Box | None = None,
    terrain: Box | None = None,
) -> Verdict:
    """The verdict on one homography-candidate document; `terrain`, the bounding box of
    the photo's analysis-mask terrain, is the useful area of an analysis_mask profile."""
    e = evidence_of(candidate, gsd_m, reference_crs, context, terrain)
    raw = measure(e, profile)
    metrics = {name: None if v is None else round(v, DECIMALS) for name, v in raw.items()}
    hard = tuple(
        HardGate(g.name, bool(g.passed), _plain(g.value), _plain(g.limit), g.detail)
        for g in hard_gates(e, raw, profile)
    )
    review = tuple(
        ReviewGate(name, outcome(name, value, *profile.review[name]), value, *profile.review[name])
        for name, value in metrics.items()
        if value is not None
    )
    candidate_sha = digest(candidate)
    return Verdict(
        candidate_id=e.candidate_id,
        candidate_sha256=candidate_sha,
        profile=(profile.profile_id, profile.profile_version, profile.sha256),
        verifier_version=VERIFIER_VERSION,
        verdict=verdict_of(hard, review),
        failure_class=failure_class_of(hard, review, e.estimated),
        hard_gates=hard,
        review_gates=review,
        metrics=metrics,
        evidence_digest=_digest(candidate_sha, profile, context, hard, metrics, terrain),
    )
