"""ReferenceCandidateSet (EPIC-022 Lote 1, BC-005): ranked windows per target.

Ranks only. A candidate never carries a GCP, a final homography or an acceptance: the
position comes from BC-006 and the SGV. Scores live in [0, 1]; a refusal has a code; a
spent budget is `truncated`, never silent.
"""

from dataclasses import dataclass
from typing import Any

from .errors import SearchError
from .fields import EPSG, HEX64, ID, bounds, field, integer, number, text

CANDIDATE_SET_SCHEMA_VERSION = "1.1.0"
STATUSES = ("ranked", "no_candidates", "refused")
SOURCES = ("coarse_match", "prior_grid")
REFUSALS = ("unknown_prior_unsupported", "sheet_not_found", "invalid_prior", "no_reference_overlap")


@dataclass(frozen=True)
class Candidate:
    rank: int
    reference_asset_id: str
    crs: str
    bounds: tuple[float, float, float, float]
    score: float
    source: str
    explanation: str


@dataclass(frozen=True)
class Localization:
    reference_asset_id: str
    crs: str
    center: tuple[float, float]
    uncertainty_m: float
    inliers: int


@dataclass(frozen=True)
class TargetResult:
    target_id: str
    status: str
    refusal: tuple[str, str] | None
    truncated: bool
    budget: tuple[int, int, float, float]  # max windows, windows, max seconds, seconds
    localization: Localization | None
    candidates: tuple[Candidate, ...]
    localization_note: str | None = None  # why the coarse localization was used or not


@dataclass(frozen=True)
class CandidateSet:
    request_id: str
    profile: tuple[str, str, str]  # id, version, sha256
    targets: tuple[TargetResult, ...]


def _candidate(record: Any, rank: int) -> Candidate:
    w = f"candidato {rank}"
    if integer(record, "rank", w, 1) != rank:
        raise SearchError(f"{w}: ranks devem ser 1, 2, 3... em ordem")
    source = text(record, "source", w)
    if source not in SOURCES:
        raise SearchError(f"{w}: source inválido")
    return Candidate(
        rank=rank,
        reference_asset_id=text(record, "reference_asset_id", w, ID),
        crs=text(record, "crs", w, EPSG),
        bounds=bounds(record, "bounds", w),
        score=number(record, "score", w, 0.0, 1.0),
        source=source,
        explanation=text(record, "explanation", w),
    )


def _localization(record: Any) -> Localization | None:
    if record is None:
        return None
    w = "localization"
    center = field(record, "center", list, w)
    if len(center) != 2:
        raise SearchError(f"{w}: center tem dois números")
    x, y = (number({"v": v}, "v", w) for v in center)
    return Localization(
        text(record, "reference_asset_id", w, ID),
        text(record, "crs", w, EPSG),
        (x, y),
        number(record, "uncertainty_m", w, 0.0),
        integer(record, "inliers", w, 0),
    )


def _target(record: Any) -> TargetResult:
    w = "resultado do alvo"
    status = text(record, "status", w)
    refusal = record.get("refusal") if isinstance(record, dict) else None
    if status not in STATUSES or (status == "refused") != (refusal is not None):
        raise SearchError(f"{w}: status e refusal incoerentes")
    code = None if refusal is None else (text(refusal, "code", w), text(refusal, "detail", w))
    if code is not None and code[0] not in REFUSALS:
        raise SearchError(f"{w}: código de recusa desconhecido")
    found = tuple(_candidate(c, i + 1) for i, c in enumerate(field(record, "candidates", list, w)))
    if (status == "ranked") != bool(found):
        raise SearchError(f"{w}: ranked exige candidatos, e só ele os tem")
    budget = field(record, "budget", dict, w)
    spent = (
        integer(budget, "max_windows", w, 1),
        integer(budget, "windows", w, 0),
        number(budget, "max_seconds", w, 0.0),
        number(budget, "seconds", w, 0.0),
    )
    return TargetResult(
        target_id=text(record, "target_id", w, ID),
        status=status,
        refusal=code,
        truncated=field(record, "truncated", bool, w),
        budget=spent,
        localization=_localization(field(record, "localization", (dict, type(None)), w)),
        candidates=found,
        localization_note=field(record, "localization_note", (str, type(None)), w),
    )


def parse_candidate_set(document: Any) -> CandidateSet:
    w = "conjunto de candidatos"
    if field(document, "schema_version", str, w) != CANDIDATE_SET_SCHEMA_VERSION:
        raise SearchError(f"{w}: schema_version deve ser {CANDIDATE_SET_SCHEMA_VERSION}")
    profile = field(document, "profile", dict, w)
    return CandidateSet(
        request_id=text(document, "request_id", w, ID),
        profile=(
            text(profile, "profile_id", w, ID),
            text(profile, "profile_version", w),
            text(profile, "sha256", w, HEX64),
        ),
        targets=tuple(_target(t) for t in field(document, "targets", list, w)),
    )


def candidate_set_document(found: CandidateSet) -> dict[str, Any]:
    """The JSON document; `parse_candidate_set` reads it back unchanged."""

    def target(t: TargetResult) -> dict[str, Any]:
        loc = t.localization
        return {
            "target_id": t.target_id,
            "status": t.status,
            "refusal": None
            if t.refusal is None
            else {"code": t.refusal[0], "detail": t.refusal[1]},
            "truncated": t.truncated,
            "budget": dict(
                zip(("max_windows", "windows", "max_seconds", "seconds"), t.budget, strict=True)
            ),
            "localization": None
            if loc is None
            else {
                "reference_asset_id": loc.reference_asset_id,
                "crs": loc.crs,
                "center": list(loc.center),
                "uncertainty_m": loc.uncertainty_m,
                "inliers": loc.inliers,
            },
            "localization_note": t.localization_note,
            "candidates": [
                {
                    "rank": c.rank,
                    "reference_asset_id": c.reference_asset_id,
                    "crs": c.crs,
                    "bounds": list(c.bounds),
                    "score": c.score,
                    "source": c.source,
                    "explanation": c.explanation,
                }
                for c in t.candidates
            ],
        }

    return {
        "schema_version": CANDIDATE_SET_SCHEMA_VERSION,
        "request_id": found.request_id,
        "profile": dict(
            zip(("profile_id", "profile_version", "sha256"), found.profile, strict=True)
        ),
        "targets": [target(t) for t in found.targets],
    }
