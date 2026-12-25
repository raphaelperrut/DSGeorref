"""The national triage with the AI matchers (EPIC-112 Lote 2, ADR-074 D3, D4).

The profile (`triage-profile` 2.0.0) declares the matchers in order. Each step matches the
mosaic against one image per MI sheet, the sheet and a margin around it. The first step sees
every sheet; the next one only the `keep` best of the step before, or every sheet when that
step found none: a matcher that says nothing discards nothing. The matchers only see the
right place with the mosaic within a few degrees of north, so each step tries the turns of
`rotations_deg`; from the second step on they add to the turn the step before found for that
sheet, which is what aligns the mosaic for the stricter matcher. The time budget stops the
search, never the result: what was matched is kept and the next run goes on from there.

A sheet's score is the sum of its inliers over the steps, so a sheet both matchers point to
comes before one only one of them does. The triage only discards: the operator confirms.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import TriageError, ranked

MATCHER_PROFILE_VERSION = "2.0.0"
MATCHER_TRIAGE_VERSION = "2.2.0"
MOSAICS = ("coarse", "fine")
MAX_TURNS = 36
STEP_NUMBERS = {
    "gsd_m": (5.0, 500.0),
    "margin_km": (0.0, 50.0),
    "ransac_px": (0.5, 20.0),
    "min_inliers": (4, 1000),
    "keep": (1, 10_000),
}
NUMBERS = {
    "report_top": (1, 1000),
    "scale_tolerance_ratio": (0.0, 0.9),
    "max_side_px": (64, 4096),
    "budget_hours": (0.01, 1000.0),
}
INTEGERS = ("min_inliers", "keep", "report_top", "max_side_px")


@dataclass(frozen=True)
class MatcherStep:
    matcher_id: str
    mosaic: str  # which national mosaic: coarse or fine
    gsd_m: float
    margin_km: float
    ransac_px: float
    min_inliers: int
    keep: int
    rotations_deg: tuple[float, ...]


@dataclass(frozen=True)
class MatcherTriage:
    profile_id: str
    report_top: int
    scale_tolerance_ratio: float
    max_side_px: int  # the largest image the matchers take: a longer mosaic goes in pieces
    budget_hours: float
    steps: tuple[MatcherStep, ...]


def _numbers(raw: Mapping[str, Any], limits: Mapping[str, Any], where: str) -> dict[str, Any]:
    found = {}
    for name, (low, high) in limits.items():
        value = raw[name]
        kinds = int if name in INTEGERS else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise TriageError(f"{where}: {name} entre {low} e {high}")
        found[name] = value
    return found


def _turns(turns: Any, where: str) -> tuple[float, ...]:
    if (
        not isinstance(turns, list)
        or not 1 <= len(turns) <= MAX_TURNS
        or any(isinstance(t, bool) or not isinstance(t, int | float) for t in turns)
        or any(not -180 <= t <= 180 for t in turns)
        or len(set(turns)) != len(turns)
    ):
        raise TriageError(f"{where}: rotations_deg de 1 a {MAX_TURNS} giros, de -180 a 180")
    return tuple(float(t) for t in turns)


def _step(raw: Any, number: int) -> MatcherStep:
    where = f"perfil da triagem: casador {number}"
    keys = {"matcher_id", "mosaic", "rotations_deg", *STEP_NUMBERS}
    if not isinstance(raw, Mapping) or set(raw) != keys:
        raise TriageError(f"{where}: chaves {', '.join(sorted(keys))}")
    if raw["mosaic"] not in MOSAICS or not str(raw["matcher_id"]).strip():
        raise TriageError(f"{where}: mosaic é coarse ou fine, e matcher_id não é vazio")
    return MatcherStep(
        matcher_id=str(raw["matcher_id"]),
        mosaic=str(raw["mosaic"]),
        rotations_deg=_turns(raw["rotations_deg"], where),
        **_numbers(raw, STEP_NUMBERS, where),
    )


def parse_matcher_profile(document: Any) -> MatcherTriage:
    where = "perfil da triagem"
    keys = {"schema_version", "profile_id", "matchers", *NUMBERS}
    if (
        not isinstance(document, Mapping)
        or not keys <= set(document)
        or set(document) - keys - {"provisional", "note"}
    ):
        raise TriageError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != MATCHER_PROFILE_VERSION:
        raise TriageError(
            f"{where}: com --modelpack, schema_version deve ser {MATCHER_PROFILE_VERSION}"
        )
    if not isinstance(document["matchers"], list) or not document["matchers"]:
        raise TriageError(f"{where}: matchers vazia")
    steps = tuple(_step(raw, k) for k, raw in enumerate(document["matchers"], 1))
    if len({s.matcher_id for s in steps}) != len(steps):
        raise TriageError(f"{where}: casador repetido")
    numbers = _numbers(document, NUMBERS, where)
    return MatcherTriage(profile_id=str(document["profile_id"]), steps=steps, **numbers)


def passed(rows: Sequence[Mapping[str, Any]], step: MatcherStep) -> list[int] | None:
    """The sheets (fid) the step passes on, best first; None when it found none, and then
    the next step sees every sheet."""
    found = [int(r["fid"]) for r in ranked(rows) if int(r["inliers"]) > 0]
    return found[: step.keep] or None


def together(steps: Sequence[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """Every sheet any step matched, ranked by the sum of its inliers, with the position in
    the ground (scale, rotation, matrix) of the step that had most."""
    by_fid: dict[int, list[Mapping[str, Any]]] = {}
    for rows in steps:
        for row in rows:
            if int(row["inliers"]) > 0:
                by_fid.setdefault(int(row["fid"]), []).append(row)
    found = []
    for rows in by_fid.values():
        best = max(rows, key=lambda r: int(r["inliers"]))
        found.append({**best, "inliers": sum(int(r["inliers"]) for r in rows)})
    return ranked(found)
