"""EPIC-111 Lote 2: the pose of the camera from correspondences and a terrain model, and the
camera-pose document next to the candidate (ADR-062, REQ-ORT-002, D4, D5, D6).

A synthetic photo: a nadir camera at 9600 m, focal 3600 px (the AST-10 profile), over hills
of a synthetic terrain model mirrored like FathomDEM (EPSG:4326, centimetres). Ground
points are where photo points meet the terrain; a fifth of the correspondences are wrong by
hundreds of metres, as a matcher's outliers are."""

import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import camera_fit_file
from dsgeorref_geo.contexts.georeferencing.domain import camera as cam
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import ElevationReader
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.mirror_commands import (
    source_index_file,
)
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/ortorretificacao"
SOURCES = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
AST10 = ROOT / "infra/cameras/ast10-kc1b.json"
ORTHO = ROOT / "infra/ortho-profiles/ortorretificacao-0.2.0.json"
AFFINE = ROOT / "infra/ortho-profiles/ortorretificacao-0.4.0.json"
WORK = "EPSG:32723"
SIZE = (5400, 5280)
CENTRE = np.array([220000.0, 8500000.0, 9600.0])
STEP, CELLS = 0.002, 500  # degrees per pixel, pixels per side of the tile


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _terrain(lon: Any, lat: Any) -> Any:
    return 700 + 300 * np.sin((np.asarray(lon) + 48) * 25) * np.cos((np.asarray(lat) + 14) * 20)


@pytest.fixture(scope="module")
def mirror(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("mdt")
    centres = np.arange(CELLS) * STEP + STEP / 2
    lon, lat = np.meshgrid(-48.0 + centres, -13.0 - centres)
    stored = np.round(_terrain(lon, lat) * 100).astype(np.int32)
    profile = {"driver": "GTiff", "width": CELLS, "height": CELLS, "count": 1, "dtype": "int32"}
    profile |= {"crs": "EPSG:4326", "transform": from_origin(-48.0, -13.0, STEP, STEP)}
    with rasterio.open(folder / "s14w048.tif", "w", nodata=-32768, **profile) as dst:
        dst.write(stored[None])
    caps = folder.parent / "caps.json"
    caps.write_text(
        (SOURCES / "examples/provider-capabilities-elevacao.example.json").read_text("utf-8")
    )
    assert source_index_file(folder, caps, "mdt-1-arcsec")[1] == 0
    return folder / "dsgeorref-mirror.json"


def truth_pose(tilt_deg: float = 0.6, affinity: tuple[float, float] = (0.0, 0.0)) -> cam.Pose:
    down = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    t = math.radians(tilt_deg)
    tilt = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    return cam.pose_of(tilt @ down, CENTRE, 3600.0, (2700.0, 2640.0), affinity)


def write_run(
    run: Path,
    mirror: Path,
    *,
    gcps: bool = True,
    seed: int = 7,
    affinity: tuple[float, float] = (0.0, 0.0),
) -> Path:
    """A run folder with one estimated candidate (and its gcps.json) of the synthetic photo."""
    rng = np.random.default_rng(seed)
    pose = truth_pose(affinity=affinity)
    column, row = rng.uniform(50, SIZE[0] - 50, 400), rng.uniform(50, SIZE[1] - 50, 400)
    box = (200000.0, 8480000.0, 240000.0, 8520000.0)
    window = ElevationReader(mirror).window(box, WORK)
    east, north = pose.to_ground(column, row, window.sample, iterations=30, start_m=700.0)
    photo = np.c_[column, row] + rng.normal(0, 0.5, (400, 2))
    ground = np.c_[east, north]
    wrong = rng.choice(400, 80, replace=False)
    ground[wrong] += rng.uniform(-400, 400, (80, 2))
    right = np.setdiff1d(np.arange(400), wrong)
    homography, _ = cv2.findHomography(photo[right], ground[right], 0)
    run.mkdir(parents=True, exist_ok=True)
    candidate = {
        "candidate_id": "sintetico-positivo",
        "status": "estimated",
        "target": {"width": SIZE[0], "height": SIZE[1]},
        "reference": {"crs": WORK},
        "homography": homography.tolist(),
        "inliers": {"target_px": photo[right].tolist(), "reference_xy": ground[right].tolist()},
    }
    path = run / "sintetico-positivo.json"
    path.write_text(json.dumps(candidate), encoding="utf-8")
    if gcps:
        half = 200
        document = {
            "used": {"target_px": photo[:half].tolist(), "reference_xy": ground[:half].tolist()},
            "discarded": {
                "target_px": photo[half:].tolist(),
                "reference_xy": ground[half:].tolist(),
            },
        }
        (run / "sintetico-positivo.gcps.json").write_text(json.dumps(document), "utf-8")
    (run / "run.json").write_text("{}", encoding="utf-8")
    return path


def test_camera_pose_pnp_dem_heights_plausibility_gates_linked_document(
    mirror: Path, tmp_path: Path
) -> None:
    """REQ-ORT-002: from every correspondence (outliers included) and the terrain model's
    heights, the PnP with USAC_MAGSAC recovers the pose to metres and the tilt to
    hundredths of a degree; the pose passes the profile's gates; `<pair>.camera.json`
    (camera-pose 1.1.0) names the candidate file by SHA-256 and the terrain tiles by theirs,
    and the candidate is not touched."""
    candidate = write_run(tmp_path / "run", mirror)
    before = candidate.read_bytes()
    summary, code = camera_fit_file(tmp_path / "run", AST10, ORTHO, mirror)
    assert code == 0 and summary["plausible"] == 1 and summary["points"] == "putatives"
    document = _load(tmp_path / "run" / "sintetico-positivo.camera.json")
    jsonschema.validate(document, _load(CONTRACT / "camera-pose.schema.json"))
    assert document["candidate_sha256"] == hashlib.sha256(before).hexdigest()
    assert candidate.read_bytes() == before
    assert document["camera_profile"]["profile_id"] == "ast10-kc1b"
    assert document["camera_profile"]["sha256"] == hashlib.sha256(AST10.read_bytes()).hexdigest()
    assert document["dem"]["tiles"][0]["tile_id"] == "s14w048" and document["dem"]["coverage"] == 1
    assert document["dem"]["license"] == "CC-BY-NC-SA-4.0"
    _, pose = cam.parse_camera_pose(document)
    assert pose is not None
    assert np.linalg.norm(pose.centre - CENTRE) < 5.0
    assert pose.tilt_deg == pytest.approx(0.6, abs=0.05)
    assert document["focal_px"] == 3600.0
    fit = document["fit"]
    assert fit["total"] == 400 and 300 <= fit["used"] <= 330  # the 80 wrong ones are out
    assert fit["reprojection_px"]["median"] < 1.5
    assert [g["gate"] for g in document["gates"]] == ["altitude", "tilt", "reprojection", "points"]
    assert all(g["passed"] for g in document["gates"]) and document["plausible"]
    assert document["relief_m"] > 300  # hills of ±300 m inside the probable area
    row = summary["pairs"][0]
    assert row["plausible"] and row["altitude_m"] == pytest.approx(9600, abs=5)


def test_inliers_or_putatives_and_what_fails_closed(mirror: Path, tmp_path: Path) -> None:
    write_run(tmp_path / "sem-gcps", mirror, gcps=False)
    summary, code = camera_fit_file(tmp_path / "sem-gcps", AST10, ORTHO, mirror)
    assert code == 0 and summary["failed"] == 1 and not summary["pairs"][0]["plausible"]
    failed = _load(tmp_path / "sem-gcps" / "sintetico-positivo.camera.json")
    jsonschema.validate(failed, _load(CONTRACT / "camera-pose.schema.json"))
    assert failed["status"] == "failed" and "gcps.json" in failed["failure"]
    assert cam.parse_camera_pose(failed)[1] is None
    inliers = _load(ORTHO)
    inliers["fit"]["points"] = "inliers"
    profile = tmp_path / "inliers.json"
    profile.write_text(json.dumps(inliers), encoding="utf-8")
    summary, code = camera_fit_file(tmp_path / "sem-gcps", AST10, profile, mirror, tmp_path / "o")
    assert code == 0 and summary["plausible"] == 1 and summary["points"] == "inliers"
    strict = _load(ORTHO)
    strict["camera"]["max_tilt_deg"] = 0.1  # the photo is tilted 0.6°: implausible
    profile.write_text(json.dumps(strict), encoding="utf-8")
    write_run(tmp_path / "inclinada", mirror)
    summary, _ = camera_fit_file(tmp_path / "inclinada", AST10, profile, mirror)
    document = _load(tmp_path / "inclinada" / "sintetico-positivo.camera.json")
    assert not document["plausible"] and summary["plausible"] == 0
    assert [g["passed"] for g in document["gates"]] == [True, False, True, True]
    assert camera_fit_file(tmp_path / "nao-existe", AST10, ORTHO, mirror)[1] == 1


def test_an_estimated_camera_profile_finds_the_focal_length(mirror: Path, tmp_path: Path) -> None:
    """A collection without camera data (D3): the focal length comes from the photos."""
    write_run(tmp_path / "run", mirror)
    estimated = tmp_path / "estimado.json"
    estimated.write_text(
        (CONTRACT / "examples/camera-profile-estimado.example.json").read_text("utf-8"), "utf-8"
    )
    camera_fit_file(tmp_path / "run", estimated, ORTHO, mirror)
    document = _load(tmp_path / "run" / "sintetico-positivo.camera.json")
    assert document["status"] == "estimated"
    assert document["focal_px"] == pytest.approx(3600, rel=0.05)  # one of 25 steps of 271 px


def test_a_terrain_model_out_of_force_fails_every_pair(mirror: Path, tmp_path: Path) -> None:
    write_run(tmp_path / "run", mirror)
    expired = _load(mirror)
    expired["capabilities"]["terms_reviewed_at"] = "2025-01-01"
    expired["capabilities"]["asset_classes"][0]["rights"]["valid_until"] = "2025-12-31"
    copy = mirror.parent / "vencido.json"
    copy.write_text(json.dumps(expired), encoding="utf-8")
    summary, code = camera_fit_file(tmp_path / "run", AST10, ORTHO, copy)
    copy.unlink()
    assert code == 0 and summary["failed"] == 1
    failure = summary["pairs"][0]["failure"]
    assert "MDT indisponível" in failure and "license_expired_blocked" in failure


def test_ops_camera_fit(mirror: Path, tmp_path: Path) -> None:
    write_run(tmp_path / "run", mirror)
    out = io.StringIO()
    args = ["ops", "camera-fit", str(tmp_path / "run"), "--camera", str(AST10)]
    args += ["--ortho", str(ORTHO), "--mirror", str(mirror)]
    assert cli.main(args, env={}, out=out) == 0
    assert json.loads(out.getvalue())["plausible"] == 1


def _ground_error(document: Any, truth: cam.Pose, mirror: Path) -> float:
    """The worst distance, on the ground, between the fitted camera and the true one."""
    _, pose = cam.parse_camera_pose(document)
    assert pose is not None
    window = ElevationReader(mirror).window((200000.0, 8480000.0, 240000.0, 8520000.0), WORK)
    column, row = (v.ravel() for v in np.meshgrid([200, 2700, 5200], [200, 2640, 5080]))
    found, right = (
        np.stack(p.to_ground(column, row, window.sample, iterations=30, start_m=700.0))
        for p in (pose, truth)
    )
    return float(np.max(np.hypot(*(found - right))))


def test_a_scan_without_square_pixels_is_fitted_with_its_affinity(
    mirror: Path, tmp_path: Path
) -> None:
    """EPIC-112 Lote 3: the scans of roll R-39 are 1.3% shorter in height. The square camera
    bends that photo by tens of metres; the refined one (ortho-profile 1.3.0) finds the
    affinity and stays within a few metres. An affinity beyond the profile is not plausible."""
    affinity = (-0.013, 0.004)
    write_run(tmp_path / "run", mirror, affinity=affinity)
    truth = truth_pose(affinity=affinity)
    square = tmp_path / "quadrada.json"
    document = _load(AFFINE)
    del document["fit"]["refine"]
    square.write_text(json.dumps(document | {"schema_version": "1.2.0"}), encoding="utf-8")
    camera_fit_file(tmp_path / "run", AST10, square, mirror, tmp_path / "quadrada")
    before = _load(tmp_path / "quadrada" / "sintetico-positivo.camera.json")
    assert before["affinity"] == {"aspect": 0.0, "shear": 0.0}
    assert _ground_error(before, truth, mirror) > 20.0
    summary, code = camera_fit_file(tmp_path / "run", AST10, AFFINE, mirror, tmp_path / "afim")
    fitted = _load(tmp_path / "afim" / "sintetico-positivo.camera.json")
    jsonschema.validate(fitted, _load(CONTRACT / "camera-pose.schema.json"))
    assert code == 0 and fitted["plausible"], fitted["gates"]
    assert fitted["affinity"]["aspect"] == pytest.approx(affinity[0], abs=3e-4)
    assert fitted["affinity"]["shear"] == pytest.approx(affinity[1], abs=3e-4)
    assert summary["pairs"][0]["aspect"] == pytest.approx(affinity[0], abs=3e-4)
    assert _ground_error(fitted, truth, mirror) < 5.0
    assert fitted["gates"][-1]["gate"] == "affinity"
    document["fit"]["refine"] = {"robust_px": 20, "max_aspect_ratio": 0.01, "max_shear_ratio": 0.02}
    square.write_text(json.dumps(document), encoding="utf-8")
    camera_fit_file(tmp_path / "run", AST10, square, mirror, tmp_path / "limite")
    strict = _load(tmp_path / "limite" / "sintetico-positivo.camera.json")
    assert not strict["plausible"] and not strict["gates"][-1]["passed"]


def test_the_refinement_survives_wrong_points_and_old_documents_are_read(
    mirror: Path, tmp_path: Path
) -> None:
    affinity = (-0.013, 0.004)
    write_run(tmp_path / "run", mirror, affinity=affinity)
    document = _load(AFFINE)
    document["fit"]["points"] = "putatives"  # a fifth of them wrong by hundreds of metres
    profile = tmp_path / "todas.json"
    profile.write_text(json.dumps(document), encoding="utf-8")
    camera_fit_file(tmp_path / "run", AST10, profile, mirror)
    fitted = _load(tmp_path / "run" / "sintetico-positivo.camera.json")
    assert _ground_error(fitted, truth_pose(affinity=affinity), mirror) < 10.0
    old = {k: v for k, v in fitted.items() if k != "affinity"} | {"schema_version": "1.0.0"}
    jsonschema.validate(old, _load(CONTRACT / "camera-pose.schema.json"))
    _, pose = cam.parse_camera_pose(old)
    assert pose is not None and (pose.aspect, pose.shear) == (0.0, 0.0)
    for wrong in (old | {"schema_version": "1.1.0"}, fitted | {"schema_version": "1.0.0"}):
        with pytest.raises(ValueError, match="chaves"):
            cam.parse_camera_pose(wrong)
