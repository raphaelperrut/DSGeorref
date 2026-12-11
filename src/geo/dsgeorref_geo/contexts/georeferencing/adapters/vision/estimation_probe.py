"""`dsgeorref ops estimation-probe [--golden FILE] [--record FILE]` (EPIC-051 Lote 2, ADR-045,
REQ-EST-001; decision D3 of the Owner, 11/12/2026).

Does the robust estimator give here what it gave where the golden was recorded? Synthetic
scenes, generated from fixed seeds in this code (no image, nothing downloaded), go through
the same `estimate` the pipeline uses, with USAC_MAGSAC and with RANSAC. Each scene is a
known projective warp, noise and a share of outliers. The run is compared with the golden
recorded in the repository: same status, the four projected corners within 0.5 px and the
inlier count within one (D3: OpenCV may differ in the last digits across CPUs and
platforms, not more). The implementation each run names must be the golden's too: changing
an implementation is a new version, and its golden is recorded in the same change.

Every run must also land within 2 px of the true warp, so a golden can never bless an
estimator that is wrong everywhere. `--record FILE` writes a new golden from this machine
(only after an intended change of implementation or OpenCV version).

Exit 0 compatible; 3 incompatible (what moved and by how much); 1 unreadable golden.
"""

import json
import platform
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.homography.estimator import IMPLEMENTATIONS
from ...domain.homography.profile import ESTIMATORS, Estimation
from .estimation import estimate

SCHEMA_VERSION = "1.0.0"
GOLDEN = Path("infra/benchmarks/estimation-probe/golden.json")
CORNER_PX, INLIERS = 0.5, 1  # D3
TRUTH_PX = 2.0
SIZE = 1000.0
CORNERS = np.array([[0.0, 0.0], [SIZE, 0.0], [SIZE, SIZE], [0.0, SIZE]])
# name, seed, inlier points, outlier share, noise (px, 1 sigma), warp: rotation (deg),
# scale, shear, perspective x and y (1/px), shift x and y (px)
SCENES = (
    ("limpa", 11, 400, 0.0, 0.3, (8.0, 1.2, 0.02, 2e-5, -1e-5, 40.0, -30.0)),
    ("ruidosa", 12, 400, 0.1, 1.0, (-15.0, 0.9, 0.0, -3e-5, 2e-5, 120.0, 60.0)),
    ("muitos-outliers", 13, 300, 0.5, 0.5, (25.0, 1.1, -0.03, 1e-5, 1e-5, -80.0, 90.0)),
    ("perspectiva-forte", 14, 400, 0.2, 0.5, (5.0, 1.0, 0.05, 1.2e-4, -8e-5, 10.0, 10.0)),
    ("poucos-pontos", 15, 40, 0.3, 0.5, (-5.0, 1.05, 0.0, 2e-5, 0.0, 0.0, -50.0)),
)
SETTINGS = {"threshold_px": 3.0, "max_iterations": 10000, "confidence": 0.999, "minimum": 8}
SEED = 20261211


def _warp(params: tuple[float, ...]) -> NDArray[np.float64]:
    angle, scale, shear, px, py, tx, ty = params
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    affine = np.array([[scale * c, -scale * s + shear, tx], [scale * s, scale * c, ty]])
    return np.vstack([affine, [px, py, 1.0]])


def _apply(matrix: NDArray[np.float64], points: NDArray[np.float64]) -> NDArray[np.float64]:
    homogeneous = np.column_stack([points, np.ones(len(points))]) @ matrix.T
    return homogeneous[:, :2] / homogeneous[:, 2:3]


def _scene(scene: tuple[Any, ...]) -> tuple[Any, Any, Any]:
    _, seed, count, share, noise, params = scene
    rng = np.random.default_rng(seed)
    truth = _warp(params)
    src = rng.uniform(0, SIZE, (count, 2))
    dst = _apply(truth, src) + rng.normal(0, noise, (count, 2))
    bad = rng.random(count) < share
    dst[bad] = rng.uniform(dst.min(axis=0), dst.max(axis=0), (int(bad.sum()), 2))
    return src, dst, truth


def _run(scene: tuple[Any, ...], method: str) -> dict[str, Any]:
    src, dst, truth = _scene(scene)
    profile = Estimation(
        method,
        SETTINGS["threshold_px"],
        int(SETTINGS["max_iterations"]),
        SETTINGS["confidence"],
        int(SETTINGS["minimum"]),
    )
    found = estimate(src, dst, profile, SEED)
    impl = IMPLEMENTATIONS[method]
    row: dict[str, Any] = {
        "scene": scene[0],
        "method": method,
        "implementation": f"{impl.implementation_id}@{impl.version}",
        "implementation_sha256": impl.sha256,
        "status": "failed" if found.matrix is None else "estimated",
        "inliers": int(found.inliers.sum()),
        "corners": None,
        "truth_error_px": None,
    }
    if found.matrix is not None:
        corners = _apply(found.matrix, CORNERS)
        row["corners"] = [[round(float(v), 4) for v in p] for p in corners]
        error = np.linalg.norm(corners - _apply(truth, CORNERS), axis=1).max()
        row["truth_error_px"] = round(float(error), 4)
    return row


def probe_runs() -> list[dict[str, Any]]:
    return [_run(scene, method) for scene in SCENES for method in ESTIMATORS]


def here() -> dict[str, Any]:
    return {
        "libraries": {"opencv": cv2.__version__, "numpy": np.__version__},
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
    }


def _compare(row: dict[str, Any], gold: dict[str, Any] | None) -> list[str]:
    if gold is None:
        return ["sem gabarito para esta cena e método"]
    out = []
    if row["implementation_sha256"] != gold["implementation_sha256"]:
        out.append(f"implementação {row['implementation']} difere da do gabarito")
    if row["status"] != gold["status"]:
        return [*out, f"status {row['status']}, gabarito {gold['status']}"]
    if abs(row["inliers"] - gold["inliers"]) > INLIERS:
        out.append(f"{row['inliers']} inliers, gabarito {gold['inliers']} (±{INLIERS})")
    if row["corners"] is not None:
        shift = np.abs(np.array(row["corners"]) - np.array(gold["corners"])).max()
        row["max_corner_shift_px"] = round(float(shift), 4)
        if shift > CORNER_PX:
            out.append(f"cantos a {shift:.3f} px do gabarito (máximo {CORNER_PX})")
    if row["truth_error_px"] is None or row["truth_error_px"] > TRUTH_PX:
        out.append(f"longe da deformação verdadeira: {row['truth_error_px']} px (máx. {TRUTH_PX})")
    return out


def golden_document() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "recorded_on": here(), "runs": probe_runs()}


def estimation_probe_file(golden: Path | None, record: Path | None) -> tuple[dict[str, Any], int]:
    if record is not None:
        document = golden_document()
        record.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", "utf-8")
        return {"ok": True, "recorded": str(record), "runs": len(document["runs"])}, 0
    path = golden or GOLDEN
    try:
        gold = json.loads(path.read_text(encoding="utf-8"))
        index = {(r["scene"], r["method"]): r for r in gold["runs"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problem": f"gabarito ilegível: {path}: {error}"}, 1
    runs = probe_runs()
    for row in runs:
        problems = _compare(row, index.get((row["scene"], row["method"])))
        row["ok"], row["problems"] = not problems, problems
    ok = all(r["ok"] for r in runs)
    report = {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "verdict": "compatible" if ok else "incompatible",
        "tolerance": {"corner_px": CORNER_PX, "inliers": INLIERS, "truth_px": TRUTH_PX},
        "golden": {"path": str(path), "recorded_on": gold.get("recorded_on")},
        "here": here(),
        "runs": runs,
    }
    return report, 0 if ok else 3
