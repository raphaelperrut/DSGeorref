"""SGVVerdict 2.0.0 (EPIC-024 Lote 1): records, the tri-state rule and its contract.

The verdict is a function of the gates, never set by hand:
- any hard gate failed, or any review gate past `reject` -> rejected;
- otherwise any review gate in the gray zone -> reviewable (never accepted);
- otherwise accepted.
The failure class of a rejection is that of the first failed hard gate (catalog order),
else of the first rejected review gate; `no_candidate` when the estimator produced no
homography. Accepted and reviewable carry none. `parse_verdict` checks all of this, so a
stored verdict that disagrees with its own gates is refused.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .catalog import (
    HARD_GATES,
    NOT_APPLICABLE,
    REVIEW_GATES,
    Metric,
)

VERDICT_SCHEMA_VERSION = "2.0.0"


@dataclass(frozen=True)
class HardGate:
    name: str
    passed: bool
    value: Any
    limit: Any
    detail: str


@dataclass(frozen=True)
class ReviewGate:
    name: str
    outcome: str  # accept | review | reject
    value: float
    accept: float
    reject: float


@dataclass(frozen=True)
class Verdict:
    candidate_id: str
    candidate_sha256: str
    profile: tuple[str, str, str]  # id, version, sha256
    verifier_version: str
    verdict: str
    failure_class: str | None
    hard_gates: tuple[HardGate, ...]
    review_gates: tuple[ReviewGate, ...]
    metrics: Mapping[str, float | None]
    evidence_digest: str


def outcome(name: str, value: float, accept: float, reject: float) -> str:
    """accept | review | reject for one review gate (direction from the catalog)."""
    sign = 1.0 if REVIEW_GATES[name][0].direction == "lower_is_better" else -1.0
    if sign * value <= sign * accept:
        return "accept"
    return "review" if sign * value <= sign * reject else "reject"


def verdict_of(hard: tuple[HardGate, ...], review: tuple[ReviewGate, ...]) -> str:
    if any(not g.passed for g in hard) or any(g.outcome == "reject" for g in review):
        return "rejected"
    return "reviewable" if any(g.outcome == "review" for g in review) else "accepted"


def failure_class_of(
    hard: tuple[HardGate, ...], review: tuple[ReviewGate, ...], estimated: bool
) -> str | None:
    if verdict_of(hard, review) != "rejected":
        return None
    if not estimated:
        return "no_candidate"
    failed = next((g.name for g in hard if not g.passed), None)
    if failed is not None:
        return HARD_GATES[failed]
    rejected = next(g.name for g in review if g.outcome == "reject")
    return REVIEW_GATES[rejected][1]


def declaration(metric: Metric) -> dict[str, str]:
    return {
        "space": metric.space,
        "unit": metric.unit,
        "direction": metric.direction,
        "normalization": metric.normalization,
    }


def verdict_document(found: Verdict) -> dict[str, Any]:
    """The JSON document; `parse_verdict` reads it back unchanged."""
    return {
        "schema_version": VERDICT_SCHEMA_VERSION,
        "candidate_id": found.candidate_id,
        "candidate_sha256": found.candidate_sha256,
        "profile": dict(
            zip(("profile_id", "profile_version", "sha256"), found.profile, strict=True)
        ),
        "verifier_version": found.verifier_version,
        "verdict": found.verdict,
        "failure_class": found.failure_class,
        "hard_gates": [
            {
                "name": g.name,
                "passed": g.passed,
                "value": g.value,
                "limit": g.limit,
                "detail": g.detail,
            }
            for g in found.hard_gates
        ],
        "review_gates": [
            {
                "name": g.name,
                "outcome": g.outcome,
                "value": g.value,
                "accept": g.accept,
                "reject": g.reject,
            }
            for g in found.review_gates
        ],
        "metrics": {
            name: {"value": value, **declaration(REVIEW_GATES[name][0])}
            for name, value in found.metrics.items()
        },
        "not_applicable": list(NOT_APPLICABLE),
        "evidence_digest": found.evidence_digest,
    }
