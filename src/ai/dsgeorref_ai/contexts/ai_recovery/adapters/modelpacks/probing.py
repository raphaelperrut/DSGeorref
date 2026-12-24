"""`ops modelpack-probe MANIFEST --dir FOLDER --registry FILE [--keypoints N] [--threads N]`
(EPIC-050 Lote 2, REQ-SDR-003, REQ-AI-005): does this pack run here, and run the same way
twice? Exit 0 passed; 3 refused or failed (the pack, a check, or the probe itself); 1
unusable (ONNX Runtime missing or too old, unreadable files).

The probe needs no corpus: it draws a synthetic textured scene (fixed seed), warps it by
a known homography, matches the two images twice with the pack's runner and checks that
1. both runs give exactly the same matches (repeatability on this machine, threads as
   given); on a video card, up to 2% more or fewer matches (`repeatable` still says if they
   were equal);
2. there are at least MIN_MATCHES matches;
3. the homography estimated from them (MAGSAC, 3 px) puts the scene's corners within
   MAX_CORNER_ERROR_PX of the known warp.
Every number goes to the report (modelpack-probe 1.0.0).
"""

import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain import RecoveryError, RunnerSettings
from ..onnx.runtime import ModelUnreadable, RuntimeUnavailable
from .loading import PackRefused, Runner, load_matcher

PROBE_SCHEMA_VERSION = "1.0.0"
OK, REFUSED, UNUSABLE = 0, 3, 1
SHAPE = (384, 480)  # rows, cols: small enough for a laptop CPU in seconds
SCENE_SEED = 50
WARP = np.array([[0.95, 0.08, 20.0], [-0.06, 1.02, 15.0], [1e-5, -2e-5, 1.0]])
MIN_MATCHES = 50
MAX_CORNER_ERROR_PX = 2.0
CARD_APART = 0.02  # of the matches, between two runs on a video card


def scene() -> tuple[NDArray[np.uint8], NDArray[np.uint8]]:
    """A blurred-noise texture and the same texture warped by WARP."""
    noise = np.random.default_rng(SCENE_SEED).random(SHAPE) * 255
    texture = cv2.GaussianBlur(noise.astype(np.uint8), (0, 0), 2.5)
    warped = cv2.warpPerspective(texture, WARP, (SHAPE[1], SHAPE[0]))
    return np.asarray(texture, np.uint8), np.asarray(warped, np.uint8)


def _corner_error(a: NDArray[np.float64], b: NDArray[np.float64]) -> float | None:
    if len(a) < 4:
        return None
    result: Any = cv2.findHomography(a, b, cv2.USAC_MAGSAC, 3.0)  # None when it finds none
    found = result[0]
    if found is None:
        return None
    rows, cols = SHAPE
    corners = np.array([[0, 0], [cols - 1, 0], [cols - 1, rows - 1], [0, rows - 1]], np.float64)
    corners = corners.reshape(-1, 1, 2)
    error = cv2.perspectiveTransform(corners, found) - cv2.perspectiveTransform(corners, WARP)
    return round(float(np.abs(error).max()), 3)


def probe(runner: Runner) -> dict[str, Any]:
    """The measurements of the probe on one runner."""
    first, second = scene()
    full = np.full(SHAPE, 255, np.uint8)
    started = time.monotonic()
    a, b, na, nb = runner.match(first, full, second, full)
    again = runner.match(first, full, second, full)
    seconds = round(time.monotonic() - started, 3)
    repeatable = bool(np.array_equal(a, again[0]) and np.array_equal(b, again[1]))
    error = _corner_error(a, b)
    # a video card adds in parallel, in no fixed order: there a match at the limit may come and go
    apart = abs(len(a) - len(again[0]))
    same = repeatable or (runner.version.endswith("+cuda") and apart <= CARD_APART * len(a))
    passed = same and len(a) >= MIN_MATCHES
    passed = passed and error is not None and error <= MAX_CORNER_ERROR_PX
    return {
        "passed": passed,
        "repeatable": repeatable,
        "keypoints": [na, nb],
        "matches": len(a),
        "corner_error_px": error,
        "seconds_two_runs": seconds,
        "limits": {"min_matches": MIN_MATCHES, "max_corner_error_px": MAX_CORNER_ERROR_PX},
    }


def modelpack_probe_file(
    manifest: Path, folder: Path, registry: Path, keypoints: int = 4096, threads: int = 1
) -> tuple[dict[str, Any], int]:
    try:
        settings = RunnerSettings(max_keypoints=keypoints, threads=threads)
        loaded = load_matcher(manifest, folder, registry, settings)
    except PackRefused as refused:
        return {"ok": False, "problems": [str(refused)], "verification": refused.report}, REFUSED
    except (RecoveryError, ModelUnreadable) as error:
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except RuntimeUnavailable as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    found = probe(loaded.runner)
    report = {
        "schema_version": PROBE_SCHEMA_VERSION,
        "ok": found["passed"],
        "matcher": {
            "matcher_id": loaded.use.matcher_id,
            "pack_id": loaded.use.pack_id,
            "pack_version": loaded.use.pack_version,
            "pack_sha256": loaded.use.pack_sha256,
            "runtime": loaded.use.runtime,
            "runtime_version": loaded.use.runtime_version,
        },
        "settings": {"max_keypoints": settings.max_keypoints, "threads": settings.threads},
        **{k: v for k, v in found.items() if k != "passed"},
    }
    return report, OK if found["passed"] else REFUSED
