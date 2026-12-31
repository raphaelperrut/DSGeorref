"""EPIC-037 Lote 2: the collection of the lots as a GeoPackage."""

import sqlite3
import struct

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import collection_map


def _square(x, y, side):
    return [[x, y], [x + side, y], [x + side, y + side], [x, y + side]]


def test_a_hole_goes_with_its_piece_and_an_island_in_it_is_a_piece() -> None:
    rings = [_square(1, 1, 4), _square(0, 0, 10), _square(2, 2, 1), _square(20, 0, 5)]
    found = collection_map.polygons(rings)
    assert [[ring[0] for ring in rings] for rings in found] == [
        [(0.0, 0.0), (1.0, 1.0)], [(2.0, 2.0)], [(20.0, 0.0)],
    ]  # fmt: skip
    assert all(ring[0] == ring[-1] for rings in found for ring in rings)


def test_the_file_has_the_lots_and_the_photos_in_sirgas_2000(tmp_path) -> None:
    lot = dict.fromkeys((n for n, _ in collection_map.LOTS), None) | {
        "projeto": "Campo Grande", "lote": "Lote 1", "georreferenciadas": 1,
        "outline": [_square(0, 0, 10), _square(1, 1, 4), _square(20, 0, 5)],
        "photos": [dict.fromkeys((n for n, _ in collection_map.PHOTOS), None)
                   | {"foto": "a", "situacao": "pronta", "erro_m": 12.5,
                      "outline": _square(-50, -17, 1)}],
    }  # fmt: skip
    path = tmp_path / "lista.gpkg"
    collection_map.write(path, [lot, lot | {"lote": "sem lugar", "outline": [], "photos": []}])
    db = sqlite3.connect(path)
    ((name, geom),) = db.execute("SELECT lote, geom FROM lotes").fetchall()
    assert name == "Lote 1" and geom[:2] == b"GP"
    assert struct.unpack("<i", geom[4:8]) == (4674,)
    assert struct.unpack("<4d", geom[8:40]) == (0, 25, 0, 10)
    assert struct.unpack("<BII", geom[40:49]) == (1, 6, 2)  # two pieces, the first with a hole
    assert struct.unpack("<BII", geom[49:58]) == (1, 3, 2)
    assert db.execute("SELECT foto, erro_m, ortorretificada FROM fotos").fetchall() == [
        ("a", 12.5, None)
    ]
    kinds = db.execute("SELECT table_name, geometry_type_name FROM gpkg_geometry_columns")
    assert dict(kinds) == {"lotes": "MULTIPOLYGON", "fotos": "POLYGON"}
