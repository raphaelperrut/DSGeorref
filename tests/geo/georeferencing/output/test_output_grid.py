"""EPIC-044 Lote 1: OutputProfile and the output grids (REQ-OUT-001, REQ-RAS-002). The
output resolution is measured on the photo itself, the grids are explicit, aligned and
cover the whole photo, and nothing moves by half a pixel."""

import copy
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.output.commands import output_grid_file
from dsgeorref_geo.contexts.georeferencing.adapters.output.crs import transforms
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from dsgeorref_geo.contexts.georeferencing.domain.output.resolution import lattice

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
GEO = ROOT / "contracts/contexts/georeferencing/geo"
CONTRACT = GEO / "saida-cog"
CANDIDATE = GEO / "correspondencias-e-homografia/examples/homography-candidate.example.json"
Doc = dict[str, Any]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _schema(name: str) -> Doc:
    schema = _json(CONTRACT / f"{name}.schema.json")
    jsonschema.Draft202012Validator.check_schema(schema)
    return schema


PROFILE_DOC = _json(CONTRACT / "examples/output-profile.example.json")
PROFILE = out.parse_output_profile(PROFILE_DOC)
CRS = transforms("EPSG:32723", "EPSG:4674")


def candidate(rows: list[list[float]], size: tuple[int, int]) -> hg.HomographyCandidate:
    document = _json(CANDIDATE)
    document["homography"] = rows
    document["target"].update(width=size[0], height=size[1])
    return hg.parse_candidate(document)


def grid_of(rows: list[list[float]], size: tuple[int, int], **capture: float) -> Doc:
    found = candidate(rows, size)
    metadata = None
    if capture:
        names = ("scale_denominator", "scan_dpi", "focal_length_mm", "flying_height_m")
        fields = dict.fromkeys((*names, "camera", "notes"))
        metadata = out.parse_capture({"schema_version": "1.0.0", **fields, **capture})
    document = out.output_grid(found, "a" * 64, PROFILE, metadata, CRS)
    jsonschema.validate(document, _schema("output-grid"))
    return document


ALIGNED = [[2.0, 0.0, 500000.0], [0.0, -2.0, 8500000.0], [0.0, 0.0, 1.0]]
OBLIQUE = [[2.0, 0.1, 500000.0], [0.05, -2.0, 8500000.0], [4e-5, 2e-5, 1.0]]


def test_native_resolution_policy_resampling_ratio() -> None:
    """REQ-OUT-001 canonical test: the output keeps the photo's own resolution."""
    for name in ("output-profile", "capture-metadata"):
        jsonschema.validate(_json(CONTRACT / f"examples/{name}.example.json"), _schema(name))
    # A vertical photo at 2 m: the output pixel is 2 m, nothing reduced or invented.
    aligned = grid_of(ALIGNED, (1000, 800))["resolution"]
    assert aligned["pixel_size_m"] == 2.0
    assert aligned["reduction_ratio_max"] == aligned["upsampling_ratio_max"] == 1.0
    # The same photo scanned again at twice the DPI: the output follows, at 1 m.
    finer = [[1.0, 0.0, 500000.0], [0.0, -1.0, 8500000.0], [0.0, 0.0, 1.0]]
    assert grid_of(finer, (2000, 1600))["resolution"]["pixel_size_m"] == 1.0
    # An oblique photo: the GSD varies; the median is taken and the ratios reported.
    oblique = grid_of(OBLIQUE, (1000, 800))["resolution"]
    gsd = oblique["measured_gsd_m"]
    assert gsd["min"] < gsd["median"] < gsd["max"]
    assert oblique["pixel_size_m"] == pytest.approx(gsd["median"], abs=0.005)
    assert oblique["reduction_ratio_max"] > 1 and oblique["upsampling_ratio_max"] > 1
    # Beyond the profile's limits it is refused, never silently resampled.
    tight = copy.deepcopy(PROFILE_DOC)
    tight["resolution"]["max_reduction_ratio"] = 1.01
    with pytest.raises(out.OutputRefused, match="reduziria"):
        out.measure(
            candidate(OBLIQUE, (1000, 800)).homography,
            (1000, 800),
            out.parse_output_profile(tight).resolution,
        )
    # The capture metadata predicts the GSD (1:60.000 at 600 dpi = 2.54 m) and only warns.
    close = grid_of(ALIGNED, (1000, 800), scale_denominator=60000, scan_dpi=600)["resolution"]
    assert close["expected_gsd_m"] == pytest.approx(2.54) and close["warnings"] == []
    assert close["pixel_size_m"] == 2.0  # measured, never replaced by the expectation
    far = grid_of(finer, (2000, 1600), scale_denominator=60000, scan_dpi=600)["resolution"]
    assert far["expected_divergence"] > 0.25 and "diverge" in far["warnings"][0]
    by_height = grid_of(
        ALIGNED, (1000, 800), flying_height_m=9144, focal_length_mm=152.4, scan_dpi=600
    )
    assert by_height["resolution"]["expected_gsd_m"] == pytest.approx(2.54)


def test_output_grid_extent_alignment_pixel_anchor_and_no_half_pixel_shift() -> None:
    """REQ-RAS-002 canonical test."""
    document = grid_of(ALIGNED, (1000, 800))
    technical = document["technical"]
    # Already aligned: the grid is exactly the photo, corner on corner.
    assert technical["geotransform"] == [500000.0, 2.0, 0.0, 8500000.0, 0.0, -2.0]
    assert (technical["width"], technical["height"]) == (1000, 800)
    assert technical["pixel_anchor"] == "area"
    grid = out.Grid("EPSG:32723", 500000.0, 8500000.0, 2.0, 2.0, 1000, 800)
    homography = candidate(ALIGNED, (1000, 800)).homography
    columns, rows = np.array([0, 10, 999]), np.array([0, 20, 799])
    x, y = out.source_positions(grid, homography, columns, rows)
    np.testing.assert_allclose(x, columns + 0.5)  # centres on centres: no half pixel
    np.testing.assert_allclose(y, rows + 0.5)
    # Not aligned: snapped outward to multiples of the pixel, still holding the whole photo.
    shifted = [[2.0, 0.0, 500001.3], [0.0, -2.0, 8499999.1], [0.0, 0.0, 1.0]]
    moved = grid_of(shifted, (1000, 800))["technical"]
    x0, _, _, y0, _, _ = moved["geotransform"]
    assert (x0, y0) == (500000.0, 8500000.0) and (moved["width"], moved["height"]) == (1001, 801)
    _covers(moved, candidate(shifted, (1000, 800)).homography, (1000, 800))
    # The oblique photo: the whole footprint, margins included, in both grids.
    found = candidate(OBLIQUE, (1000, 800))
    oblique = grid_of(OBLIQUE, (1000, 800))
    _covers(oblique["technical"], found.homography, (1000, 800))
    _covers(oblique["delivery"], found.homography, (1000, 800), CRS.to_delivery)


def _covers(grid: Doc, homography: hg.Homography, size: tuple[int, int], to=None) -> None:
    x0, px, _, y0, _, ny = grid["geotransform"]
    assert abs(x0 / px - round(x0 / px)) < 1e-6 and abs(y0 / ny - round(y0 / ny)) < 1e-6
    xs, ys = out.to_map(homography, *out.boundary(size, 256))
    if to is not None:
        xs, ys = to(xs, ys)
    assert xs.min() >= x0 and xs.max() <= x0 + grid["width"] * px
    assert ys.max() <= y0 and ys.min() >= y0 + grid["height"] * ny


def test_the_delivery_grid_keeps_the_ground_resolution_in_degrees() -> None:
    document = grid_of(ALIGNED, (1000, 800))
    delivery = document["delivery"]
    assert delivery["crs"] == "EPSG:4674" and delivery["axis_order"] == "longitude_latitude"
    dlon, dlat = delivery["pixel_size"]
    lon, lat = (float(v[0]) for v in CRS.to_delivery(np.array([501000.0]), np.array([8499200.0])))
    east, north = CRS.to_technical(
        np.array([lon, lon + dlon, lon]), np.array([lat, lat, lat + dlat])
    )
    assert np.hypot(east[1] - east[0], north[1] - north[0]) == pytest.approx(2.0, rel=1e-3)
    assert np.hypot(east[2] - east[0], north[2] - north[0]) == pytest.approx(2.0, rel=1e-3)
    # Rendered straight from the photo: a delivery pixel centre goes to UTM, then to the
    # photo, through the homography, with no intermediate raster.
    x0, _, _, y0, _, _ = delivery["geotransform"]
    full = out.Grid("EPSG:4674", x0, y0, dlon, dlat, delivery["width"], delivery["height"])
    homography = candidate(ALIGNED, (1000, 800)).homography
    centre = np.array([delivery["width"] // 2]), np.array([delivery["height"] // 2])
    x, y = out.source_positions(full, homography, *centre, CRS.to_technical)
    assert out.inside(x, y, (1000, 800)).all()
    corner = np.array([0]), np.array([0])
    assert not out.inside(
        *out.source_positions(full, homography, *corner, CRS.to_technical), (1000, 800), 0.0
    ).any()


def test_refusals_and_unusable_profiles(tmp_path: Path) -> None:
    beyond = [[2.0, 0.0, 500000.0], [0.0, -2.0, 8500000.0], [-2e-3, 0.0, 1.0]]  # w < 0 at x > 500
    with pytest.raises(out.OutputRefused, match="horizonte"):
        grid_of(beyond, (1000, 800))
    for change in (
        lambda d: d["cog"].update(compression="JPEG"),  # JPEG needs its quality
        lambda d: d["cog"].update(jpeg_quality=80),  # quality only with JPEG
        lambda d: d["masks"].update(nodata="0"),  # no nodata value
        lambda d: d["grid"].update(extent="reference"),  # never clipped
        lambda d: d["grid"].update(delivery_crs="EPSG:3857"),
        lambda d: d["cog"].update(block_px=500),
        lambda d: d["resolution"].pop("pixel_quantum_m"),
    ):
        bad = copy.deepcopy(PROFILE_DOC)
        change(bad)
        with pytest.raises(hg.GeoreferencingError):
            out.parse_output_profile(bad)
    jpeg = copy.deepcopy(PROFILE_DOC)
    jpeg["cog"].update(compression="JPEG", jpeg_quality=85)
    assert out.parse_output_profile(jpeg).cog.jpeg_quality == 85
    jsonschema.validate(jpeg, _schema("output-profile"))
    with pytest.raises(hg.GeoreferencingError):
        out.parse_capture(
            {**_json(CONTRACT / "examples/capture-metadata.example.json"), "scan_dpi": -600}
        )


def test_the_cli_and_the_example(tmp_path: Path) -> None:
    profile = CONTRACT / "examples/output-profile.example.json"
    capture = CONTRACT / "examples/capture-metadata.example.json"
    report, code = output_grid_file(CANDIDATE, profile, capture)
    assert code == 0 and report == _json(CONTRACT / "examples/output-grid.example.json")
    stdout, err = io.StringIO(), io.StringIO()
    argv = ["ops", "output-grid", str(CANDIDATE), "--output-profile", str(profile)]
    assert main.main(argv, {"DSGEOREF_LANGUAGE": "pt-BR"}, stdout, err) == 0
    assert json.loads(stdout.getvalue())["resolution"]["expected_gsd_m"] is None
    failed = GEO / "correspondencias-e-homografia/examples/homography-candidate-failed.example.json"
    assert output_grid_file(failed, profile)[1] == 3
    assert output_grid_file(tmp_path / "nada.json", profile)[1] == 1


def test_resolution_native_information_jacobian_limits_and_no_false_superresolution() -> None:
    """REQ-RAS-003 canonical test (EPIC-097): the output pixel comes from the photo's own
    Jacobian, never from a finer wish; the reduction and the upsampling it implies are
    measured everywhere on the photo and declared; beyond the profile's limits the output is
    refused, so no detail is invented and none is thrown away silently."""
    oblique = candidate(OBLIQUE, (1000, 800))
    measured = out.measure(oblique.homography, (1000, 800), PROFILE.resolution)
    x, y = lattice((1000, 800), PROFILE.resolution.samples_per_side)
    gsd = out.local_gsd(oblique.homography, x, y)
    # the declared ratios are exactly what the Jacobian gives on the lattice
    assert measured.reduction_max == pytest.approx(float(np.max(measured.pixel_m / gsd)))
    assert measured.upsampling_max == pytest.approx(float(np.max(gsd / measured.pixel_m)))
    assert measured.gsd_min <= measured.pixel_m <= measured.gsd_max
    # no false super-resolution: metadata promising a finer scan never makes the pixel finer
    promised = grid_of(OBLIQUE, (1000, 800), scale_denominator=20000, scan_dpi=1200)
    assert promised["resolution"]["pixel_size_m"] == pytest.approx(measured.pixel_m)
    assert promised["resolution"]["expected_gsd_m"] < measured.pixel_m
    assert promised["resolution"]["warnings"]  # the divergence is said, not obeyed
    # upsampling beyond the limit (pixels the photo does not have) is refused
    tight = copy.deepcopy(PROFILE_DOC)
    tight["resolution"]["max_upsampling_ratio"] = 1.01
    with pytest.raises(out.OutputRefused, match="superamostraria"):
        out.measure(oblique.homography, (1000, 800), out.parse_output_profile(tight).resolution)


def test_the_kernels_follow_band_scale_and_mask() -> None:
    """REQ-RAS-004 (EPIC-097): imagery by the profile's kernel at full resolution and an
    averaging kernel in the overviews; the validity mask nearest at every scale; a profile
    with nearest imagery overviews is refused."""
    found = out.kernels(PROFILE)
    assert found.imagery == PROFILE.imagery_resampling
    assert found.imagery_overviews == "average"
    assert found.validity == found.validity_overviews == "nearest"
    aliasing = copy.deepcopy(PROFILE_DOC)
    aliasing["cog"]["overview_resampling"] = "nearest"
    with pytest.raises(out.KernelRefused, match="nearest"):
        out.kernels(out.parse_output_profile(aliasing))
