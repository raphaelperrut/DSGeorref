"""When the AI matcher gets a pair (EPIC-050 Lote 3, ADR-051, REQ-AIE-001, REQ-AIE-002,
REQ-AIE-004, REQ-AIE-009; decision D3 of the Owner, 10/12/2026).

The classic run and its SGV verdicts are the checkpoint: nothing escalates before them.
A pair escalates only after a typed classic failure:
- `classic_failed`: the classic matcher made no homography (its failure code says why);
- `sgv_rejected`: the SGV rejected the classic homography (its failure class says why).

Never after an acceptance, and not on a `reviewable` verdict either: there a person
decides, and AI would only add a second candidate to a pair that already has one worth
reviewing. A pair the classic run could not process, or without a verdict bound to its
candidate, does not escalate: the classic baseline comes first, always.

EPIC-112 (ADR-074) adds a rung: the checkpoint of the semi-dense matcher (LoFTR) is not the
classic run but the sparse matcher's (DISK + LightGlue). The report's `checkpoint` names it;
the reasons keep their names (`classic_failed` is the failure of the checkpoint's matcher).
On that rung a `reviewable` pair escalates too (`sparse_reviewable`, Lote 3): the attempt is
kept apart and the cascade takes the best verdict, so the sparse result is never lost, and
what the SGV accepted is never matched again.

The budget is the number of pairs (`max_pairs`), in manifest order; an eligible pair past
it is `over_budget`, never silently dropped. Each decision carries its reason in words.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import RecoveryError

ESCALATION_SCHEMA_VERSION = "1.2.0"
CLASSIC = "classico"
CHECKPOINTS = {"loftr": "disk-lightglue"}  # ADR-074: the semi-dense matcher follows the sparse one
ELIGIBLE = ("classic_failed", "sgv_rejected", "sparse_reviewable")
NOT_ELIGIBLE = ("classic_accepted", "classic_reviewable", "classic_problem", "verdict_missing")
DECISIONS = ("escalated", "not_eligible", "over_budget", "unavailable")
MAX_PAIRS = 10000


@dataclass(frozen=True)
class Classic:
    """What the classic checkpoint says of one pair."""

    pair_id: str
    kind: str  # positive | negative
    status: str | None  # estimated | failed | None (the pair could not run)
    failure: str | None  # the classic failure code, when it failed
    verdict: str | None  # accepted | reviewable | rejected | None (no verdict)
    failure_class: str | None  # the SGV failure class, when it rejected
    problem: str | None = None  # why the classic run or the SGV could not process it


@dataclass(frozen=True)
class Decision:
    pair_id: str
    eligible: bool
    reason: str  # one of ELIGIBLE or NOT_ELIGIBLE
    detail: str


def checkpoint_of(matcher_id: str) -> str:
    """The matcher whose run and verdicts must come before this one's: the sparse matcher
    before the semi-dense one (REQ-AI-018), the classic before any other."""
    return CHECKPOINTS.get(matcher_id, CLASSIC)


def judge(pair: Classic, checkpoint: str = CLASSIC) -> Decision:
    """Is this pair eligible for the AI matcher, and why (or why not)?"""
    if pair.problem is not None:
        return Decision(pair.pair_id, False, "classic_problem", pair.problem)
    if pair.status == "failed":
        return Decision(pair.pair_id, True, "classic_failed", f"o clássico falhou: {pair.failure}")
    if pair.verdict is None:
        detail = "sem veredito do SGV para o candidato clássico"
        return Decision(pair.pair_id, False, "verdict_missing", detail)
    if pair.verdict == "rejected":
        detail = f"o SGV rejeitou o candidato clássico: {pair.failure_class}"
        return Decision(pair.pair_id, True, "sgv_rejected", detail)
    if pair.verdict == "accepted":
        detail = "o SGV aceitou o candidato clássico; a IA nunca entra depois de um aceite"
        return Decision(pair.pair_id, False, "classic_accepted", detail)
    if checkpoint != CLASSIC:
        detail = f"o SGV mandou o candidato do {checkpoint} para revisão: vale mais uma tentativa"
        return Decision(pair.pair_id, True, "sparse_reviewable", detail)
    detail = "o SGV mandou o candidato clássico para revisão humana; quem decide é a pessoa"
    return Decision(pair.pair_id, False, "classic_reviewable", detail)


def plan(
    pairs: list[Classic], max_pairs: int, checkpoint: str = CLASSIC
) -> tuple[list[Decision], list[str], list[str]]:
    """Every decision, the pairs to run (in order) and those past the budget."""
    if not 1 <= max_pairs <= MAX_PAIRS:
        raise RecoveryError(f"max_pairs deve ficar entre 1 e {MAX_PAIRS}")
    decisions = [judge(p, checkpoint) for p in pairs]
    eligible = [d.pair_id for d in decisions if d.eligible]
    return decisions, eligible[:max_pairs], eligible[max_pairs:]


def pair_row(
    pair: Classic, decision: Decision, outcome: str, ai: Mapping[str, Any] | None
) -> dict[str, Any]:
    """One row of the escalation report: the classic checkpoint, the decision, the AI."""
    if outcome not in DECISIONS:
        raise RecoveryError(f"decisão desconhecida: {outcome}")
    return {
        "pair_id": pair.pair_id,
        "kind": pair.kind,
        "classic": {
            "status": pair.status,
            "failure": pair.failure,
            "verdict": pair.verdict,
            "failure_class": pair.failure_class,
        },
        "decision": outcome,
        "reason": decision.reason,
        "detail": decision.detail,
        "ai": None if ai is None else dict(ai),
    }
