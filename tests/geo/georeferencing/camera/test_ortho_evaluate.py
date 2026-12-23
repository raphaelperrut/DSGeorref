"""EPIC-111 Lote 5: the camera and the chosen product on the ground truth (ADR-062,
REQ-ORT-003), on the synthetic photo of the camera tests: hills of ±300 m, so the
homography is off by tens of metres where the camera, down to the terrain model, is not."""

import json
from pathlib import Path

import numpy as np
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.ortho_evaluating import (
    _row,
    ortho_summary,
)
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.gcp import GcpFile
from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import ElevationReader
from test_camera_fit import (
    SIZE,
    WORK,
    mirror,  # noqa: F401  (the synthetic terrain fixture)
    truth_pose,
)
from test_ortho_render import _project, scene  # noqa: F401  (fixtures)


def _truth(mirror_path: Path) -> GcpFile:
    """Thirty ground truth points: photo points down the true camera to the terrain."""
    rng = np.random.default_rng(11)
    column, row = rng.uniform(100, SIZE[0] - 100, 30), rng.uniform(100, SIZE[1] - 100, 30)
    window = ElevationReader(mirror_path).window((200000, 8480000, 240000, 8520000), WORK)
    east, north = truth_pose().to_ground(column, row, window.sample, iterations=30, start_m=700)
    points = tuple(
        (i, float(c), float(r), float(e), float(n))
        for i, (c, r, e, n) in enumerate(zip(column, row, east, north, strict=True))
    )
    return GcpFile("g", "t", "a" * 64, SIZE[0], SIZE[1], "r", "b" * 64, WORK, points)


def _homography_rmse(run: Path, gcp: GcpFile) -> float:
    rows = np.asarray(json.loads((run / "sintetico-positivo.json").read_text())["homography"])
    errors = []
    for _, x, y, e, n in gcp.points:
        p = rows @ [x, y, 1.0]
        errors.append(np.hypot(p[0] / p[2] - e, p[1] / p[2] - n))
    return float(np.sqrt(np.mean(np.square(errors))))


def test_camera_and_chosen_product_on_the_ground_truth(scene, tmp_path: Path) -> None:  # noqa: F811
    project, run = _project(scene, tmp_path)
    chooser = ProductChooser(project)
    gcp = _truth(tmp_path / "mdt" / "dsgeorref-mirror.json")
    homography = round(_homography_rmse(run, gcp), 1)
    accepted = {"pair_id": "sintetico-positivo", "rmse_m": homography}
    _row(accepted, gcp, (run, None), chooser, "accepted")
    camera = accepted["camera"]["rmse_m"]
    assert camera < 5.0 < homography  # the relief the homography cannot follow
    assert accepted["camera_plausible"]
    assert accepted["product"] == {"product": "orthophoto", "reason": "orthophoto"}
    assert accepted["product_rmse_m"] == camera
    rejected = {"pair_id": "sintetico-positivo", "rmse_m": homography}
    _row(rejected, gcp, (run, None), chooser, "rejected")  # never from a rejected homography
    assert rejected["product"]["reason"] == "homography_not_accepted"
    reviewable = {"pair_id": "sintetico-positivo", "rmse_m": homography}
    _row(reviewable, gcp, (run, None), chooser, "reviewable")  # ADR-062 D22, profile 0.3.0
    assert reviewable["product"] == {"product": "orthophoto", "reason": "orthophoto_reviewable"}
    assert reviewable["product_rmse_m"] == camera
    assert rejected["product_rmse_m"] == homography and rejected["camera"]["rmse_m"] == camera
    summary = ortho_summary([accepted, rejected, {"pair_id": "sem-gabarito"}])
    assert summary["pairs"] == 2 and summary["plausible"] == 2
    assert summary["camera_better"] == 2 and summary["orthophoto_by_rule"] == 1
    assert summary["median_rmse_m"]["camera"] == camera
    assert summary["median_rmse_m"]["homography"] == homography


def test_poses_written_elsewhere_are_found(scene, tmp_path: Path) -> None:  # noqa: F811
    """`camera-fit --out DIR` leaves the poses apart; `--poses DIR` finds them, still bound
    to the candidate by SHA-256."""
    project, run = _project(scene, tmp_path)
    poses = tmp_path / "poses"
    poses.mkdir()
    (run / "sintetico-positivo.camera.json").rename(poses / "sintetico-positivo.camera.json")
    chooser = ProductChooser(project)
    assert chooser.choose(run, "sintetico-positivo").reason == "camera_implausible"
    assert chooser.choose(run, "sintetico-positivo", poses).product == "orthophoto"


def test_the_ast10_benchmark_summaries_follow_from_its_pairs() -> None:
    """The recorded benchmark (Owner's run, 13/12/2026) is consistent: each summary is what
    ortho_summary gives its pairs, and the putatives beat the inliers (D4)."""
    root = Path(__file__).resolve().parents[4]
    path = root / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-111-orto.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    medians = {}
    for split in ("development", "validation_protected"):
        for points, found in benchmark["splits"][split]["points"].items():
            rows = [
                {
                    "rmse_m": p["homography_rmse_m"],
                    "camera": {"rmse_m": p["camera_rmse_m"]},
                    "camera_plausible": p["camera_plausible"],
                    "product": {"product": p["product"]},
                    "product_rmse_m": p["product_rmse_m"],
                }
                for p in found["pairs"]
            ]
            assert ortho_summary(rows) == found["summary"]
            medians[split, points] = found["summary"]["median_rmse_m"]["camera"]
    for split in ("development", "validation_protected"):
        assert medians[split, "putatives"] < medians[split, "inliers"]


def test_the_loftr_benchmark_supports_its_promotion() -> None:
    """EPIC-112 Lote 3 (Owner's run, 23/12/2026): the summaries follow from the pairs, every
    positive has a usable verdict and no negative is accepted or reviewable."""
    root = Path(__file__).resolve().parents[4]
    corpus = root / "infra/benchmarks/corpora/ast10-mi1991"
    benchmark = json.loads((corpus / "benchmark-epic-112-loftr.json").read_text(encoding="utf-8"))
    seen = {"positive": 0, "negative": 0}
    for split in benchmark["splits"].values():
        summary, pairs = split["summary"], split["pairs"]
        good = [p for p in pairs if p["kind"] == "positive"]
        rows = [
            {
                "rmse_m": p["homography_rmse_m"],
                "camera": {"rmse_m": p["camera_rmse_m"]},
                "camera_plausible": p["camera_plausible"],
                "product": {"product": p["product"]},
                "product_rmse_m": p["product_rmse_m"],
            }
            for p in good
        ]
        assert ortho_summary(rows) == summary["ortho"]
        verdicts = [p["verdict"] for p in good]
        assert verdicts.count("accepted") == summary["positives_accepted"]
        assert set(verdicts) <= {"accepted", "reviewable"}
        assert {p["verdict"] for p in pairs if p["kind"] == "negative"} == {"rejected"}
        for pair in pairs:
            seen[pair["kind"]] += 1
    assert seen == {"positive": 23, "negative": 11}
