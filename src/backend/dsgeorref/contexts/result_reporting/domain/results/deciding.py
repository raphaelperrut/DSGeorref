"""How an image's result is decided from the documents of its attempt (EPIC-030 Lote 3).

Read from the Published Language of each context, never from its code:
- a homography candidate (BC-006) with a `failure`: `failed`, told by `from_candidate`;
- an SGV verdict (BC-007) of an estimated candidate: `accepted`, `reviewable` or
  `rejected`, the rejection told by `from_verdict`;
- a file missing or changed since it was registered (BC-003): `failed` with
  `input.unavailable`, before anything else, because nothing computed from another file
  can be the result of this one.
A candidate and a verdict that disagree (a failed candidate the SGV did not see as
`no_candidate`, or the reverse) are refused.
"""

from collections.abc import Mapping
from typing import Any

from ..diagnostics import diagnose, from_candidate, from_verdict
from ..taxonomy import Taxonomy
from .model import ResultError

Doc = Mapping[str, Any]
VERDICTS = ("accepted", "reviewable", "rejected")


def decide(candidate_failed: bool, verdict: str, failure_class: str | None) -> str:
    """The status of an attempt from the candidate's outcome and the SGV verdict."""
    if verdict not in VERDICTS:
        raise ResultError(f"veredito desconhecido: {verdict}")
    if candidate_failed != (failure_class == "no_candidate"):
        raise ResultError("o veredito não corresponde ao resultado do candidato")
    if candidate_failed:
        return "failed"
    if (verdict == "rejected") != (failure_class is not None):
        raise ResultError("veredito rejeitado exige classe de falha, e só ele")
    return verdict


def outcome(taxonomy: Taxonomy, candidate: Doc, verdict: Doc) -> tuple[str, dict[str, Any] | None]:
    """The status and the diagnostic of an attempt that ran to its verdict."""
    failed = candidate.get("failure") is not None
    if failed != (candidate.get("status") == "failed"):
        raise ResultError("candidato com status e falha incoerentes")
    status = decide(failed, str(verdict.get("verdict")), verdict.get("failure_class"))
    if status == "failed":
        return status, from_candidate(taxonomy, candidate)
    if status == "rejected":
        return status, from_verdict(taxonomy, verdict)
    return status, None


def unavailable(taxonomy: Taxonomy, detail: str) -> dict[str, Any]:
    """The diagnostic of an image file that is missing or changed since registered."""
    return diagnose(taxonomy, "BC-003", "unavailable", {"detail": detail})
