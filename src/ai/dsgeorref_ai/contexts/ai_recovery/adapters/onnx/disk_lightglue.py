"""DISK + LightGlue on ONNX Runtime (EPIC-050 Lote 2, ADR-052, REQ-AI-005).

The pack has two models, both from LightGlue-ONNX v1.0.0: `disk.onnx` (the DISK
extractor, any image size) and `disk_lightglue_fused_cpu.onnx` (LightGlue trained on DISK
features, fused for CPU). The sessions are built from the very bytes whose SHA-256 was
just checked (loading.py), never from a path read again later.

For each pair of working images:
1. each image goes to DISK as RGB float32 in [0, 1], padded with zeros to a multiple of
   16 (DISK's own stride), so no buffer is resized;
2. keypoints outside the image or the mask are dropped, then the strongest
   `max_keypoints` are kept (stable order: ties keep DISK's order);
3. LightGlue gets the keypoints normalised as in LightGlue-ONNX (centred on the image,
   divided by half its longest side) and the descriptors, and returns index pairs.

ONNX Runtime is imported only here, and only when a runner is built.
"""

from importlib import import_module
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ...domain import RunnerSettings, runtime_satisfies

EXTRACTOR = "disk.onnx"
MATCHER = "disk_lightglue_fused_cpu.onnx"
STRIDE = 16
Points = NDArray[np.float64]


class RuntimeUnavailable(RuntimeError):
    """ONNX Runtime is not installed, or older than the pack needs."""


class ModelUnreadable(RuntimeError):
    """The runtime could not build a session from the pack's bytes."""


def onnxruntime(minimum: str) -> Any:
    try:
        module = import_module("onnxruntime")
    except ImportError as error:
        raise RuntimeUnavailable(
            "onnxruntime não está instalado (instalação opcional, ver infra/ai/README.md)"
        ) from error
    version = str(getattr(module, "__version__", ""))
    if not runtime_satisfies(version, minimum):
        raise RuntimeUnavailable(f"onnxruntime {version or '?'} é mais antigo que {minimum}")
    return module


class DiskLightGlue:
    """Implements the external matcher of georeferencing (vision/correspondences.py)."""

    def __init__(self, models: dict[str, bytes], settings: RunnerSettings, minimum: str):
        ort = onnxruntime(minimum)
        options = ort.SessionOptions()
        options.intra_op_num_threads = settings.threads
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        cpu = ["CPUExecutionProvider"]
        self.version = str(ort.__version__)
        self.settings = settings
        try:
            self._extractor = ort.InferenceSession(models[EXTRACTOR], options, providers=cpu)
            self._matcher = ort.InferenceSession(models[MATCHER], options, providers=cpu)
        except Exception as error:  # the runtime's own errors have no common public base
            raise ModelUnreadable(f"o runtime não leu o modelo: {error}") from error

    def _features(
        self, gray: NDArray[np.uint8], mask: NDArray[np.uint8]
    ) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
        rows, cols = gray.shape
        padded = np.zeros((-(-rows // STRIDE) * STRIDE, -(-cols // STRIDE) * STRIDE), np.float32)
        padded[:rows, :cols] = gray.astype(np.float32) / 255.0
        image = np.ascontiguousarray(np.repeat(padded[None, None], 3, axis=1))
        keypoints, scores, descriptors = self._extractor.run(None, {"image": image})
        xy, score, desc = keypoints[0], scores[0], descriptors[0]
        x, y = xy[:, 0], xy[:, 1]
        inside = (x >= 0) & (y >= 0) & (x < cols) & (y < rows)
        inside[inside] = mask[y[inside], x[inside]] > 0
        xy, score, desc = xy[inside], score[inside], desc[inside]
        order = np.argsort(-score, kind="stable")[: self.settings.max_keypoints]
        return xy[order].astype(np.float32), np.ascontiguousarray(desc[order], np.float32)

    def match(
        self,
        target: NDArray[np.uint8],
        target_mask: NDArray[np.uint8],
        reference: NDArray[np.uint8],
        reference_mask: NDArray[np.uint8],
    ) -> tuple[Points, Points, int, int]:
        a, da = self._features(target, target_mask)
        b, db = self._features(reference, reference_mask)
        if min(len(a), len(b)) == 0:
            empty = np.zeros((0, 2), np.float64)
            return empty, empty, len(a), len(b)
        feeds = {
            "kpts0": _normalised(a, target.shape),
            "kpts1": _normalised(b, reference.shape),
            "desc0": da[None],
            "desc1": db[None],
        }
        pairs = self._matcher.run(None, feeds)[0].astype(np.int64).reshape(-1, 2)
        return (
            a[pairs[:, 0]].astype(np.float64),
            b[pairs[:, 1]].astype(np.float64),
            len(a),
            len(b),
        )


def _normalised(points: NDArray[np.float32], shape: tuple[int, ...]) -> NDArray[np.float32]:
    size = np.array([shape[1], shape[0]], np.float32)
    return np.ascontiguousarray(((points - size / 2) / (size.max() / 2))[None], np.float32)
