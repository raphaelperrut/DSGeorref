"""Prior -> Region in each reference's CRS (EPIC-022 Lote 1, ADR-041).

Sheets are SIRGAS 2000 geographic (EPSG:4674); boxes and points carry their own CRS.
Boxes are converted with densified edges (a projected box of a geographic sheet bulges),
and the result is the box that contains the converted outline. Points convert directly;
their radius is metres and stays as given. Axis order is always x-y (always_xy).
"""

from functools import lru_cache

import pyproj

from ..domain.search import Prior, Reference, Region, SearchError, SheetIndex

SHEETS_CRS = "EPSG:4674"
DENSIFY = 21  # points per edge when converting a box


@lru_cache(maxsize=32)
def _transformer(source: str, target: str) -> pyproj.Transformer:
    return pyproj.Transformer.from_crs(source, target, always_xy=True)


def _box(
    crs: str, box: tuple[float, float, float, float], target: str
) -> tuple[float, float, float, float]:
    if crs == target:
        return box
    x0, y0, x1, y1 = _transformer(crs, target).transform_bounds(*box, densify_pts=DENSIFY)
    return float(x0), float(y0), float(x1), float(y1)


def region(prior: Prior, reference: Reference, sheets: SheetIndex) -> Region:
    """`prior` in `reference.crs`; SearchError for unknown sheets or unknown priors."""
    if prior.kind == "sheet" and prior.system and prior.code:
        label = f"folha {prior.system} {prior.code}"
        return Region(
            box=_box(SHEETS_CRS, sheets.bounds(prior.system, prior.code), reference.crs),
            label=label,
        )
    if prior.kind == "bbox" and prior.crs and prior.bounds:
        return Region(
            box=_box(prior.crs, prior.bounds, reference.crs), label=f"retângulo em {prior.crs}"
        )
    if prior.kind == "point" and prior.crs and prior.point and prior.uncertainty_m:
        x, y = _transformer(prior.crs, reference.crs).transform(*prior.point)
        label = f"{prior.point[0]:.5f}, {prior.point[1]:.5f} em {prior.crs}"
        return Region(center=(float(x), float(y)), radius_m=prior.uncertainty_m, label=label)
    raise SearchError(f"informação prévia sem área: {prior.kind}")


def reproject(point: tuple[float, float], source: str, target: str) -> tuple[float, float]:
    if source == target:
        return point
    x, y = _transformer(source, target).transform(*point)
    return float(x), float(y)
