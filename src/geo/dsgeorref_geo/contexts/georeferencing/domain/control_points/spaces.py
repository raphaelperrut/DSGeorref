"""The coordinate spaces of a ground control point (EPIC-063, ADR-070 D4, ADR-041, REQ-CRS-001).

A point is measured in two spaces: the photo's pixel (`pixel`: the target image, origin at the
top-left corner of the first pixel, column then row, in pixels; the candidate's
`target_pixel_corner_origin`) and the reference raster's metric CRS (`reference`, the working
metric CRS: easting then northing, in metres). Three more are derived from the reference one,
never measured: `target` (the CRS of the delivered product), `discovery` (WGS 84, longitude
then latitude, degrees) and `display` (EPSG:3857). Each declares its CRS, axis order and unit;
the chain of transformations between them is kept with the points (`transforms`).

The domain does not transform: the adapter injects a `Project` that carries reference
coordinates to a derived space, and says how (its operation, for the lineage).
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .errors import ControlPointError

MEASURED = ("pixel", "reference")
DERIVED = ("target", "discovery", "display")
SPACES = (*MEASURED, *DERIVED)
PIXEL_CONVENTION = "target_pixel_corner_origin"
AXES = ("column_row", "easting_northing", "longitude_latitude")
UNITS = ("pixel", "metre", "degree")
FIXED = {"discovery": ("EPSG:4326", "longitude_latitude", "degree"),
         "display": ("EPSG:3857", "easting_northing", "metre")}  # fmt: skip
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
XY = tuple[float, float]
# (derived space, reference coordinates) -> the same points in that space
Project = Callable[[str, Sequence[XY]], list[XY]]


@dataclass(frozen=True)
class Space:
    name: str
    crs: str | None  # None for the pixel space
    axis_order: str
    unit: str


def space_document(space: Space) -> dict[str, Any]:
    return {"crs": space.crs, "axis_order": space.axis_order, "unit": space.unit}


def parse_space(name: str, document: Any) -> Space:
    if not isinstance(document, Mapping):
        raise ControlPointError(f"espaço {name}: objeto")
    crs, axes, unit = document.get("crs"), document.get("axis_order"), document.get("unit")
    if name == "pixel":
        if (crs, axes, unit) != (None, "column_row", "pixel"):
            raise ControlPointError("espaço pixel: sem CRS, column_row, pixel")
    elif not isinstance(crs, str) or not EPSG.match(crs) or axes not in AXES[1:]:
        raise ControlPointError(f"espaço {name}: CRS EPSG e ordem de eixos declarados")
    elif unit not in UNITS[1:] or (axes == "longitude_latitude") != (unit == "degree"):
        raise ControlPointError(f"espaço {name}: unidade incoerente com os eixos")
    if name in FIXED and (crs, axes, unit) != FIXED[name]:
        raise ControlPointError(f"espaço {name}: {FIXED[name][0]}")
    if name == "reference" and unit != "metre":
        raise ControlPointError("espaço reference: CRS métrico de trabalho")
    return Space(name, crs, str(axes), str(unit))


def xy(value: Any, name: str) -> XY:
    numbers = isinstance(value, list) and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in value
    )
    if not numbers or len(value) != 2:
        raise ControlPointError(f"coordenada {name}: [x, y] numérico")
    x, y = float(value[0]), float(value[1])
    if x != x or y != y or abs(x) == float("inf") or abs(y) == float("inf"):
        raise ControlPointError(f"coordenada {name}: finita")
    return x, y
