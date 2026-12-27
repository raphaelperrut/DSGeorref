"""Axis order and precision at the boundaries (EPIC-093 Lote 2, ADR-072 D2 and D3, ADR-041,
REQ-CRS-002 and REQ-CRS-003).

The code is read as it is: every pyproj transformation the product builds names its axis
order (`always_xy=True`, x first: easting or longitude), float32 only touches pixel
coordinates at the OpenCV boundary, the transformation adapters never round, and every
spatial tolerance of an official profile says its unit (by the suffix of its name, or in
the table below)."""

import ast
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import rasterio.warp
from dsgeorref_geo.contexts.georeferencing.adapters.output import crs as output_crs
from dsgeorref_geo.contexts.reference_discovery.adapters import regions
from dsgeorref_geo.contexts.reference_discovery.domain.crs.selection import NEVER
from pyproj import CRS, Transformer

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "src"
BUILDERS = {"from_crs", "from_proj", "from_pipeline", "from_user_input", "TransformerGroup"}
# float32 is allowed only where the numbers are pixels (OpenCV takes float32 point arrays and
# remap grids; at 10 000 px a float32 is exact to 0.001 px), or descriptors and pixel values
PIXEL_FLOAT32 = {
    "geometric_quality/adapters/corpus/alternative_bridge.py",  # remap grid, pixels
    "geometric_quality/adapters/corpus/lot_neighbours.py",  # raster sample type; pixel distances
    "reference_discovery/adapters/thumbnails.py",  # keypoints of thumbnails, pixels
    "reference_discovery/adapters/backdrop.py",  # brightness of a picture; places in float64
    "georeferencing/domain/homography/runner.py",  # docstring: the image as float32
    "georeferencing/adapters/output/cog.py",  # raster sample type
    "georeferencing/adapters/output/rendering.py",  # remap grid, pixels; raster sample type
    "georeferencing/adapters/masking/previewing.py",  # preview colours
    "georeferencing/adapters/vision/guided.py",  # descriptor distances
    "georeferencing/adapters/vision/matching.py",  # descriptor distances
    "georeferencing/adapters/vision/estimation.py",  # pixel points given to OpenCV
    "georeferencing/adapters/vision/features.py",  # RootSIFT descriptors
    "relative_mosaic/adapters/aligning.py",  # SIFT points and descriptors, work pixels
    "relative_mosaic/adapters/materializing.py",  # remap grids and seam weights, pixels
    "reference_discovery/adapters/triage.py",  # SIFT points and descriptors; metres in float64
}
TRANSFORM_ADAPTERS = (
    "reference_discovery/adapters/crs.py",
    "reference_discovery/adapters/regions.py",
    "reference_discovery/adapters/crs_selection.py",
    "georeferencing/adapters/control_points.py",
    "georeferencing/adapters/output/crs.py",
)
PROFILES = (
    "infra/quality-profiles/official/profiles/*.json",
    "infra/ortho-profiles/*.json",
    "infra/crs-profiles/*.json",
    "infra/discovery-profiles/*.json",
    "infra/cameras/*.json",
    "infra/mosaic-profiles/*.json",
    "infra/triage-profiles/*.json",
    "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples/"
    "matching-profile*.json",
)
SPATIAL = re.compile(
    r"threshold|toleran|margin|spacing|radius|buffer|error|residual|shift|distance|"
    r"divergence|gsd|resolution|growth|reprojection|rmse|erode"
)
UNIT = re.compile(r"_(m|px|deg|ppm|ratio|years|mm|km)$")
# the spatial tolerances whose unit is not in their name: (space, unit)
DECLARED = {
    "gcp_selection/max_residual_factor": ("pixel", "multiple of the median residual"),
    "gcp_selection/min_spacing": ("pixel", "fraction of the target image diagonal"),
    "steps/aoi_growth": ("geographic", "multiple of the area"),
    "threshold": ("none", "score of the provisional components, 0 to 1"),
    "weights/resolution": ("none", "ranking weight, 0 to 1"),
}
GEO = SRC / "geo/dsgeorref_geo/contexts"


def _python() -> list[Path]:
    return sorted(p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts)


def _name(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _always_xy(call: ast.Call) -> bool:
    return any(k.arg == "always_xy" and isinstance(k.value, ast.Constant) and k.value.value is True
               for k in call.keywords)  # fmt: skip


def _transformations() -> list[tuple[str, int, bool]]:
    found = []
    for path in _python():
        text = path.read_text(encoding="utf-8")
        if "pyproj" not in text and "Transformer" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call) and _name(node) in BUILDERS:
                owner = node.func.value if isinstance(node.func, ast.Attribute) else None
                if _name(node) == "from_user_input" and getattr(owner, "id", "") != "Transformer":
                    continue  # CRS.from_user_input names a CRS, it transforms nothing
                found.append((str(path.relative_to(ROOT)), node.lineno, _always_xy(node)))
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "transform"
                and (getattr(node.value, "id", "") == "pyproj")
            ):
                found.append((str(path.relative_to(ROOT)), node.lineno, False))  # old API
    return found


def test_explicit_axis_order_and_adapter_normalization() -> None:
    """REQ-CRS-002 canonical test: every coordinate outside a closed space has an explicit
    CRS and axis convention, and the adapters normalize the axis order at the boundaries."""
    built = _transformations()
    assert len(built) >= 15, built  # the product does transform: the scan sees it
    assert [b for b in built if not b[2]] == []  # always_xy everywhere, no pyproj.transform
    lon, lat = -46.25, -15.75  # the AST-10 area
    # EPSG:4326 and EPSG:4674 put the latitude first by authority; the boundary is x first
    for geographic in ("EPSG:4326", "EPSG:4674"):
        assert CRS.from_user_input(geographic).axis_info[0].direction == "north"
        authority = Transformer.from_crs(geographic, "EPSG:31983")  # authority order, lat first
        expected = authority.transform(lat, lon)
        assert np.allclose(regions._transformer(geographic, "EPSG:31983").transform(lon, lat),
                           expected, atol=1e-6)  # fmt: skip
    # rasterio speaks the same x-first convention (GDAL's traditional GIS order)
    xs, ys = rasterio.warp.transform("EPSG:4674", "EPSG:31983", [lon], [lat])
    assert np.allclose([xs[0], ys[0]], expected, atol=1e-6)
    # the delivery transform goes and comes back in x-first order
    delivery = output_crs.transforms("EPSG:31983", "EPSG:4674")
    x, y = delivery.to_delivery(np.array([expected[0]]), np.array([expected[1]]))
    assert np.allclose([x[0], y[0]], [lon, lat], atol=1e-9)
    east, north = delivery.to_technical(x, y)
    assert np.allclose([east[0], north[0]], expected, atol=1e-6)
    # a metric unit is no reason to work in Web Mercator
    assert "EPSG:3857" in NEVER


def _numeric(node: Any, path: list[str], out: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            _numeric(value, [*path, key], out)
    elif isinstance(node, list):
        for value in node:
            _numeric(value, path, out)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        names = path[-2:]
        if any(SPATIAL.search(n) for n in names) and not any(UNIT.search(n) for n in names):
            out.add("/".join(names))


def _unsuffixed() -> set[str]:
    found: set[str] = set()
    for pattern in PROFILES:
        for path in sorted(ROOT.glob(pattern)):
            _numeric(json.loads(path.read_text(encoding="utf-8")), [], found)
    return found


def test_units_precision_tolerance_and_no_premature_rounding() -> None:
    """REQ-CRS-003 canonical test: double precision for map coordinates, every tolerance of
    an official profile declares its space and unit (the profile carries the version), and
    the transformation adapters never round."""
    # tolerances: the unit in the name, or declared here with its space
    unsuffixed = _unsuffixed()
    assert unsuffixed <= set(DECLARED), sorted(unsuffixed - set(DECLARED))
    # float32 only in pixel space
    float32 = {str(p.relative_to(GEO)) for p in GEO.rglob("*.py") if "float32" in p.read_text()}
    assert float32 <= PIXEL_FLOAT32, sorted(float32 - PIXEL_FLOAT32)
    # why: a SIRGAS 2000 / UTM northing in float32 is off by up to half a metre
    northing = 8_257_123.456
    assert abs(float(np.float32(northing)) - northing) > 0.01
    x, y = regions._transformer("EPSG:4674", "EPSG:31983").transform(-46.25, -15.75)
    assert isinstance(x, float) and isinstance(y, float)  # float64 out of the boundary
    back = regions._transformer("EPSG:31983", "EPSG:4674").transform(x, y)
    assert np.allclose(back, (-46.25, -15.75), atol=1e-11)  # no rounding on the way
    # the transformation adapters compute and never round; rounding is for documents
    for name in TRANSFORM_ADAPTERS:
        tree = ast.parse((GEO / name).read_text(encoding="utf-8"))
        rounds = [
            n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and _name(n) == "round"
        ]
        assert rounds == [], (name, rounds)


def test_req_native_002() -> None:
    """REQ-NATIVE-002 canonical test (ADR-041): typed pyproj governs CRSs and operations.
    No other projection library and no hand-made projection formula: CRSs are pyproj CRS
    objects named by EPSG, and a reprojection carries the pyproj operation it will use."""
    from dsgeorref_geo.contexts.reference_discovery.adapters.crs import assess

    for path in _python():
        text = path.read_text(encoding="utf-8")
        assert "osgeo" not in text and "import pyproj4" not in text, path
        assert "32700 if" not in text and "32600 +" not in text, path  # hand-made UTM zones
    found = assess("EPSG:4674", (-46.5, -16.0, -46.0, -15.5), "EPSG:31983")
    assert found.state == "reproject" and found.source == "EPSG:4674"
    assert found.operation and "UTM zone 23S" in found.operation  # pyproj's own operation
    assert found.roundtrip_m is not None and found.roundtrip_m < 0.01
