"""Declared against observed geospatial metadata (SPEC-005 §30).

What a descriptor declares about a raster (CRS, bbox, shape as rows and columns,
resolution, nodata, pixel semantics, bands) must be what an independent reader finds in
the file. Every declared key is compared, `null` included: a mask in photo space declares
`crs: null` and the file must have no CRS. Lengths and positions are compared with a
relative tolerance of 1e-9 (floating point round-trips), everything else exactly.
"""

import math
from collections.abc import Mapping
from typing import Any

TOLERANCE = 1e-9


def _close(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    if len(a) != len(b):
        return False
    return all(
        math.isclose(x, y, rel_tol=TOLERANCE, abs_tol=TOLERANCE) for x, y in zip(a, b, strict=True)
    )


def _same_nodata(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return bool(a == b)


def _bands(declared: Any, observed: Any) -> bool:
    if declared is None or observed is None:
        return declared is observed
    keys = ("index", "data_type")
    return [{k: b.get(k) for k in keys} for b in declared] == [
        {k: b.get(k) for k in keys} for b in observed
    ]


def mismatches(declared: Mapping[str, Any], observed: Mapping[str, Any]) -> list[str]:
    """The declared keys whose value the file contradicts."""
    checks = {
        "crs": lambda a, b: a == b,
        "bbox": _close,
        "resolution": _close,
        "shape": lambda a, b: (a is not None and b is not None and list(a) == list(b)) or a is b,
        "nodata": _same_nodata,
        "pixel_is_area": lambda a, b: a == b,
        "bands": _bands,
    }
    return [key for key in declared if not checks[key](declared[key], observed.get(key))]
