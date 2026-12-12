"""EPIC-058 Lote 2: a local mirror (D1) and elevation in metres through it (D2).

Two synthetic 1° tiles like FathomDEM's (EPSG:4326, int32 centimetres, nodata -32768)
hold a known plane, z = 500 + 100·(lon + 49) + 50·(lat + 14) metres, so every value read
back can be checked exactly; one corner of each tile is nodata."""

import copy
import io
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import (
    ElevationReader,
    MirrorRefused,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.indexing import build_index
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.mirror_commands import (
    source_elevation_file,
    source_index_file,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from pyproj import Transformer
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
FATHOM = ROOT / "infra/sources/fathomdem/provider-capabilities.json"
WORK = "EPSG:32723"
STEP, SIZE, NODATA = 0.01, 100, -32768
AREA = (160000.0, 8475000.0, 190000.0, 8505000.0)  # UTM 23S, across both tiles at -48°


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


CAPS = _load(CONTRACT / "examples/provider-capabilities-elevacao.example.json")


def plane(lon: Any, lat: Any) -> Any:
    return 500 + 100 * (np.asarray(lon) + 49) + 50 * (np.asarray(lat) + 14)


def _tile(path: Path, west: float, north: float) -> None:
    centres = np.arange(SIZE) * STEP + STEP / 2
    lon, lat = np.meshgrid(west + centres, north - centres)
    stored = np.round(plane(lon, lat) * 100).astype(np.int32)  # centimetres
    stored[:3, :3] = NODATA
    profile = {"driver": "GTiff", "width": SIZE, "height": SIZE, "count": 1, "dtype": "int32"}
    profile |= {"crs": "EPSG:4326", "transform": from_origin(west, north, STEP, STEP)}
    with rasterio.open(path, "w", nodata=NODATA, **profile) as dst:
        dst.write(stored[None])


@pytest.fixture
def mirror(tmp_path: Path) -> Path:
    folder = tmp_path / "fathom"
    (folder / "sul").mkdir(parents=True)
    _tile(folder / "s14w048.tif", -48.0, -13.0)
    _tile(folder / "sul" / "s14w049.tif", -49.0, -13.0)
    (folder / "fathom.gpkg").write_bytes(b"not a tile")
    (folder / "quebrado.tif").write_bytes(b"not a tiff either")
    caps = tmp_path / "caps.json"
    caps.write_text(json.dumps(CAPS), encoding="utf-8")
    report, code = source_index_file(folder, caps, "mdt-1-arcsec")
    assert code == 3 and report["tiles"] == 2 and report["crs"] == "EPSG:4326"
    assert [p.split(":")[0] for p in report["problems"]] == ["quebrado.tif"]
    return folder / "dsgeorref-mirror.json"


def test_local_mirror_indexes_tiles_with_hashes_and_reads_elevation_in_metres(
    mirror: Path,
) -> None:
    """D1, D2: the index lists every readable GeoTIFF with relative path, bounds, size and
    SHA-256; elevation comes back in metres through the declared encoding, across tiles,
    in the working CRS, with coverage and provenance."""
    document = _load(mirror)
    jsonschema.validate(document, _load(CONTRACT / "local-mirror.schema.json"))
    assert [t["path"] for t in document["tiles"]] == ["s14w048.tif", "sul/s14w049.tif"]
    window = ElevationReader(mirror).window(AREA, WORK)
    east = np.linspace(AREA[0] + 100, AREA[2] - 100, 50)
    north = np.linspace(AREA[1] + 100, AREA[3] - 100, 50)
    lon, lat = Transformer.from_crs(WORK, "EPSG:4326", always_xy=True).transform(east, north)
    assert np.allclose(window.sample(east, north), plane(lon, lat), atol=0.01)
    assert window.coverage == 1.0
    provenance = window.provenance
    assert [t["tile_id"] for t in provenance["tiles"]] == ["s14w048", "s14w049"]
    assert provenance["license"] == "CC-BY-NC-SA-4.0" and provenance["attribution"]
    assert provenance["encoding"]["scale"] == 0.01 and provenance["crs"]["state"] == "reproject"
    assert provenance["mirror_sha256"] and provenance["rights"]["share_alike"] is True
    corner = Transformer.from_crs("EPSG:4326", WORK, always_xy=True).transform(-47.995, -13.005)
    assert np.isnan(window.sample(np.array([corner[0]]), np.array([corner[1]])))[0]


def test_a_mirror_tile_that_is_gone_or_changed_is_never_read(mirror: Path) -> None:
    folder = mirror.parent
    (folder / "s14w048.tif").write_bytes((folder / "s14w048.tif").read_bytes() + b"x")
    with pytest.raises(MirrorRefused) as changed:
        ElevationReader(mirror).window(AREA, WORK)
    assert changed.value.code == "tile_changed"
    (folder / "s14w048.tif").unlink()
    with pytest.raises(MirrorRefused) as gone:
        ElevationReader(mirror).window(AREA, WORK)
    assert gone.value.code == "tile_missing"


def test_a_mirror_without_rights_in_force_or_not_elevation_is_refused(
    mirror: Path, tmp_path: Path
) -> None:
    with pytest.raises(MirrorRefused) as expired:
        ElevationReader(mirror, today=date(2031, 1, 1))
    assert expired.value.code == "license_expired_blocked"
    document = _load(mirror)
    document["capabilities"]["asset_classes"][0] |= {"data_kind": "imagery", "encoding": None}
    imagery = tmp_path / "imagem.json"
    imagery.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(MirrorRefused) as kind:
        ElevationReader(imagery)
    assert kind.value.code == "not_elevation"
    unlicensed = copy.deepcopy(_load(mirror))
    unlicensed["capabilities"]["asset_classes"][0]["license"] = None
    caps = src.parse_capabilities(unlicensed["capabilities"])
    assert src.held(caps, "mdt-1-arcsec").state == "unlicensed_blocked"
    assert src.held(caps, "outra").state == "unclassified_blocked"


def test_an_area_outside_the_mirror_has_no_coverage(mirror: Path) -> None:
    with pytest.raises(MirrorRefused) as outside:
        ElevationReader(mirror).window((600000.0, 7000000.0, 610000.0, 7010000.0), WORK)
    assert outside.value.code == "no_coverage"
    partial = ElevationReader(mirror).window((270000.0, 8475000.0, 300000.0, 8505000.0), WORK)
    assert 0.0 < partial.coverage < 1.0  # east of -47° there is no tile
    with pytest.raises(ValueError, match="EPSG"):
        ElevationReader(mirror).window(AREA, "UTM 23S")


def test_ops_source_index_and_source_elevation(mirror: Path, tmp_path: Path) -> None:
    out = io.StringIO()
    code = cli.main(
        ["ops", "source-elevation", str(mirror), "--bbox", *map(str, AREA), "--crs", WORK],
        env={},
        out=out,
    )
    report = json.loads(out.getvalue())
    assert code == 0 and report["coverage"] == 1.0 and report["relief_p2_p98_m"] > 0
    assert report["provenance"]["tiles"][0]["tile_id"] == "s14w048"
    refused, refused_code = source_elevation_file(mirror, [600000, 7000000, 610000, 7010000], WORK)
    assert refused_code == 3 and refused["refused"] == "no_coverage"
    assert source_elevation_file(mirror, [1, 2, 0, 3], WORK)[1] == 1
    clean = tmp_path / "limpo"
    shutil.copytree(mirror.parent, clean)
    (clean / "quebrado.tif").unlink()
    out = io.StringIO()
    args = ["ops", "source-index", str(clean), "--capabilities", str(FATHOM)]
    args += ["--class", "fathomdem-1-arcsec", "--out", str(tmp_path / "indice.json")]
    assert cli.main(args, env={}, out=out) == 0 and json.loads(out.getvalue())["tiles"] == 2
    assert source_index_file(tmp_path / "nao-existe", FATHOM, "fathomdem-1-arcsec")[1] == 1


def test_mirror_and_fathomdem_documents_agree_with_their_schemas() -> None:
    caps_schema = _load(CONTRACT / "provider-capabilities.schema.json")
    fathom = _load(FATHOM)
    jsonschema.validate(fathom, caps_schema)
    dem = src.parse_capabilities(fathom).classes["fathomdem-1-arcsec"]
    assert dem.encoding is not None and dem.encoding.physical(81234) == pytest.approx(812.34)
    assert dem.rights is not None and dem.rights.commercial_use == "forbidden"
    example = _load(CONTRACT / "examples/local-mirror.example.json")
    jsonschema.validate(example, _load(CONTRACT / "local-mirror.schema.json"))
    assert len(src.parse_mirror(example).covering((-48.5, -13.5, -47.5, -13.2))) == 2


def _broken(change: Any) -> dict[str, Any]:
    document = copy.deepcopy(_load(CONTRACT / "examples/local-mirror.example.json"))
    change(document)
    return document


BROKEN = {
    "version": lambda d: d.update(schema_version="2.0.0"),
    "crs": lambda d: d.update(crs="WGS84"),
    "class": lambda d: d.update(class_id="outra-classe"),
    "no_tiles": lambda d: d.update(tiles=[]),
    "absolute_path": lambda d: d["tiles"][0].update(path="/etc/passwd"),
    "parent_path": lambda d: d["tiles"][0].update(path="../fora.tif"),
    "windows_path": lambda d: d["tiles"][0].update(path="tiles\\s14w048.tif"),
    "bounds": lambda d: d["tiles"][0].update(bounds=[-47.0, -14.0, -48.0, -13.0]),
    "sha": lambda d: d["tiles"][0].update(sha256="xyz"),
    "repeated": lambda d: d["tiles"].append(copy.deepcopy(d["tiles"][0])),
}
SCHEMA_BLIND = {"class", "bounds", "repeated"}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_mirror_index_fails_closed(case: str) -> None:
    document = _broken(BROKEN[case])
    with pytest.raises(src.SourceError):
        src.parse_mirror(document)
    if case not in SCHEMA_BLIND:
        schema = _load(CONTRACT / "local-mirror.schema.json")
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(document))


def test_an_index_needs_one_crs_and_a_known_class(tmp_path: Path) -> None:
    folder = tmp_path / "misto"
    folder.mkdir()
    _tile(folder / "a.tif", -48.0, -13.0)
    profile = {"driver": "GTiff", "width": 2, "height": 2, "count": 1, "dtype": "int32"}
    profile |= {"crs": "EPSG:32723", "transform": from_origin(200000, 8500000, 30, 30)}
    with rasterio.open(folder / "b.tif", "w", **profile) as dst:
        dst.write(np.zeros((1, 2, 2), np.int32))
    with pytest.raises(src.SourceError, match="mais de um CRS"):
        build_index(folder, CAPS, "mdt-1-arcsec")
    with pytest.raises(src.SourceError, match="não declarada"):
        build_index(folder, CAPS, "outra")


WINDOWS_WKT = (  # what rasterio reported for s14w048.tif on the Owner's PC (EPIC-058)
    'GEOGCS["WGS 84",DATUM["World Geodetic System 1984",SPHEROID["WGS 84",6378137,'
    '298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433,'
    'AUTHORITY["EPSG","9122"]],AXIS["Latitude",NORTH],AXIS["Longitude",EAST]]'
)


def test_the_index_names_epsg_with_pyproj_even_when_gdal_cannot(tmp_path: Path) -> None:
    """On Windows a PostGIS install can point GDAL at an old proj.db: rasterio then names
    no EPSG code. The index asks pyproj (never rasterio's `to_epsg`), whose own database
    names that very WKT as EPSG:4326."""
    from dsgeorref_geo.contexts.reference_discovery.adapters.crs import epsg_of

    assert epsg_of(WINDOWS_WKT) == "EPSG:4326" and epsg_of(None) is None
    assert epsg_of("isto não é WKT") is None
    folder = tmp_path / "fathom"
    folder.mkdir()
    _tile(folder / "s14w048.tif", -48.0, -13.0)
    document, problems = build_index(folder, CAPS, "mdt-1-arcsec")
    assert document["crs"] == "EPSG:4326" and problems == []


def test_an_index_with_nothing_usable_says_why(tmp_path: Path) -> None:
    folder = tmp_path / "quebrados"
    folder.mkdir()
    for name in ("a.tif", "b.tif", "c.tif", "d.tif"):
        (folder / name).write_bytes(b"not a tiff")
    with pytest.raises(src.SourceError, match=r"a\.tif: .*\(e mais 1\)"):
        build_index(folder, CAPS, "mdt-1-arcsec")
    with pytest.raises(src.SourceError, match=r"nenhum \.tif encontrado"):
        build_index(_empty(tmp_path), CAPS, "mdt-1-arcsec")


def _empty(tmp_path: Path) -> Path:
    folder = tmp_path / "vazia"
    folder.mkdir()
    return folder
