"""Diagnostics of the failures the system emits today (EPIC-030 Lote 2, REQ-EPIC-038).

Each function reads the document a bounded context publishes (its Published Language,
never its code) and tells its failure in the taxonomy's words, or answers None when there
is no failure to tell:

- a homography candidate (BC-006) with a `failure`;
- an SGV verdict (BC-007) with a `failure_class` (a rejection; review is not a failure);
- a target of a reference candidate set (BC-005) that was refused;
- a refusal of the source gateway (BC-005): its code, message and audit trail;
- a failed job task (BC-010): its failure class, code and attempts.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from ..taxonomy import Taxonomy
from .model import diagnose

Doc = Mapping[str, Any]


def from_candidate(taxonomy: Taxonomy, candidate: Doc) -> dict[str, Any] | None:
    failure = candidate.get("failure")
    if failure is None:
        return None
    evidence = {"counts": dict(candidate["correspondences"]), "detail": failure["detail"]}
    return diagnose(taxonomy, "BC-006", failure["code"], evidence)


def from_verdict(taxonomy: Taxonomy, verdict: Doc) -> dict[str, Any] | None:
    failure_class = verdict.get("failure_class")
    if failure_class is None:
        return None
    evidence = {
        "hard_gates": [g for g in verdict["hard_gates"] if not g["passed"]],
        "review_gates": list(verdict["review_gates"]),
        "metrics": dict(verdict["metrics"]),
    }
    return diagnose(taxonomy, "BC-007", failure_class, evidence)


def from_search_target(taxonomy: Taxonomy, target: Doc) -> dict[str, Any] | None:
    refusal = target.get("refusal")
    if refusal is None:
        return None
    return diagnose(taxonomy, "BC-005", refusal["code"], {"detail": refusal["detail"]})


def from_gateway_refusal(
    taxonomy: Taxonomy, code: str, message: str, audit: Sequence[Mapping[str, Any]] = ()
) -> dict[str, Any]:
    evidence = {"detail": message, "audit": [dict(a) for a in audit]}
    return diagnose(taxonomy, "BC-005", code, evidence)


def from_job_failure(
    taxonomy: Taxonomy, failure_class: str, code: str, attempts: int
) -> dict[str, Any]:
    evidence = {"failure_class": failure_class, "attempts": attempts}
    return diagnose(taxonomy, "BC-010", code, evidence)
