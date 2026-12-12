"""The final GCPs of a pair: balanced, with every discard explained (EPIC-052 Lote 1, ADR-045,
REQ-GCP-001; decisions D1 and D2 of the Owner, 11/12/2026).

From the correspondences the estimator looked at (target pixel, reference map coordinate)
and the homography it chose, the selection keeps a set of GCPs that balances:
- quality: each point's residual, in reference metres, under the homography; an inlier
  beyond `max_residual_factor` times the median inlier residual is set aside;
- coverage: at most `per_cell` GCPs in each cell of a `grid` x `grid` cut of the target;
- diversity: no two GCPs closer than `min_spacing` times the target's diagonal;
- conditioning: the condition number of the normalised DLT system of the GCPs kept,
  flagged above `max_condition`.

Points are taken from the smallest residual up, ties by their order, so the selection is
deterministic. Every correspondence ends up used or discarded with one reason:
`estimator_outlier` (the estimator did not keep it), `high_residual`, `cell_quota` or
`too_close`. The homography is not refitted (D1): the selection chooses and documents the
final GCPs; it is written next to the candidate, which it names by SHA-256 (D2).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..homography.errors import GeoreferencingError
from .settings import GcpSelectionSettings, parse_gcp_selection, settings_document

SCHEMA_VERSION = "1.0.0"
REASONS = ("estimator_outlier", "high_residual", "cell_quota", "too_close")
Array = NDArray[np.float64]


@dataclass(frozen=True)
class GcpPoint:
    target_px: tuple[float, float]
    reference_xy: tuple[float, float]
    residual_m: float | None  # None: the homography sends it beyond the horizon
    cell: int
    reason: str | None  # None: used


@dataclass(frozen=True)
class GcpSelection:
    settings: GcpSelectionSettings
    width: int
    height: int
    points: tuple[GcpPoint, ...]
    condition_number: float | None  # None: fewer than four GCPs

    @property
    def used(self) -> tuple[GcpPoint, ...]:
        return tuple(p for p in self.points if p.reason is None)

    @property
    def well_conditioned(self) -> bool:
        number = self.condition_number
        return number is not None and number <= self.settings.max_condition


def residuals(homography: Array, target: Array, reference: Array) -> Array:
    """Distance, in reference units, from H(target) to reference; inf beyond the horizon."""
    mapped = np.c_[target, np.ones(len(target))] @ np.asarray(homography, float).T
    w = mapped[:, 2]
    out = np.full(len(target), math.inf)
    ok = w > 0
    out[ok] = np.hypot(
        mapped[ok, 0] / w[ok] - reference[ok, 0], mapped[ok, 1] / w[ok] - reference[ok, 1]
    )
    return out


def _normalise(points: Array) -> Array:
    centred = points - points.mean(axis=0)
    spread = float(np.mean(np.hypot(centred[:, 0], centred[:, 1])))
    return centred * (math.sqrt(2) / spread) if spread > 0 else centred


def condition_number(target: Array, reference: Array) -> float | None:
    """Of the normalised DLT system (Hartley): the largest singular value over the eighth;
    large means the GCPs barely pin down one of the homography's degrees of freedom."""
    if len(target) < 4:
        return None
    a, b = _normalise(target), _normalise(reference)
    rows = []
    for (x, y), (u, v) in zip(a, b, strict=True):
        rows.append([-x, -y, -1.0, 0.0, 0.0, 0.0, u * x, u * y, u])
        rows.append([0.0, 0.0, 0.0, -x, -y, -1.0, v * x, v * y, v])
    singular = np.linalg.svd(np.array(rows), compute_uv=False)
    return math.inf if singular[7] <= 0 else float(singular[0] / singular[7])


def _cells(target: Array, width: int, height: int, grid: int) -> NDArray[np.int64]:
    col = np.clip((target[:, 0] / width * grid).astype(int), 0, grid - 1)
    row = np.clip((target[:, 1] / height * grid).astype(int), 0, grid - 1)
    cells: NDArray[np.int64] = row * grid + col
    return cells


def _reasons(
    target: Array, residual: Array, inliers: NDArray[np.bool_], cells: Any, s: GcpSelectionSettings,
    spacing: float,
) -> list[str | None]:  # fmt: skip
    reasons: list[str | None] = ["estimator_outlier"] * len(target)
    kept = residual[inliers & np.isfinite(residual)]
    limit = s.max_residual_factor * float(np.median(kept)) if len(kept) else math.inf
    per_cell = np.zeros(s.grid * s.grid, int)
    chosen: list[Array] = []
    for i in sorted(np.flatnonzero(inliers), key=lambda k: (residual[k], k)):
        if not residual[i] <= limit:
            reasons[i] = "high_residual"
        elif per_cell[cells[i]] >= s.per_cell:
            reasons[i] = "cell_quota"
        elif any(math.dist(target[i], c) < spacing for c in chosen):
            reasons[i] = "too_close"
        else:
            reasons[i] = None
            per_cell[cells[i]] += 1
            chosen.append(target[i])
    return reasons


def select_gcps(
    target: Sequence[Sequence[float]],
    reference: Sequence[Sequence[float]],
    inliers: Sequence[bool],
    homography: Sequence[Sequence[float]],
    size: tuple[int, int],
    settings: GcpSelectionSettings,
) -> GcpSelection:
    """`target` (pixels) and `reference` (map units) are every correspondence the estimator
    looked at; `inliers` marks the ones it kept; `size` is the target's (width, height)."""
    src, dst = np.asarray(target, float).reshape(-1, 2), np.asarray(reference, float).reshape(-1, 2)
    mask = np.asarray(inliers, bool)
    width, height = size
    if not len(src) == len(dst) == len(mask) or width < 1 or height < 1:
        raise GeoreferencingError("seleção de GCPs: listas de tamanhos diferentes ou imagem vazia")
    residual = residuals(np.asarray(homography, float), src, dst)
    cells = _cells(src, width, height, settings.grid)
    spacing = settings.min_spacing * math.hypot(width, height)
    reasons = _reasons(src, residual, mask, cells, settings, spacing)
    points = tuple(
        GcpPoint(
            (float(src[i, 0]), float(src[i, 1])),
            (float(dst[i, 0]), float(dst[i, 1])),
            float(residual[i]) if math.isfinite(residual[i]) else None,
            int(cells[i]),
            reasons[i],
        )
        for i in range(len(src))
    )
    used = [i for i, r in enumerate(reasons) if r is None]
    return GcpSelection(settings, width, height, points, condition_number(src[used], dst[used]))


def _summary(selection: GcpSelection) -> dict[str, Any]:
    used = selection.used
    cells = selection.settings.grid**2
    covered = len({p.cell for p in used})
    kept = [p.residual_m for p in used if p.residual_m is not None]
    number = selection.condition_number
    return {
        "correspondences": len(selection.points),
        "used": len(used),
        "discarded": {r: sum(p.reason == r for p in selection.points) for r in REASONS},
        "cells_covered": covered,
        "cells_total": cells,
        "coverage": round(covered / cells, 4),
        "median_residual_m": round(float(np.median(kept)), 3) if kept else None,
        "condition_number": None
        if number is None or not math.isfinite(number)
        else round(number, 1),
        "well_conditioned": selection.well_conditioned,
    }


def _columns(points: Sequence[GcpPoint], used: bool) -> dict[str, list[Any]]:
    columns: dict[str, list[Any]] = {"target_px": [], "reference_xy": [], "residual_m": []}
    columns["cell" if used else "reason"] = []
    for p in points:
        columns["target_px"].append([round(v, 3) for v in p.target_px])
        columns["reference_xy"].append([round(v, 3) for v in p.reference_xy])
        columns["residual_m"].append(None if p.residual_m is None else round(p.residual_m, 3))
        columns["cell" if used else "reason"].append(p.cell if used else p.reason)
    return columns


def gcp_selection_document(
    selection: GcpSelection, pair_id: str, candidate_sha256: str
) -> dict[str, Any]:
    """gcp-selection 1.0.0: `<pair>.gcps.json`, next to the candidate it names."""
    return {
        "schema_version": SCHEMA_VERSION,
        "pair_id": pair_id,
        "candidate_sha256": candidate_sha256,
        "settings": settings_document(selection.settings),
        "target": {"width": selection.width, "height": selection.height},
        "summary": _summary(selection),
        "used": _columns(selection.used, True),
        "discarded": _columns([p for p in selection.points if p.reason is not None], False),
    }


def parse_gcp_selection_document(document: Mapping[str, Any]) -> GcpSelection:
    """Reads a gcp-selection 1.0.0 back (EPIC-063 builds on it); fails closed."""
    w = "gcps"
    try:
        if document["schema_version"] != SCHEMA_VERSION:
            raise GeoreferencingError(f"{w}: schema_version deve ser {SCHEMA_VERSION}")
        settings = parse_gcp_selection(document["settings"], f"{w}.settings")
        size = (int(document["target"]["width"]), int(document["target"]["height"]))
        points = [*_read(document["used"], True), *_read(document["discarded"], False)]
        target = [p.target_px for p in points]
        selection = GcpSelection(settings, size[0], size[1], tuple(points), None)
        used = selection.used
        number = condition_number(
            np.array([p.target_px for p in used]), np.array([p.reference_xy for p in used])
        )
        selection = GcpSelection(settings, size[0], size[1], tuple(points), number)
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise GeoreferencingError(f"{w}: documento ilegível: {error}") from error
    if not target or not _agrees(_summary(selection), document["summary"]):
        raise GeoreferencingError(f"{w}: summary não confere com os pontos")
    return selection


def _agrees(found: Mapping[str, Any], written: Any) -> bool:
    """Counts must match exactly; residual and condition within the rounding of the file."""
    exact = ("correspondences", "used", "discarded", "cells_covered", "cells_total", "coverage")
    if not isinstance(written, Mapping) or set(written) != set(found):
        return False
    if any(found[k] != written[k] for k in (*exact, "well_conditioned")):
        return False
    for key, tolerance in (("median_residual_m", 0.01), ("condition_number", 1e-3)):
        a, b = found[key], written[key]
        if (a is None) != (b is None) or (
            a is not None and abs(a - b) > tolerance * max(1, abs(b))
        ):
            return False
    return True


def _read(columns: Mapping[str, Any], used: bool) -> list[GcpPoint]:
    out = []
    key = "cell" if used else "reason"
    rows = zip(
        columns["target_px"],
        columns["reference_xy"],
        columns["residual_m"],
        columns[key],
        strict=True,
    )
    for t, r, residual, extra in rows:
        if not used and extra not in REASONS:
            raise ValueError(f"motivo desconhecido: {extra}")
        point = (float(t[0]), float(t[1])), (float(r[0]), float(r[1]))
        value = None if residual is None else float(residual)
        out.append(GcpPoint(*point, value, int(extra) if used else -1, None if used else extra))
    return out
