"""EPIC-111 Lote 4: the orthophoto in the renderer, only the chosen product, with the terrain
model's licence (ADR-062, D7, D8, REQ-ORT-003, REQ-ORT-004).

The photo is the synthetic one of the camera tests at a tenth of the size (focal 360 px), so
the COGs stay small; the terrain model is the same synthetic mirror (hills of ±300 m)."""

import hashlib
import json
import math
import shutil
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import camera_fit_file
from dsgeorref_geo.contexts.georeferencing.adapters.camera.setup import (
    no_terminal,
    project_setup_file,
)
from dsgeorref_geo.contexts.georeferencing.adapters.output import cog, rendering
from dsgeorref_geo.contexts.georeferencing.adapters.output.crs import sirgas_utm
from dsgeorref_geo.contexts.georeferencing.adapters.output.ortho import Product, locator
from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import render_photo
from dsgeorref_geo.contexts.georeferencing.domain import camera as cam
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from dsgeorref_geo.contexts.georeferencing.domain.homography.errors import GeoreferencingError
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import ElevationReader
from test_camera_fit import (
    CENTRE,
    ROOT,
    WORK,
    mirror,  # noqa: F401  (the synthetic terrain fixture)
    write_run,
)

GEO = ROOT / "contracts/contexts/georeferencing/geo"
CANDIDATE = GEO / "correspondencias-e-homografia/examples/homography-candidate.example.json"
OUTPUT = GEO / "saida-cog/examples/output-profile.example.json"
PROVENANCE = (
    ROOT / "contracts/contexts/artifact_provenance/dat/proveniencia-e-lineage-de-artefatos"
    "/provenance.schema.json"
)
RENDER = GEO / "saida-cog/render-report.schema.json"
SIZE, FOCAL, FLAT_M = (540, 528), 360.0, 700.0
KINDS = ("technical", "delivery")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def small_pose(tilt_deg: float = 0.6) -> cam.Pose:
    down = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    t = math.radians(tilt_deg)
    tilt = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    return cam.pose_of(tilt @ down, CENTRE, FOCAL, (SIZE[0] / 2, SIZE[1] / 2))


class Flat:
    """A terrain model window of a plane, with the provenance of a real one."""

    def __init__(self, provenance: dict[str, Any]) -> None:
        self.provenance = provenance

    def sample(self, east: Any, north: Any) -> Any:
        return np.full(np.shape(east), FLAT_M)


@pytest.fixture(scope="module")
def scene(mirror: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:  # noqa: F811
    """A textured photo, and the homography the pose gives the flat plane at 700 m."""
    base = tmp_path_factory.mktemp("orto")
    rng = np.random.default_rng(3)
    texture = cv2.GaussianBlur(rng.integers(0, 255, (SIZE[1], SIZE[0]), np.uint8), (0, 0), 3)
    texture = cv2.normalize(texture, None, 0, 255, cv2.NORM_MINMAX)
    photo = base / "foto.tif"
    options = {"driver": "GTiff", "width": SIZE[0], "height": SIZE[1], "count": 1}
    with rasterio.open(photo, "w", dtype="uint8", **options) as dst:
        dst.write(texture[None])
    pose = small_pose()
    corners = np.array([[0.0, 0.0], [SIZE[0], 0.0], [SIZE[0], SIZE[1]], [0.0, SIZE[1]]])
    east, north = pose.to_ground(corners[:, 0], corners[:, 1], lambda e, n: np.full_like(e, FLAT_M))
    homography = cv2.getPerspectiveTransform(
        corners.astype(np.float32), np.c_[east, north].astype(np.float32)
    )
    document = _load(CANDIDATE)
    document["homography"] = (homography / homography[2, 2]).tolist()
    document["target"].update(
        width=SIZE[0], height=SIZE[1], sha256=hashlib.sha256(photo.read_bytes()).hexdigest()
    )
    profile = _load(OUTPUT)
    profile["cog"].update(block_px=256, overview_min_px=128)
    reader = ElevationReader(mirror)
    return {
        "base": base,
        "photo": photo,
        "candidate": document,
        "profile": out.parse_output_profile(profile),
        "pose": pose,
        "reader": reader,
        "mirror": mirror,
    }


def lineage(photo: Path) -> dict[str, Any]:
    return {
        "artifact_set": "render-teste-orto",
        "project": "corpus:teste",
        "retention": "project",
        "inputs": [
            {
                "role": "target",
                "name": photo.name,
                "sha256": hashlib.sha256(photo.read_bytes()).hexdigest(),
                "origin": {"kind": "asset", "id": "foto"},
            }
        ],
        "policies": [],
        "verdict": {"verdict": "accepted", "failure_class": None, "evidence_sha256": "e" * 64},
    }


def _render(scene: dict[str, Any], name: str, product: Product | None) -> Path:
    target = scene["base"] / name
    render_photo(
        scene["photo"],
        scene["candidate"],
        scene["profile"],
        None,
        target,
        lineage(scene["photo"]),
        None,
        product,
    )
    return target


def _bands(path: Path) -> tuple[Any, Any, dict[str, str]]:
    with rasterio.open(path) as src:
        return src.read(1), src.read_masks(1), src.tags()


def test_flat_terrain_orthophoto_equals_the_homography(scene: dict[str, Any]) -> None:
    """Over a flat terrain the camera is a homography: the orthophoto, sampled through the
    pose and the plane's heights, is the homography's output pixel for pixel (same grid,
    one resampling, pixel as area)."""
    flat = Flat(scene["reader"].window((215000, 8495000, 225000, 8505000), WORK).provenance)
    ortho = Product("orthophoto", "orthophoto", scene["pose"], "a" * 64, lambda b, c: flat)
    homography = _render(scene, "plano-homografia", None)
    orthophoto = _render(scene, "plano-orto", ortho)
    for kind in KINDS:
        h, h_mask, h_tags = _bands(homography / f"{kind}.tif")
        o, o_mask, o_tags = _bands(orthophoto / f"{kind}.tif")
        assert h.shape == o.shape and np.mean(h_mask == o_mask) > 0.999
        both = (h_mask > 0) & (o_mask > 0)
        assert np.abs(h[both].astype(int) - o[both].astype(int)).max() <= 2
        assert h_tags["DSGEOREF_PRODUCT"] == "homography" and "DSGEOREF_DEM_LICENSE" not in h_tags
        assert o_tags["DSGEOREF_PRODUCT"] == "orthophoto"


def test_orthophoto_pixels_come_from_the_ground_through_the_camera(scene: dict[str, Any]) -> None:
    """Over hills, each output pixel's centre, at the terrain model's height, goes to the
    photo point whose ray meets the terrain right there (to a metre)."""
    window = scene["reader"].window((214000, 8494000, 226000, 8506000), WORK)
    grid = out.Grid(WORK, 216000.0, 8504000.0, 25.0, 25.0, 320, 320)
    locate = locator(grid, scene["pose"], window)
    columns, rows = np.meshgrid(np.arange(0, 320, 40.0), np.arange(0, 320, 40.0))
    x, y = locate(columns, rows)
    assert x.shape == columns.shape and np.isfinite(x).all()
    east, north = grid.centres(columns, rows)
    back_e, back_n = scene["pose"].to_ground(
        x.ravel(), y.ravel(), window.sample, iterations=40, start_m=700.0
    )
    assert np.abs(back_e - east.ravel()).max() < 1.0
    assert np.abs(back_n - north.ravel()).max() < 1.0
    heights = window.sample(east.ravel(), north.ravel())
    assert np.ptp(heights) > 200  # the hills move pixels: not a homography


def test_orthophoto_provenance_carries_dem_license_and_attribution(
    scene: dict[str, Any],
) -> None:
    """REQ-ORT-004: the orthophoto inherits the terrain model's licence and attribution in
    the tags of both COGs (the delivery one included), in render.json and in the
    provenance, with the tiles read as inputs, the licence as a policy and the camera over
    the terrain model as the runner's step."""
    folder = _render(
        scene,
        "orto-relevo",
        Product("orthophoto", "orthophoto", scene["pose"], "b" * 64, scene["reader"].window),
    )
    for kind in KINDS:
        tags = _bands(folder / f"{kind}.tif")[2]
        assert tags["DSGEOREF_DEM_LICENSE"] == "CC-BY-NC-SA-4.0"
        assert tags["DSGEOREF_DEM_ATTRIBUTION"] == "MDT de exemplo (fictício)"
        assert tags["DSGEOREF_CAMERA_POSE_SHA256"] == "b" * 64
        assert tags["DSGEOREF_PRODUCT_REASON"] == "orthophoto"
    report = _load(folder / "render.json")
    jsonschema.validate(report, _load(RENDER))
    product = report["product"]
    assert (product["product"], product["camera_pose"]) == ("orthophoto", "b" * 64)
    assert product["dem"]["license"] == "CC-BY-NC-SA-4.0"
    assert product["dem"]["tiles"][0]["tile_id"] == "s14w048"
    document = _load(folder / "provenance.json")
    jsonschema.validate(document, _load(PROVENANCE))
    assert any(
        p["kind"] == "dem_license" and p["id"] == "CC-BY-NC-SA-4.0" for p in document["policies"]
    )
    tiles = [i for i in document["inputs"] if i["role"] == "dem_tile"]
    assert tiles and tiles[0]["sha256"] == product["dem"]["tiles"][0]["sha256"]
    steps = document["activity"]["runner"]["preprocessing"]
    assert steps[0]["step"] == "camera_dem_remap"


def _project(scene: dict[str, Any], base: Path) -> tuple[Path, Path]:
    """A project over a copy of the synthetic terrain model, and a run fitted on it."""
    folder = base / "mdt"
    folder.mkdir()
    shutil.copy(scene["mirror"].parent / "s14w048.tif", folder / "s14w048.tif")
    given = {"name": "Teste", "kind": "ast10", "dem": str(folder), "dem_preset": "fathomdem"}
    project = base / "projeto.json"
    assert project_setup_file(project, given, no_terminal, ROOT)[1] == 0
    write_run(base / "run", folder / "dsgeorref-mirror.json")
    assert camera_fit_file(base / "run", None, None, None, project=project)[1] == 0
    return project, base / "run"


def test_orthophoto_default_by_relief_gate_with_homography_fallback_and_reason(
    scene: dict[str, Any], tmp_path: Path
) -> None:
    """REQ-ORT-003: with a plausible pose, coverage and relief over the threshold, the
    project's rule chooses the orthophoto; otherwise the homography, each with its reason
    (no pose, relief, coverage, a camera gate); a pose of another candidate is refused.
    Only the chosen product is rendered (no terrain tags on the homography)."""
    project, run = _project(scene, tmp_path)
    chooser = ProductChooser(project)
    pair = "sintetico-positivo"
    chosen = chooser.choose(run, pair)
    assert (chosen.product, chosen.reason) == ("orthophoto", "orthophoto")
    assert chosen.pose is not None and chosen.window is not None
    pose_path = run / f"{pair}.camera.json"
    good = _load(pose_path)
    cases = {
        "relief_below_threshold": {"relief_m": 50.0},
        "dem_missing": {"dem": {**good["dem"], "coverage": 0.5}},
        "camera_implausible": {
            "gates": [{**g, "passed": g["gate"] != "tilt"} for g in good["gates"]],
            "plausible": False,
        },
    }
    for reason, change in cases.items():
        pose_path.write_text(json.dumps(good | change), encoding="utf-8")
        found = chooser.choose(run, pair)
        assert (found.product, found.reason, found.pose) == ("homography", reason, None)
    pose_path.unlink()
    assert chooser.choose(run, pair).reason == "camera_implausible"  # no pose at all
    pose_path.write_text(json.dumps(good | {"candidate_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(GeoreferencingError, match="outro candidato"):
        chooser.choose(run, pair)
    folder = _render(scene, "so-homografia", Product("homography", "relief_below_threshold"))
    tags = _bands(folder / "delivery.tif")[2]
    assert tags["DSGEOREF_PRODUCT"] == "homography" and "DSGEOREF_DEM" not in tags
    report = _load(folder / "render.json")
    jsonschema.validate(report, _load(RENDER))
    assert report["product"]["reason"] == "relief_below_threshold"
    assert sorted(p.name for p in folder.glob("*.tif")) == [
        "delivery.tif",
        "delivery.validity.tif",
        "technical.tif",
        "technical.validity.tif",
    ]


def test_a_project_whose_terrain_index_changed_is_refused(
    scene: dict[str, Any], tmp_path: Path
) -> None:
    project, _ = _project(scene, tmp_path)
    index = tmp_path / "mdt" / "dsgeorref-mirror.json"
    index.write_text(index.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(GeoreferencingError, match="project-setup"):
        ProductChooser(project)


def test_a_reviewable_photo_is_rendered_only_as_an_orthophoto(
    scene: dict[str, Any], tmp_path: Path
) -> None:
    """ADR-062 D22: under a project whose ortho profile lets reviewable homographies through
    (the default since 0.3.0), a reviewable photo with a plausible pose is rendered as an
    orthophoto; without the orthophoto it is not rendered; a rejected one never is."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.rendering import _product

    project, run = _project(scene, tmp_path)
    chooser = ProductChooser(project)
    assert chooser.project.ortho.accept_reviewable
    pose = (run, "sintetico-positivo")
    product, reason = _product("reviewable", False, chooser, pose)
    assert reason is None and (product.product, product.reason) == (
        "orthophoto", "orthophoto_reviewable")  # fmt: skip
    assert _product("rejected", False, chooser, pose) == (
        None, "veredito rejected: só foto aceita pelo SGV vira COG")  # fmt: skip
    assert _product("reviewable", False, None, pose)[0] is None
    good = _load(run / "sintetico-positivo.camera.json")
    (run / "sintetico-positivo.camera.json").write_text(
        json.dumps(good | {"relief_m": 50.0}), encoding="utf-8"
    )
    product, reason = _product("reviewable", False, chooser, pose)
    assert product is None and reason == "veredito reviewable sem ortofoto (relief_below_threshold)"
    # EPIC-101, ADR-075 D16: asked for, a proposal by the homography, with a plausible camera
    product, reason = _product("reviewable", False, chooser, pose, flat=True)
    assert reason is None and (product.product, product.reason) == (
        "homography", "relief_below_threshold")  # fmt: skip
    assert _product("rejected", False, chooser, pose, flat=True)[0] is None
    bad = [g | {"passed": g["gate"] != "tilt"} for g in good["gates"]]
    (run / "sintetico-positivo.camera.json").write_text(
        json.dumps(good | {"relief_m": 50.0, "gates": bad}), encoding="utf-8"
    )
    tilted = _product("reviewable", False, chooser, pose, flat=True)
    assert tilted[0] is None and "relief_below_threshold" in str(tilted[1])


NORTH_M = 10_000_000.0  # the false northing of the southern zones
SIRGAS = GEO / "saida-cog/examples/output-profile-0.2.0.example.json"


def test_the_technical_grid_in_sirgas_utm_of_the_photos_hemisphere(scene: dict[str, Any]) -> None:
    """EPIC-112 Lote 3: a photo matched against a scene in the northern zone (Landsat, with
    negative northings) comes out in SIRGAS 2000 / UTM south, pixel by pixel what it is when
    the reference is in the southern zone, as a homography and as an orthophoto (whose
    terrain model is still read in the pose's CRS)."""
    document = _load(SIRGAS)
    jsonschema.validate(document, _load(GEO / "saida-cog/output-profile.schema.json"))
    document["cog"].update(block_px=256, overview_min_px=128)
    profile = out.parse_output_profile(document)
    north = json.loads(json.dumps(scene["candidate"]))
    south_crs = north["reference"]["crs"]
    assert south_crs == "EPSG:32723"
    text = json.dumps(north).replace("EPSG:32723", "EPSG:32623")
    north = json.loads(text)
    rows = north["homography"]
    rows[1] = [a - NORTH_M * b for a, b in zip(rows[1], rows[2], strict=True)]
    for name in ("window", "bounds"):
        if isinstance(north["reference"].get(name), list):
            north["reference"][name] = [
                v - NORTH_M * (k % 2) for k, v in enumerate(north["reference"][name])
            ]
    flat = Flat(scene["reader"].window((215000, 8495000, 225000, 8505000), WORK).provenance)
    down = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    centre = (CENTRE[0], CENTRE[1] - NORTH_M, CENTRE[2])
    asked = []

    def window(bounds: Any, crs: str) -> Flat:
        asked.append((bounds, crs))
        return flat

    pose = cam.pose_of(down, centre, FOCAL, (SIZE[0] / 2, SIZE[1] / 2))
    ortho = Product("orthophoto", "orthophoto", pose, "a" * 64, window)
    found = {}
    for name, (candidate, product) in {
        "sul": (scene["candidate"], None),
        "norte": (north, None),
        "norte-orto": (north, ortho),
    }.items():
        target = scene["base"] / f"sirgas-{name}"
        render_photo(scene["photo"], candidate, profile, None, target, None, None, product)
        with rasterio.open(target / "technical.tif") as src:
            found[name] = (src.read(1), src.transform, src.crs.to_epsg())
    assert {f[2] for f in found.values()} == {31983}
    assert found["sul"][1].almost_equals(found["norte"][1], 1e-3)
    assert found["norte"][1].f > 8_000_000
    assert np.abs(found["sul"][0].astype(int) - found["norte"][0].astype(int)).max() <= 1
    assert (found["norte-orto"][0] > 0).mean() > 0.5
    ((left, bottom, right, top), crs), *_ = asked
    assert crs == "EPSG:32623" and bottom < top < 0 and left < right


def test_the_output_crs_is_only_changed_within_a_known_utm_zone() -> None:
    assert sirgas_utm("EPSG:32622", -17.3) == sirgas_utm("EPSG:32722", -17.3) == "EPSG:31982"
    assert sirgas_utm("EPSG:32620", 3.0) == "EPSG:31974"
    for kept in ("EPSG:31983", "EPSG:5880", "EPSG:32633", "EPSG:29193"):
        assert sirgas_utm(kept, -17.3) == kept
    old = _load(OUTPUT)
    old["grid"]["technical_crs"] = "reference"
    with pytest.raises(ValueError, match="technical_crs"):
        out.parse_output_profile(old)


@pytest.mark.parametrize("product", ["homography", "orthophoto"])
def test_files_are_the_same_with_any_number_of_threads(
    scene: dict[str, Any], product: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The threads only share the work out: every file written, byte by byte, is the one a
    single thread writes, whatever the size of the pieces."""
    window = scene["reader"].window
    chosen = Product(product, product, scene["pose"], "a" * 64, window)
    found = []
    for number, piece in ((1, 1 << 30), (1, 1 << 12), (5, 1 << 12), (3, 1)):
        for module in (rendering, cog):
            monkeypatch.setattr(module, "threads", lambda n=number: n)
        monkeypatch.setattr(rendering, "PIECE_PIXELS", piece)
        target = _render(scene, f"linhas-{product}-{number}-{piece}", chosen)
        found.append({f.name: f.read_bytes() for f in sorted(target.glob("*.tif"))})
    assert len(found[0]) == 4
    assert all(files == found[0] for files in found[1:])


def test_one_processor_is_left_and_the_threads_are_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for processors, expected in ((None, 1), (1, 1), (2, 1), (8, 7), (24, 12), (128, 12)):
        monkeypatch.setattr(rendering.os, "cpu_count", lambda n=processors: n)
        assert rendering.threads() == expected
