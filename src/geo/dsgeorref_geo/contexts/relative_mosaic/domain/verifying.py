"""The verdict on a relative mosaic and what it may be used for (EPIC-101, ADR-075,
REQ-RMV-001, REQ-RMV-004). It is not the SGV: it judges how photos fit each other, never
where one falls, and says nothing about any photo's acceptance.

The `relative-mosaic-quality-profile` has independent gates. A **hard** gate that fails
rejects the mosaic, whatever the others say; a **review** gate has an accept and a reject
limit, and between them the mosaic is reviewable. The verdict is the worst gate: there is no
score, so nothing makes up for a gate that failed.

The life of a mosaic goes one step at a time:
- `candidate`: aligned, not verified, or verified and rejected;
- `verified`: no gate rejects it (accepted, or reviewable, and then the report says why);
- `anchorable`: verified, and with enough photos and ground for the national search;
- `anchored`: the search placed it and the groups beside it agree (locating.py).
A new alignment is a new mosaic: it starts again as a candidate.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .profile import MosaicError

QUALITY_PROFILE_VERSION = "1.0.0"
STATES = ("candidate", "verified", "anchorable", "anchored")
VERDICTS = ("accepted", "reviewable", "rejected")
HARD = ("max_residual_px", "min_overlap_inliers")
REVIEW = (
    "residual_median_px",
    "local_cycles_p95_px",
    "long_cycles_p95_px",
    "dropped_overlaps_ratio",
    "single_overlap_photos_ratio",
    "articulation_photos_ratio",
)
BUDGET = ("local_cycles", "long_cycles")
SEARCH = ("min_photos", "min_area_km2")


@dataclass(frozen=True)
class QualityProfile:
    profile_id: str
    hard: Mapping[str, float]
    review: Mapping[str, tuple[float, float]]  # accept up to, reject above
    budget: Mapping[str, int]
    search: Mapping[str, float]


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise MosaicError(f"{where}: número maior ou igual a zero")
    return float(value)


def _section(document: Mapping[str, Any], name: str, keys: Sequence[str]) -> Mapping[str, Any]:
    found = document[name]
    if not isinstance(found, Mapping) or set(found) != set(keys):
        raise MosaicError(f"perfil do verificador: {name} com {', '.join(keys)}")
    return found


def parse_quality_profile(document: Any) -> QualityProfile:
    where = "perfil do verificador"
    keys = {"schema_version", "profile_id", "hard", "review", "budget", "search"}
    if (
        not isinstance(document, Mapping)
        or not keys <= set(document)
        or set(document) - keys - {"provisional", "note"}
    ):
        raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != QUALITY_PROFILE_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {QUALITY_PROFILE_VERSION}")
    review = {}
    for name, limits in _section(document, "review", REVIEW).items():
        if not isinstance(limits, Mapping) or set(limits) != {"accept", "reject"}:
            raise MosaicError(f"{where}: {name} com accept e reject")
        accept, reject = (_number(limits[k], f"{where}: {name}") for k in ("accept", "reject"))
        if accept >= reject:
            raise MosaicError(f"{where}: {name} com accept menor que reject")
        review[name] = (accept, reject)
    plain = {
        name: {k: _number(v, f"{where}: {k}") for k, v in _section(document, name, wanted).items()}
        for name, wanted in (("hard", HARD), ("budget", BUDGET), ("search", SEARCH))
    }
    budget = {k: int(v) for k, v in plain["budget"].items()}
    return QualityProfile(
        str(document["profile_id"]), plain["hard"], review, budget, plain["search"]
    )


def _hard(profile: QualityProfile, measured: Mapping[str, Any]) -> list[dict[str, Any]]:
    highest, fewest = profile.hard["max_residual_px"], profile.hard["min_overlap_inliers"]
    worst, thin = measured["residual_max_px"], measured["min_overlap_inliers"]
    folded = list(measured["folded"])
    return [
        {"gate": "no_foldover", "value": len(folded), "limit": 0, "passed": not folded},
        {"gate": "connected", "value": measured["parts"], "limit": 1,
         "passed": measured["parts"] == 1},
        {"gate": "residual", "value": worst, "limit": highest, "passed": worst <= highest},
        {"gate": "overlap_inliers", "value": thin, "limit": fewest, "passed": thin >= fewest},
    ]  # fmt: skip


def _review(profile: QualityProfile, measured: Mapping[str, Any]) -> list[dict[str, Any]]:
    gates = []
    for name, (accept, reject) in profile.review.items():
        value = measured[name]
        if value is None:  # no cycle to measure: nothing vouches for the mosaic
            outcome = "review"
        else:
            outcome = "accept" if value <= accept else "review" if value <= reject else "reject"
        gates.append(
            {"gate": name, "value": value, "accept": accept, "reject": reject, "outcome": outcome}
        )
    return gates


def verify(profile: QualityProfile, measured: Mapping[str, Any]) -> dict[str, Any]:
    """The gates and the verdict: the worst of them, never a sum."""
    hard, review = _hard(profile, measured), _review(profile, measured)
    outcomes = {g["outcome"] for g in review}
    if not all(g["passed"] for g in hard) or "reject" in outcomes:
        verdict = "rejected"
    else:
        verdict = "reviewable" if "review" in outcomes else "accepted"
    return {"verdict": verdict, "hard_gates": hard, "review_gates": review}


def reached(profile: QualityProfile, verdict: str, photos: int, area_km2: float | None) -> str:
    """The state a mosaic just verified reaches; the ground is only known with the pixel."""
    if verdict == "rejected":
        return "candidate"
    if area_km2 is None or photos < profile.search["min_photos"]:
        return "verified"
    return "anchorable" if area_km2 >= profile.search["min_area_km2"] else "verified"


def check_step(before: str, after: str) -> None:
    """One step forward at a time; back only to `candidate` (a new alignment)."""
    if before not in STATES or after not in STATES:
        raise MosaicError(f"estado desconhecido: {before} ou {after}")
    if after != "candidate" and STATES.index(after) - STATES.index(before) not in (0, 1):
        raise MosaicError(f"o mosaico não passa de {before} a {after}")
