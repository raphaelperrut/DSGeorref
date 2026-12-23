"""From the sheet the national triage found to the position of each photo (EPIC-112 Lote 3,
ADR-074): the operator says nothing about where the lot falls.

The triage gives where the corners of the relative mosaic fall; the mosaic knows where each
photo is in it. `clear` says whether the first candidate stands out: every matcher of the
triage saw it, and its inliers are at least `min_lead` times the ones of the next. When it
does not, nothing is placed: the operator picks a candidate, or gives the position by hand.
The position is a starting window for the cascade, never a georeference: the SGV judges.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from .profile import MosaicError

POSITIONS_VERSION = "1.0.0"
MIN_LEAD = 3.0


def clear(candidates: Sequence[Mapping[str, Any]], min_lead: float) -> str | None:
    """Why the first candidate cannot be taken without the operator; None when it can."""
    if not candidates:
        return "a triagem não achou nenhuma folha"
    first = candidates[0]
    unseen = sorted(m for m, n in first["inliers_by_matcher"].items() if int(n) == 0)
    if unseen:
        return f"a folha {first['mi']} não foi confirmada por {', '.join(unseen)}"
    if len(candidates) > 1:
        lead = int(first["inliers"]) / max(1, int(candidates[1]["inliers"]))
        if lead < min_lead:
            return (
                f"a folha {first['mi']} tem só {lead:.1f} vezes os pontos da "
                f"{candidates[1]['mi']} (mínimo: {min_lead:g})"
            )
    return None


def placed(
    footprint: Sequence[Sequence[float]],
    canvas: tuple[int, int],
    to_mosaic: Mapping[str, Any],
    sizes: Mapping[str, tuple[int, int]],
) -> dict[str, tuple[float, float]]:
    """The centre (longitude, latitude) of each photo of the mosaic, whose corners fall on
    `footprint`: top left, top right, bottom right, bottom left."""
    corners = np.asarray(footprint, np.float64)
    if corners.shape != (4, 2) or not np.isfinite(corners).all():
        raise MosaicError("a pegada do candidato deve ter quatro cantos")
    width, height = canvas
    found = {}
    for name, matrix in sorted(to_mosaic.items()):
        x, y, z = np.asarray(matrix, np.float64) @ [sizes[name][0] / 2, sizes[name][1] / 2, 1.0]
        u, v = x / z / width, y / z / height
        # the corners are of a similarity: a parallelogram, up to the projection of degrees
        point = corners[0] + u * (corners[1] - corners[0]) + v * (corners[3] - corners[0])
        found[name] = (float(point[0]), float(point[1]))
    return found
