"""A homography-candidate 1.1.0 to 1.4.0 document -> SGV Evidence (EPIC-024 Lote 3).

The SGV reads the candidate through its published contract only (no BC-006 types, ADR-046
independence): status, homography, inliers, counts, sizes, CRS and window. The verifier
adds what the candidate cannot know: the target's approximate GSD, the reference CRS and
the context area (the declared prior, when there is one). A document that is not a
1.1.0 candidate, or an estimated one whose inliers disagree with its own counts, is
refused; a failed candidate may count inliers it does not list (e.g. a degenerate set).
A 1.3.0 candidate (an AI matcher made it, EPIC-050) is judged exactly like the others: the
SGV never reads which matcher made a candidate. A 1.4.0 candidate (EPIC-051) also names
its estimator; the SGV does not read that either.
"""

from collections.abc import Mapping
from typing import Any

import numpy as np

from .errors import SgvError
from .evidence import Box, Evidence

# 1.2.0: pyramid (EPIC-047); 1.3.0: AI (EPIC-050); 1.4.0: estimator named (EPIC-051)
CANDIDATE_VERSIONS = ("1.1.0", "1.2.0", "1.3.0", "1.4.0")


def _array(raw: Any, columns: int, where: str) -> np.ndarray:
    try:
        array = np.asarray(raw, dtype=float)
    except (TypeError, ValueError) as error:
        raise SgvError(f"candidato: {where} não numérico") from error
    if array.ndim != 2 or array.shape[1] != columns or not np.isfinite(array).all():
        raise SgvError(f"candidato: {where} com forma ou valores inválidos")
    return array


def evidence_of(
    candidate: Mapping[str, Any],
    gsd_m: float,
    reference_crs: str,
    context: Box | None,
    terrain: Box | None = None,
) -> Evidence:
    if candidate.get("schema_version") not in CANDIDATE_VERSIONS:
        raise SgvError("candidato: o SGV lê homography-candidate 1.1.0, 1.2.0 ou 1.3.0")
    if not gsd_m > 0:
        raise SgvError("candidato: GSD aproximado do alvo deve ser positivo")
    try:
        estimated = candidate["status"] == "estimated"
        counts, target, reference = (
            candidate["correspondences"],
            candidate["target"],
            candidate["reference"],
        )
        if estimated:
            h = _array(candidate["homography"], 3, "homografia")
            pairs = candidate["inliers"]
            inliers = np.c_[
                _array(pairs["target_px"], 2, "inliers"),
                _array(pairs["reference_xy"], 2, "inliers"),
            ]
        else:  # a failed candidate keeps its counts but carries no inlier list
            h, inliers = None, np.zeros((0, 4))
        if estimated and len(inliers) != int(counts["inliers"]):
            raise SgvError("candidato: inliers não batem com a contagem declarada")
        window = tuple(float(v) for v in reference["window"])
        return Evidence(
            candidate_id=str(candidate["candidate_id"]),
            estimated=estimated and h is not None,
            homography=None if h is None or h.shape != (3, 3) else h,
            inliers=inliers,
            candidates=int(counts["candidates"]),
            size=(int(target["width"]), int(target["height"])),
            gsd_m=float(gsd_m),
            candidate_crs=str(reference["crs"]),
            reference_crs=reference_crs,
            window=(window[0], window[1], window[2], window[3]),
            context=context,
            terrain=terrain,
        )
    except (KeyError, TypeError, IndexError, ValueError) as error:
        if isinstance(error, SgvError):
            raise
        raise SgvError(f"candidato malformado: {error}") from error
