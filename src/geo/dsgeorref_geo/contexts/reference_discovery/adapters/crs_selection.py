"""Measuring the working-CRS candidates of an area with pyproj (EPIC-093, ADR-072, REQ-CRS-004).

`candidates(area, profile)` lists the CRSs of the profile's family (SIRGAS 2000 / UTM, EPSG
31965 to 31985) whose area of use reaches the area, and measures each one: whether its area
of use, widened by the profile's margin, covers the whole area, whether it is projected in
metres, its hemisphere and its largest scale distortion |k - 1| over a 5 x 5 grid on the
area (pyproj's meridional scale; conformal, so the same in every direction).
`measure(crs, area, margin)` does the same for one CRS asked by name.
`select_working(area, profile, requested)` gives the domain's decision (crs-selection 1.0.0).
pyproj never reaches the network here.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import CRS, Proj
from pyproj.exceptions import CRSError

from ..domain.crs.selection import (
    Candidate,
    SelectionError,
    SelectionProfile,
    parse_aoi,
    parse_profile,
    select,
)

FAMILY_CODES = {"sirgas2000-utm": range(31965, 31986)}  # SIRGAS 2000 / UTM 11N..22N, 17S..25S
GRID = 5
EPS_DEG = 1e-9


def _grid(area: Mapping[str, float]) -> tuple[np.ndarray, np.ndarray]:
    lon, lat = np.meshgrid(np.linspace(area["west"], area["east"], GRID),
                           np.linspace(area["south"], area["north"], GRID))  # fmt: skip
    return lon.ravel(), lat.ravel()


def _covers(crs: CRS, area: Mapping[str, float], margin: float) -> bool | None:
    """True when the area of use, widened by `margin` degrees, holds the whole area, False
    when it holds part of it, None when the two do not meet."""
    use = crs.area_of_use
    if use is None:
        return False
    west, south = use.west - margin - EPS_DEG, use.south - margin - EPS_DEG
    east, north = use.east + margin + EPS_DEG, use.north + margin + EPS_DEG
    if east < area["west"] or west > area["east"] or north < area["south"] or south > area["north"]:
        return None
    return (
        west <= area["west"]
        and area["east"] <= east
        and south <= area["south"]
        and (area["north"] <= north)
    )


def _distortion(crs: CRS, area: Mapping[str, float]) -> float | None:
    if not crs.is_projected:
        return None
    lon, lat = _grid(area)
    try:
        factors = Proj(crs).get_factors(lon, lat)
    except Exception:  # pyproj raises several kinds for points it cannot project
        return None
    k = np.asarray(factors.meridional_scale, dtype=np.float64)
    if not np.all(np.isfinite(k)):
        return None
    return float(np.max(np.abs(k - 1.0)) * 1e6)


def _unit(crs: CRS) -> str:
    axes = crs.axis_info
    return axes[0].unit_name if axes else ""


def _hemisphere(crs: CRS) -> str | None:
    """A transverse Mercator's hemisphere by its false northing; None for other projections."""
    op = crs.coordinate_operation
    if op is None or "Transverse Mercator" not in op.method_name:
        return None
    northing = next((float(p.value) for p in op.params if p.name == "False northing"), 0.0)
    return "south" if northing >= 5_000_000 else "north"


def measure(crs: CRS, area: Mapping[str, float], margin: float) -> Candidate:
    code = crs.to_epsg()
    covers = _covers(crs, area, margin)
    return Candidate(
        crs=f"EPSG:{code}" if code else crs.name,
        name=crs.name,
        projected=crs.is_projected,
        unit=_unit(crs),
        covers=bool(covers),
        max_distortion_ppm=_distortion(crs, area) if covers else None,
        hemisphere=_hemisphere(crs),
    )


def candidates(area: Mapping[str, float], profile: SelectionProfile) -> list[Candidate]:
    """The family's CRSs whose area of use meets the area, measured."""
    found = []
    for code in FAMILY_CODES[profile.family]:
        crs = CRS.from_epsg(code)
        if _covers(crs, area, profile.area_of_use_margin_deg) is not None:
            found.append(measure(crs, area, profile.area_of_use_margin_deg))
    return found


def load_profile(path: Path) -> SelectionProfile:
    try:
        return parse_profile(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise SelectionError(f"perfil de seleção de CRS ilegível: {path.name}: {error}") from error


def select_working(
    area: Any, profile: SelectionProfile, requested: str | None = None
) -> dict[str, Any]:
    """The working CRS of `area` (degrees, EPSG:4674), chosen or checked when `requested`."""
    region = parse_aoi(area)
    if requested is None:
        found = candidates(region, profile)
    else:
        try:
            found = [
                replace(
                    measure(CRS.from_user_input(requested), region, profile.area_of_use_margin_deg),
                    crs=requested,
                )
            ]
        except CRSError as error:
            raise SelectionError(f"CRS pedido desconhecido: {requested}") from error
    return select(region, found, profile, requested)
