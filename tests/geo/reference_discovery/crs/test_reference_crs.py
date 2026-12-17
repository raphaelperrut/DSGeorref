"""EPIC-058 Lote 1: the CRS of a reference is used, reprojected or refused (REQ-CRS-005,
D6). A known CRS is reprojected on its own; only a CRS that cannot be trusted stops it."""

import math
import warnings
from pathlib import Path

import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.reference_discovery.adapters.crs import assess, assess_raster
from dsgeorref_geo.contexts.reference_discovery.domain.crs import PROBLEMS, STATES, accepted
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

WORK = "EPSG:32723"  # the AST-10 sheet
TILE = (-48.0, -14.0, -47.0, -13.0)  # a FathomDEM tile, s14w048
SHEET = (180000.0, 8450000.0, 260000.0, 8560000.0)  # the same area in UTM 23S
LOCAL_TM = "+proj=tmerc +lat_0=0 +lon_0=-47.3 +k=0.9996 +x_0=500000 +y_0=10000000 +ellps=GRS80"


def _raster(path: Path, crs: str | None) -> Path:
    profile = {
        "driver": "GTiff",
        "width": 4,
        "height": 4,
        "count": 1,
        "dtype": "int32",
        "transform": from_origin(-48.0, -13.0, 0.25, 0.25),
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path, "w", crs=crs, **profile) as dst:
            dst.write(np.zeros((1, 4, 4), np.int32))
    return path


def test_reference_crs_fail_closed_metadata_area_operation_roundtrip(tmp_path: Path) -> None:
    """REQ-CRS-005: a reference whose CRS is missing, ambiguous, contradicts what the
    provider declared, or does not fit where that CRS is valid is refused with the reason;
    a known CRS is reprojected with a named operation whose round trip stays under 1 cm."""
    same = assess("EPSG:32723", SHEET, WORK)
    assert (same.state, same.operation, same.problem) == ("same", None, None)

    tile = assess("EPSG:4326", TILE, WORK)
    assert tile.state == "reproject" and tile.usable and tile.source == "EPSG:4326"
    assert tile.operation is not None and "UTM zone 23S" in tile.operation
    assert tile.roundtrip_m is not None and tile.roundtrip_m < 0.01

    sirgas = assess("EPSG:4674", TILE, WORK)  # SIRGAS 2000: a datum step is named too
    assert sirgas.state == "reproject" and "SIRGAS 2000" in (sirgas.operation or "")
    neighbour = assess("EPSG:32722", (780000.0, 8450000.0, 820000.0, 8560000.0), WORK)
    assert neighbour.state == "reproject"

    refused = {
        "missing": assess(None, SHEET, WORK),
        "ambiguous": assess(LOCAL_TM, SHEET, WORK),
        "mismatch": assess("EPSG:4326", TILE, WORK, declared="EPSG:4674"),
        "implausible": assess("EPSG:4326", SHEET, WORK),  # UTM metres read as degrees
    }
    for problem, answer in refused.items():
        assert (answer.state, answer.problem) == ("crs_blocked", problem), problem
        assert not answer.usable and answer.reason
    assert assess("EPSG:32723", (5e6, 8450000.0, 5.1e6, 8560000.0), WORK).problem == "implausible"
    assert assess("EPSG:4326", (math.nan, -14.0, -47.0, -13.0), WORK).problem == "implausible"
    assert accepted("EPSG:4326", WORK, "op", 0.5, 0.01).problem == "roundtrip"
    assert accepted("EPSG:4326", WORK, "op", math.nan, 0.01).problem == "roundtrip"

    on_disk = assess_raster(_raster(tmp_path / "tile.tif", "EPSG:4326"), WORK)
    assert on_disk.state == "reproject" and on_disk.source == "EPSG:4326"
    bare = assess_raster(_raster(tmp_path / "scan.tif", None), WORK)
    assert bare.problem == "missing"
    assert set(tile.document()) == {
        "state",
        "reason",
        "source",
        "target",
        "problem",
        "operation",
        "roundtrip_m",
    }
    assert STATES == ("same", "reproject", "crs_blocked") and len(PROBLEMS) == 5


def test_the_working_crs_must_be_an_epsg_code() -> None:
    with pytest.raises(ValueError, match="EPSG"):
        assess("EPSG:4326", TILE, "WGS84")


def test_a_landsat_scene_in_its_northern_utm_zone_south_of_the_equator_is_accepted() -> None:
    """EPIC-059 Lote 5a: the USGS publishes every Landsat scene in the northern UTM zone, with
    negative northings in the south; the same scene there is still where its zone is valid.
    A northern zone read far outside both of its halves stays implausible."""
    south = (250000.0, -1800000.0, 370000.0, -1680000.0)  # ~16 S, 47-48 W, zone 23N
    answer = assess("EPSG:32623", south, "EPSG:32723")
    assert answer.usable and answer.source == "EPSG:32623"
    assert assess("EPSG:32623", (5e6, -1.8e6, 5.1e6, -1.7e6), "EPSG:32723").problem == (
        "implausible"
    )
    assert assess("EPSG:32723", south, "EPSG:32723").problem == "implausible"  # south only
