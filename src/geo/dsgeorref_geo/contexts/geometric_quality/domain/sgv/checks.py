"""The seven hard gates of the SGV (EPIC-024 Lote 2, ADR-046): no override, ever.

- `metrics_present`: every catalog metric computed and finite;
- `model_valid`: a finite, invertible homography whose useful-area grid lies before the
  horizon (w > 0);
- `no_reflection`: the Jacobian determinant is negative on the grid (pixels grow down,
  northings grow up, so a faithful photo flips the sign; a positive one is mirrored);
- `no_foldover`: that sign never changes on the grid;
- `crs_coherent`: candidate and reference share one EPSG CRS;
- `min_inliers`: at least the profile's minimum;
- `within_context`: the footprint centre lies inside the context (the declared prior, or
  the matching window) grown by half the window, the margin the search uses.
A gate that cannot be evaluated (no homography) fails: fail-closed.
"""

import re

import numpy as np
from numpy.typing import NDArray

from .evidence import Evidence
from .geometry import area_of, grid, project
from .measures import Values
from .profile import SgvProfile
from .shape_metrics import determinants
from .verdict import HardGate

EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")


def _model(e: Evidence, points: NDArray[np.float64]) -> tuple[bool, str]:
    h = e.homography
    if not e.estimated or h is None:
        return False, "o estimador não produziu homografia"
    if not np.isfinite(h).all() or abs(float(np.linalg.det(h))) < 1e-18:
        return False, "homografia não finita ou não inversível"
    _, ahead = project(h, points)
    return (
        (True, "inversível, área útil antes do horizonte")
        if ahead.all()
        else (False, "parte da área útil além do horizonte")
    )


def _context(e: Evidence) -> tuple[bool, str]:
    if e.homography is None:
        return False, "sem homografia, sem pegada"
    w, hgt = e.size
    centre, _ = project(e.homography, np.array([[w / 2, hgt / 2]], float))
    cx, cy = float(centre[0, 0]), float(centre[0, 1])
    box = e.context or e.window
    margin = max(e.window[2] - e.window[0], e.window[3] - e.window[1]) / 2
    inside = box[0] - margin <= cx <= box[2] + margin and box[1] - margin <= cy <= box[3] + margin
    where = "informação prévia" if e.context else "janela do casamento"
    return (
        inside,
        f"centro da pegada {'dentro' if inside else 'fora'} da {where} acrescida de meia janela",
    )


def hard_gates(e: Evidence, metrics: Values, profile: SgvProfile) -> tuple[HardGate, ...]:
    area = area_of(e.size, profile.useful_area_border_ratio, profile.useful_area, e.terrain)
    points = grid(area, profile.jacobian_grid)
    valid, why = _model(e, points)
    signs = (
        np.sign(determinants(e.homography, points))
        if valid and e.homography is not None
        else np.array([])
    )
    missing = sorted(k for k, v in metrics.items() if v is None)
    crs_ok = e.candidate_crs == e.reference_crs and bool(EPSG.match(e.candidate_crs))
    inside, context = _context(e)
    n = len(e.inliers)
    return (
        HardGate(
            "metrics_present",
            not missing,
            len(metrics) - len(missing),
            len(metrics),
            "todas presentes e finitas" if not missing else "ausentes: " + ", ".join(missing),
        ),
        HardGate("model_valid", valid, valid, True, why),
        HardGate(
            "no_reflection",
            bool(len(signs)) and bool((signs < 0).all()),
            "negativo" if len(signs) and (signs < 0).all() else "não negativo",
            "negativo",
            "determinante do Jacobiano negativo na área útil (orientação preservada)",
        ),
        HardGate(
            "no_foldover",
            bool(len(signs)) and len(set(signs.tolist())) == 1,
            len(set(signs.tolist())),
            1,
            "sinal do Jacobiano constante na área útil",
        ),
        HardGate(
            "crs_coherent",
            crs_ok,
            e.candidate_crs,
            e.reference_crs,
            "CRS do candidato igual ao da referência",
        ),
        HardGate("min_inliers", n >= profile.min_inliers, n, profile.min_inliers, f"{n} inliers"),
        HardGate("within_context", inside, inside, True, context),
    )
