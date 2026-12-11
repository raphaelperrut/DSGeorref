"""Calibration report of a QualityProfile (EPIC-025 Lote 4, BP-002, REQ-SGVCAL-008).

Built only from the `development` split: each candidate the SGV judged, under the profile
being calibrated, with its error against the Owner's points. A candidate is **good** when
it is a positive pair whose RMSE is within the tolerance; anything else is **bad** (a
negative, a positive out of tolerance or beyond the horizon, a failed candidate). The
report states, for that profile:
- the outcome: how many good and bad candidates were accepted, sent to review or
  rejected; a bad one accepted is a false accept, and the report says whether the false
  accept budget holds (default 0);
- per review gate: the thresholds and the distribution of the metric among good and bad
  candidates that passed every hard gate, and how many of those the gate alone rejects;
- sensitivity: false accepts and good candidates accepted when each gate's thresholds
  (and then all of them) move 10% and 20% toward the lenient and the strict side.
It proposes no thresholds: a person reads it and writes the next profile version, whose
`calibration` names this report by SHA-256; promotion checks that the thresholds are the
ones the report measured. No point and no image goes into it, only per-candidate RMSE,
verdicts and metrics.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from .catalog import REVIEW_GATES, VERIFIER_VERSION
from .errors import SgvError
from .profile import SgvProfile, digest
from .verdict import outcome

REPORT_SCHEMA_VERSION = "1.0.0"
CALIBRATION_SPLIT = "development"
STEPS = (-0.2, -0.1, 0.1, 0.2)  # negative tightens, positive loosens
Review = Mapping[str, tuple[float, float]]


@dataclass(frozen=True)
class Sample:
    """One judged candidate of the development split."""

    run: str
    pair_id: str
    kind: str
    rmse_m: float | None
    hard_passed: bool
    metrics: Mapping[str, float | None]


def is_good(sample: Sample, tolerance_m: float) -> bool:
    return sample.kind == "positive" and sample.rmse_m is not None and sample.rmse_m <= tolerance_m


def verdict(sample: Sample, review: Review) -> str:
    """The SGV's verdict for these review thresholds (hard gates as judged)."""
    if not sample.hard_passed:
        return "rejected"
    outcomes = [
        outcome(name, value, *review[name])
        for name, value in sample.metrics.items()
        if value is not None
    ]
    if "reject" in outcomes:
        return "rejected"
    return "reviewable" if "review" in outcomes else "accepted"


def thresholds(profile: SgvProfile) -> dict[str, Any]:
    """What the report measured and promotion compares: limits, thresholds, measurement."""
    return {
        "min_inliers": profile.min_inliers,
        "review": {k: {"accept": a, "reject": r} for k, (a, r) in sorted(profile.review.items())},
        "measurement": {
            "jacobian_grid": profile.jacobian_grid,
            "coverage_grid": profile.coverage_grid,
            "useful_area_border_ratio": profile.useful_area_border_ratio,
        }
        | ({} if profile.useful_area == "border_band" else {"useful_area": profile.useful_area}),
    }


def _moved(review: Review, names: list[str], step: float) -> dict[str, tuple[float, float]]:
    out = dict(review)
    for name in names:
        lenient = 1.0 + step if REVIEW_GATES[name][0].direction == "lower_is_better" else 1.0 - step
        accept, reject = review[name]
        out[name] = (accept * lenient, reject * lenient)
    return out


def _counts(samples: list[Sample], review: Review, tolerance_m: float) -> dict[str, int]:
    out = {
        f"{v}_{side}": 0 for v in ("accepted", "reviewable", "rejected") for side in ("good", "bad")
    }
    for s in samples:
        out[f"{verdict(s, review)}_{'good' if is_good(s, tolerance_m) else 'bad'}"] += 1
    return out


def _spread(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    q = np.percentile(values, [0, 10, 50, 90, 100])
    return {
        "n": len(values),
        **{
            k: round(float(v), 3)
            for k, v in zip(("min", "p10", "p50", "p90", "max"), q, strict=True)
        },
    }


def _gate(name: str, samples: list[Sample], review: Review, tolerance_m: float) -> dict[str, Any]:
    passed = [s for s in samples if s.hard_passed and s.metrics.get(name) is not None]
    good = [s for s in passed if is_good(s, tolerance_m)]
    bad = [s for s in passed if not is_good(s, tolerance_m)]
    accept, reject = review[name]

    def rejects(group: list[Sample]) -> int:
        return sum(
            outcome(name, float(s.metrics[name] or 0.0), accept, reject) == "reject" for s in group
        )

    return {
        "name": name,
        "direction": REVIEW_GATES[name][0].direction,
        "accept": accept,
        "reject": reject,
        "good": _spread([float(s.metrics[name] or 0.0) for s in good]),
        "bad": _spread([float(s.metrics[name] or 0.0) for s in bad]),
        "rejects_bad": rejects(bad),
        "rejects_good": rejects(good),
    }


def _sensitivity(samples: list[Sample], review: Review, tolerance_m: float) -> list[dict[str, Any]]:
    rows = []
    for gate in [*sorted(REVIEW_GATES), "all"]:
        names = sorted(REVIEW_GATES) if gate == "all" else [gate]
        for step in STEPS:
            counts = _counts(samples, _moved(review, names, step), tolerance_m)
            rows.append(
                {
                    "gate": gate,
                    "step": step,
                    "false_accepts": counts["accepted_bad"],
                    "good_accepted": counts["accepted_good"],
                }
            )
    return rows


def calibration_report(
    samples: list[Sample],
    profile: SgvProfile,
    context: Mapping[str, Any],
    tolerance_m: float,
    budget: int = 0,
) -> dict[str, Any]:
    """`context`: corpus_id, corpus_digest and matching_profile (id, version, sha256)."""
    if not samples:
        raise SgvError("calibração sem candidatos")
    if tolerance_m <= 0 or budget < 0:
        raise SgvError("tolerância deve ser positiva e o orçamento, não negativo")
    counts = _counts(samples, profile.review, tolerance_m)
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "corpus_id": context["corpus_id"],
        "corpus_digest": context["corpus_digest"],
        "split": CALIBRATION_SPLIT,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "thresholds": thresholds(profile),
        "matching_profile": dict(context["matching_profile"]),
        "verifier_version": VERIFIER_VERSION,
        "tolerance_m": tolerance_m,
        "false_accept_budget": budget,
        "candidates": len(samples),
        "good": sum(is_good(s, tolerance_m) for s in samples),
        "outcome": counts,
        "false_accepts": counts["accepted_bad"],
        "within_budget": counts["accepted_bad"] <= budget,
        "gates": [_gate(n, samples, profile.review, tolerance_m) for n in sorted(REVIEW_GATES)],
        "sensitivity": _sensitivity(samples, profile.review, tolerance_m),
        "samples": [
            {
                "run": s.run,
                "pair_id": s.pair_id,
                "kind": s.kind,
                "rmse_m": s.rmse_m,
                "good": is_good(s, tolerance_m),
                "verdict": verdict(s, profile.review),
            }
            for s in samples
        ],
    }


REPORT_KEYS = (
    "schema_version",
    "corpus_id",
    "corpus_digest",
    "split",
    "profile",
    "thresholds",
    "matching_profile",
    "verifier_version",
    "tolerance_m",
    "false_accept_budget",
    "candidates",
    "good",
    "outcome",
    "false_accepts",
    "within_budget",
    "gates",
    "sensitivity",
    "samples",
)


def check_report(document: Any) -> str:
    """The report's SHA-256, after the checks promotion relies on (fail closed)."""
    w = "relatório de calibração"
    if not isinstance(document, Mapping) or set(document) != set(REPORT_KEYS):
        raise SgvError(f"{w}: chaves fora do contrato")
    if (
        document["schema_version"] != REPORT_SCHEMA_VERSION
        or document["split"] != CALIBRATION_SPLIT
    ):
        raise SgvError(f"{w}: versão ou partição inválida (a calibração usa {CALIBRATION_SPLIT})")
    if document["within_budget"] != (document["false_accepts"] <= document["false_accept_budget"]):
        raise SgvError(f"{w}: within_budget não bate com os falsos aceites")
    if document["false_accepts"] != document["outcome"]["accepted_bad"]:
        raise SgvError(f"{w}: falsos aceites não batem com o resultado")
    return digest(document)
