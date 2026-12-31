"""A small GeoPackage 1.3 writer (EPIC-054 Lote 3, D6) on the standard library's SQLite:
polygon, multipolygon, line and point layers in one CRS, with text, integer and real attributes,
and a QGIS style per layer (table `layer_styles`) that colours features by one attribute. No GDAL in
the product: the file is written by the rules of the OGC standard (12-128r18). Points and
`read_points` (EPIC-063 Lote 2): the GCPs go out and come back from QGIS."""

import re
import sqlite3
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

import pyproj

Point = tuple[float, float]
APPLICATION_ID, USER_VERSION = 0x47504B47, 10300
NAME = re.compile(r"^[a-z_][a-z0-9_]*$")  # layer and field names: never from outside
TYPES = {str: "TEXT", int: "INTEGER", float: "REAL", bool: "BOOLEAN"}
OUTLINE = '<prop k="outline_color" v="40,40,40,255"/><prop k="style" v="solid"/>'
WIDTH = '<prop k="line_width" v="0.6"/>'


class Area(tuple[Point, ...]):
    """Polygons of one feature, each with its holes after it. As a tuple, all of their points,
    which is what the box of a layer asks for."""

    polygons: tuple[tuple[tuple[Point, ...], ...], ...]

    def __new__(cls, polygons: tuple[tuple[tuple[Point, ...], ...], ...]) -> "Area":
        made = super().__new__(cls, (p for rings in polygons for ring in rings for p in ring))
        made.polygons = polygons
        return made


@dataclass(frozen=True)
class Layer:
    name: str
    kind: str  # POLYGON, MULTIPOLYGON (of `Area`), LINESTRING or POINT
    fields: tuple[tuple[str, type], ...]
    features: tuple[tuple[tuple[Point, ...], Mapping[str, object]], ...]
    style: tuple[str, Mapping[str, str]] | None = None  # attribute, colour by value


def _polygon(rings: Sequence[Sequence[Point]]) -> bytes:
    drawn = (struct.pack("<I", len(r)) + b"".join(struct.pack("<2d", *p) for p in r) for r in rings)
    return struct.pack("<BII", 1, 3, len(rings)) + b"".join(drawn)


def _blob(srs_id: int, kind: str, points: Sequence[Point]) -> bytes:
    if kind == "POINT":  # no envelope (flags 0b001: little endian)
        return b"GP" + bytes((0, 0b001)) + struct.pack("<iBI2d", srs_id, 1, 1, *points[0])
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    envelope = (min(xs), max(xs), min(ys), max(ys))
    header = b"GP" + bytes((0, 0b011)) + struct.pack("<i4d", srs_id, *envelope)
    if isinstance(points, Area):
        parts = b"".join(_polygon(rings) for rings in points.polygons)
        return header + struct.pack("<BII", 1, 6, len(points.polygons)) + parts
    coords = b"".join(struct.pack("<2d", *p) for p in points)
    if kind == "POLYGON":
        return header + struct.pack("<BIII", 1, 3, 1, len(points)) + coords
    return header + struct.pack("<BII", 1, 2, len(points)) + coords


def _base(db: sqlite3.Connection, srs_id: int) -> None:
    db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    db.execute(f"PRAGMA user_version = {USER_VERSION}")
    db.executescript(
        """
        CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
          organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
          definition TEXT NOT NULL, description TEXT);
        CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL,
          identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL
          DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE,
          max_x DOUBLE, max_y DOUBLE, srs_id INTEGER);
        CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
          geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL,
          m TINYINT NOT NULL, PRIMARY KEY (table_name, column_name));
        CREATE TABLE layer_styles (id INTEGER PRIMARY KEY AUTOINCREMENT, f_table_catalog TEXT,
          f_table_schema TEXT, f_table_name TEXT, f_geometry_column TEXT, styleName TEXT,
          styleQML TEXT, styleSLD TEXT, useAsDefault BOOLEAN, description TEXT, owner TEXT,
          ui TEXT, update_time DATETIME DEFAULT CURRENT_TIMESTAMP);
        """
    )
    wgs84 = pyproj.CRS.from_epsg(4326).to_wkt("WKT1_GDAL")
    crs = pyproj.CRS.from_epsg(srs_id)
    rows = [
        ("Undefined cartesian SRS", -1, "NONE", -1, "undefined"),
        ("Undefined geographic SRS", 0, "NONE", 0, "undefined"),
        ("WGS 84 geodetic", 4326, "EPSG", 4326, wgs84),
    ]
    if srs_id != 4326:
        rows.append((crs.name, srs_id, "EPSG", srs_id, crs.to_wkt("WKT1_GDAL")))
    db.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, NULL)", rows)


SYMBOLS = {  # kind: symbol type, symbol layer, colour key, extra properties
    "POLYGON": ("fill", "SimpleFill", "color", OUTLINE),
    "LINESTRING": ("line", "SimpleLine", "line_color", WIDTH),
    "POINT": ("marker", "SimpleMarker", "color", '<prop k="size" v="3"/>' + OUTLINE),
}


def _qml(attribute: str, colours: Mapping[str, str], kind: str) -> str:
    symbol, layer, key, extra = SYMBOLS[kind]
    categories, symbols = [], []
    for i, (value, colour) in enumerate(sorted(colours.items())):
        rgb = ",".join(str(int(colour[k : k + 2], 16)) for k in (1, 3, 5))
        named = f'"{escape(value)}"'
        categories.append(f'<category render="true" symbol="{i}" value={named} label={named}/>')
        symbols.append(
            f'<symbol type="{symbol}" name="{i}" alpha="0.45"><layer class="{layer}">'
            f'<prop k="{key}" v="{rgb},255"/>{extra}</layer></symbol>'
        )
    return (
        '<!DOCTYPE qgis><qgis version="3.28"><renderer-v2 type="categorizedSymbol" '
        f'attr="{escape(attribute)}"><categories>{"".join(categories)}</categories>'
        f"<symbols>{''.join(symbols)}</symbols></renderer-v2></qgis>"
    )


def _layer(db: sqlite3.Connection, srs_id: int, layer: Layer) -> None:
    if not all(NAME.match(n) for n in (layer.name, *(f for f, _ in layer.fields))):
        raise ValueError(f"nome de camada ou campo inválido: {layer.name}")
    columns = "".join(f', "{n}" {TYPES[t]}' for n, t in layer.fields)
    db.execute(
        f'CREATE TABLE "{layer.name}" '
        f"(fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {layer.kind}{columns})"
    )
    names = [n for n, _ in layer.fields]
    marks = ", ".join("?" for _ in range(len(names) + 1))
    quoted = ", ".join(f'"{n}"' for n in names)
    insert = f'INSERT INTO "{layer.name}" (geom, {quoted}) VALUES ({marks})'  # nosec B608
    for points, values in layer.features:  # the names above passed NAME; values are bound
        db.execute(insert, [_blob(srs_id, layer.kind, points), *(values[n] for n in names)])
    _register(db, srs_id, layer)


def _register(db: sqlite3.Connection, srs_id: int, layer: Layer) -> None:
    every = [p for points, _ in layer.features for p in points] or [(0.0, 0.0)]
    xs, ys = [p[0] for p in every], [p[1] for p in every]
    box = (min(xs), min(ys), max(xs), max(ys))
    db.execute(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x,"
        " max_y, srs_id) VALUES (?, 'features', ?, ?, ?, ?, ?, ?)",
        (layer.name, layer.name, *box, srs_id),
    )
    db.execute(
        "INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)",
        (layer.name, layer.kind, srs_id),
    )
    if layer.style is not None:
        qml = _qml(layer.style[0], layer.style[1], layer.kind)
        # QGIS finds a layer's default style by catalog and schema too, both '' in a
        # GeoPackage: left NULL, the style is stored but never applied (EPIC-057 Lote 4b)
        db.execute(
            "INSERT INTO layer_styles (f_table_catalog, f_table_schema, f_table_name,"
            " f_geometry_column, styleName, styleQML, useAsDefault)"
            " VALUES ('', '', ?, 'geom', ?, ?, 1)",
            (layer.name, layer.name, qml),
        )


def _point(blob: bytes) -> Point:
    """The point of a GeoPackage geometry blob (any envelope, either byte order)."""
    if blob[:2] != b"GP":
        raise ValueError("geometria fora do padrão GeoPackage")
    flags = blob[3]
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 0b111]
    wkb = blob[8 + envelope :]
    order = "<" if wkb[0] == 1 else ">"
    kind = struct.unpack(order + "I", wkb[1:5])[0]
    if kind % 1000 != 1:
        raise ValueError("a geometria não é um ponto")
    x, y = struct.unpack(order + "2d", wkb[5:21])
    return float(x), float(y)


def read_points(path: Path, layer: str) -> tuple[int, list[tuple[Point, dict[str, object]]]]:
    """The EPSG code and the features (point, attributes) of a point layer, as QGIS may have
    left it after an edit."""
    if not NAME.match(layer):
        raise ValueError(f"camada inválida: {layer}")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        found = db.execute("SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ?",
                           (layer,)).fetchone()  # fmt: skip
        if found is None:
            raise ValueError(f"camada {layer} ausente")
        cursor = db.execute(f'SELECT * FROM "{layer}" ORDER BY fid')  # nosec B608 - NAME above
        names = [d[0] for d in cursor.description]
        rows = [dict(zip(names, row, strict=True)) for row in cursor]
    finally:
        db.close()
    features = [(_point(r.pop("geom")), {k: v for k, v in r.items() if k != "fid"})
                for r in rows]  # fmt: skip
    return int(found[0]), features


def write_geopackage(path: Path, srs_id: int, layers: Sequence[Layer]) -> None:
    """A new file (never over one), every layer in the CRS EPSG:`srs_id`."""
    if path.exists():
        raise FileExistsError(path)
    db = sqlite3.connect(path)
    try:
        _base(db, srs_id)
        for layer in layers:
            _layer(db, srs_id, layer)
        db.commit()
    finally:
        db.close()
