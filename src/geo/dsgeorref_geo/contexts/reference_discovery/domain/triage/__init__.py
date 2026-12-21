"""National triage: where a relative mosaic probably falls (EPIC-098 Lote 3, ADR-073 D5).

When the operator does not know where a lot falls, its relative mosaic is matched against a
coarse national mosaic (Landsat MSS, ~60 m), sheet by sheet of the 1:100,000 MI grid, then the
best-placed sheets against a finer one (Landsat TM, ~30 m). The triage only discards: it
never accepts. What it gives is a ranked list of candidate sheets for the operator to
confirm; after that the usual cascade (CBERS, then the alternative sources) runs on them.

The profile says the resolutions, how much the coarse stage keeps and how many candidates
are reported. A sheet's score is the number of inliers of a similarity (free rotation, scale
near the stated one) between the mosaic and the sheet with its 8 neighbours. Known sheets
(`truth`) are only measured (their position in each stage), never used by the search.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

PROFILE_SCHEMA_VERSION = "1.0.0"
TRIAGE_SCHEMA_VERSION = "1.0.0"
NUMBERS = {
    "coarse_m": (10.0, 500.0),
    "fine_m": (5.0, 500.0),
    "keep_fraction": (0.001, 1.0),
    "keep_min": (1, 10_000),
    "report_top": (1, 1000),
    "scale_tolerance_ratio": (0.0, 0.9),
    "ratio": (0.5, 0.95),
    "ransac_px": (0.5, 20.0),
    "sheet_features": (100, 50_000),
    "query_features": (100, 50_000),
    "min_inliers": (4, 1000),
}
INTEGERS = ("keep_min", "report_top", "sheet_features", "query_features", "min_inliers")


class TriageError(ValueError):
    """A triage profile, input or result that breaks its contract."""


@dataclass(frozen=True)
class TriageProfile:
    profile_id: str
    coarse_m: float
    fine_m: float
    keep_fraction: float
    keep_min: int
    report_top: int
    scale_tolerance_ratio: float
    ratio: float
    ransac_px: float
    sheet_features: int
    query_features: int
    min_inliers: int


def parse_profile(document: Any) -> TriageProfile:
    where = "perfil da triagem"
    keys = {"schema_version", "profile_id", *NUMBERS}
    if (
        not isinstance(document, Mapping)
        or not keys <= set(document)
        or (set(document) - keys - {"provisional", "note"})
    ):
        raise TriageError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != PROFILE_SCHEMA_VERSION:
        raise TriageError(f"{where}: schema_version deve ser {PROFILE_SCHEMA_VERSION}")
    values: dict[str, Any] = {}
    for name, (low, high) in NUMBERS.items():
        value = document[name]
        bad_type = isinstance(value, bool) or not isinstance(value, (int, float))
        if (
            bad_type
            or (name in INTEGERS and not isinstance(value, int))
            or not low <= value <= high
        ):
            raise TriageError(f"{where}: {name} entre {low} e {high}")
        values[name] = value
    if values["fine_m"] > values["coarse_m"]:
        raise TriageError(f"{where}: fine_m não pode ser maior que coarse_m")
    return TriageProfile(profile_id=str(document["profile_id"]), **values)


def ranked(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rows by score (inliers, then MI), each with its position (1 = best)."""
    order = sorted(rows, key=lambda r: (-int(r["inliers"]), str(r["mi"])))
    return [{**r, "position": k} for k, r in enumerate(order, 1)]


def kept(rows: Sequence[Mapping[str, Any]], profile: TriageProfile) -> list[dict[str, Any]]:
    """The best-placed sheets the coarse stage passes on (never fewer than keep_min); a sheet
    with no inliers is never kept."""
    count = max(profile.keep_min, round(profile.keep_fraction * len(rows)))
    return [dict(r) for r in ranked(rows)[:count] if int(r["inliers"]) > 0]


def truth_positions(
    rows: Sequence[Mapping[str, Any]], truth: Sequence[str]
) -> dict[str, int | None]:
    """The position of each known sheet in a ranking (None: not in it)."""
    where = {str(r["mi"]): int(r["position"]) for r in rows}
    return {mi: where.get(mi) for mi in truth}
