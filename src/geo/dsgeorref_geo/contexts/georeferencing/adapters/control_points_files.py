"""The files a version of the GCPs goes out as, and how they are read back (EPIC-063 Lote 2,
ADR-070 D6, D7, REQ-GCP-002).

- GeoPackage (`<base>.gpkg`): layer `gcps`, points in the reference's CRS, coloured by state
  in QGIS; the attributes carry the id, origin, state, reason, residual, pixel and history.
- GeoJSON (`<base>.geojson`): the same points in WGS 84 (RFC 7946, longitude then latitude).
- CSV (`<base>.csv`): one row per point with every space's coordinates.
- QGIS Georeferencer (`<base>.points`): the reference CRS in a `#CRS:` line, then mapX, mapY
  (reference), sourceX, sourceY (the photo's column and minus its row), enable (1 for a used
  point), dX, dY, residual. It has no id: its rows follow the version's order, and a row past
  them is a new point.

Read back, each file gives one row per point (`Row`). The id comes from the file (QGIS keeps
attributes); the geometry is what the operator may have moved. Writing never overwrites.
"""

import csv
import io
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyproj import CRS, Transformer

from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import (
    Layer,
    read_points,
    write_geopackage,
)

from ..domain.control_points import DERIVED, ControlPointError, ControlPoints

LAYER = "gcps"
FORMATS = {".gpkg": "geopackage", ".geojson": "geojson", ".csv": "csv", ".points": "qgis_points"}
COLOURS = {"used": "#2ca02c", "discarded": "#9e9e9e", "rejected": "#d62728",
           "withdrawn": "#000000"}  # fmt: skip
FIELDS = (("point_id", str), ("origin", str), ("state", str), ("reason", str),
          ("residual_m", float), ("pixel_col", float), ("pixel_row", float),
          ("ref_x", float), ("ref_y", float), ("history", str), ("version", int))  # fmt: skip
COLUMNS = ("point_id", "origin", "state", "reason", "pixel_col", "pixel_row", "ref_x", "ref_y",
           "target_x", "target_y", "lon", "lat", "display_x", "display_y", "residual_m",
           "history")  # fmt: skip
POINTS_HEADER = "mapX,mapY,sourceX,sourceY,enable,dX,dY,residual"


@dataclass(frozen=True)
class Row:
    point_id: str | None
    state: str | None  # None: only `enable` is known (QGIS .points)
    enabled: bool
    pixel: tuple[float, float]
    reference: tuple[float, float]
    reason: str | None


def _history(point: Any) -> str:
    return ";".join(f"{v}:{c}" for v, c in point.history)


def _attributes(cps: ControlPoints, point: Any) -> dict[str, object]:
    return {"point_id": point.point_id, "origin": point.origin, "state": point.state,
            "reason": point.reason or "", "residual_m": point.residual_m,
            "pixel_col": point.pixel[0], "pixel_row": point.pixel[1],
            "ref_x": point.reference[0], "ref_y": point.reference[1],
            "history": _history(point), "version": cps.version}  # fmt: skip


def _epsg(cps: ControlPoints) -> int:
    return int(str(cps.spaces["reference"].crs).split(":")[1])


def write_all(cps: ControlPoints, base: Path) -> list[tuple[Path, str]]:
    """Every file, next to `base` (`<dir>/<set>-v<version>`); none may exist yet."""
    paths = [(base.with_name(base.name + ext), fmt) for ext, fmt in FORMATS.items()]
    if any(path.exists() for path, _ in paths):
        raise FileExistsError(f"já existe: {base.name}.* (exporte em outra pasta)")
    features = tuple((((p.reference),), _attributes(cps, p)) for p in cps.points)
    layer = Layer(LAYER, "POINT", FIELDS, features, ("state", COLOURS))
    write_geopackage(paths[0][0], _epsg(cps), [layer])
    paths[1][0].write_text(_geojson(cps), encoding="utf-8")
    paths[2][0].write_text(_csv(cps), encoding="utf-8", newline="")
    paths[3][0].write_text(_points(cps), encoding="utf-8")
    return paths


def _geojson(cps: ControlPoints) -> str:
    features = [{"type": "Feature", "id": p.point_id,
                 "geometry": {"type": "Point", "coordinates": list(p.derived["discovery"])},
                 "properties": _attributes(cps, p)} for p in cps.points]  # fmt: skip
    return json.dumps({"type": "FeatureCollection", "name": f"{cps.set_id}-v{cps.version}",
                       "features": features}, ensure_ascii=False, indent=1) + "\n"  # fmt: skip


def _csv(cps: ControlPoints) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for p in cps.points:
        coordinates = [p.pixel, p.reference, *(p.derived[n] for n in DERIVED)]
        residual = "" if p.residual_m is None else repr(p.residual_m)
        values = [repr(v) for xy in coordinates for v in xy]
        writer.writerow([p.point_id, p.origin, p.state, p.reason or "", *values, residual,
                         _history(p)])  # fmt: skip
    return out.getvalue()


def _points(cps: ControlPoints) -> str:
    wkt = CRS.from_user_input(str(cps.spaces["reference"].crs)).to_wkt()
    lines = [f"#CRS: {wkt}", POINTS_HEADER]
    for p in cps.points:
        enable = 1 if p.state == "used" else 0
        lines.append(f"{p.reference[0]!r},{p.reference[1]!r},{p.pixel[0]!r},{-p.pixel[1]!r},"
                     f"{enable},0,0,0")  # fmt: skip
    return "\n".join(lines) + "\n"


def _number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ControlPointError(f"{name}: número") from error
    if number != number or abs(number) == float("inf"):
        raise ControlPointError(f"{name}: finito")
    return number


def _row(values: Mapping[str, Any], reference: tuple[float, float]) -> Row:
    state = str(values.get("state") or "").strip() or "used"
    pid = str(values.get("point_id") or "").strip() or None
    pixel = (_number(values.get("pixel_col"), "pixel_col"),
             _number(values.get("pixel_row"), "pixel_row"))  # fmt: skip
    return Row(pid, state, state == "used", pixel, reference,
               str(values.get("reason") or "").strip() or None)  # fmt: skip


def read_geopackage(path: Path, cps: ControlPoints) -> list[Row]:
    epsg, features = read_points(path, LAYER)
    if f"EPSG:{epsg}" != cps.spaces["reference"].crs:
        raise ControlPointError(f"GeoPackage em EPSG:{epsg}, não no CRS da referência")
    return [_row(values, point) for point, values in features]


def read_geojson(path: Path, cps: ControlPoints) -> list[Row]:
    document = json.loads(path.read_text(encoding="utf-8"))
    back = Transformer.from_crs("EPSG:4326", str(cps.spaces["reference"].crs), always_xy=True)
    rows = []
    for feature in document.get("features", []):
        lon, lat = feature["geometry"]["coordinates"][:2]
        x, y = back.transform(_number(lon, "longitude"), _number(lat, "latitude"))
        rows.append(_row(feature.get("properties") or {}, (float(x), float(y))))
    return rows


def read_csv(path: Path, cps: ControlPoints) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return [_row(r, (_number(r.get("ref_x"), "ref_x"), _number(r.get("ref_y"), "ref_y")))
            for r in rows]  # fmt: skip


def read_points_file(path: Path, cps: ControlPoints) -> list[Row]:
    """By order: row i is the version's point i; a row past them is a new point."""
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    declared = next((line[5:].strip() for line in lines if line.startswith("#CRS:")), "")
    if not declared or not CRS.from_user_input(declared).equals(
        CRS.from_user_input(str(cps.spaces["reference"].crs))
    ):
        raise ControlPointError(".points sem o CRS da referência na linha #CRS")
    body = [line for line in lines if line and not line.startswith("#")]
    if not body or body[0].replace(" ", "") != POINTS_HEADER:
        raise ControlPointError(f".points: cabeçalho {POINTS_HEADER}")
    rows = []
    for i, line in enumerate(body[1:]):
        cells = line.split(",")
        if len(cells) < 5:
            raise ControlPointError(f".points: linha {i + 2} incompleta")
        known = cps.points[i].point_id if i < len(cps.points) else None
        rows.append(Row(known, None, cells[4].strip() == "1",
                        (_number(cells[2], "sourceX"), -_number(cells[3], "sourceY")),
                        (_number(cells[0], "mapX"), _number(cells[1], "mapY")), None))  # fmt: skip
    return rows


READERS = {"geopackage": read_geopackage, "geojson": read_geojson, "csv": read_csv,
           "qgis_points": read_points_file}  # fmt: skip


def read_any(path: Path, cps: ControlPoints) -> tuple[str, list[Row]]:
    fmt = FORMATS.get(path.suffix.lower())
    if fmt is None:
        raise ControlPointError(f"formato desconhecido: {path.suffix} ({', '.join(FORMATS)})")
    return fmt, READERS[fmt](path, cps)


def reading_tolerance(fmt: str) -> float:
    """Metres a reference coordinate may drift on the way back without being a move: the
    GeoJSON's WGS 84 goes and comes back through pyproj; the other files keep the digits."""
    return 1e-3 if fmt == "geojson" else 1e-6
