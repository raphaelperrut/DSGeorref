"""DISK + LightGlue on ONNX Runtime (EPIC-050 Lote 2, ADR-052, REQ-AI-005).

The pack has two models, both from LightGlue-ONNX v1.0.0: `disk.onnx` (the DISK
extractor, any image size) and `disk_lightglue_fused_cpu.onnx` (LightGlue trained on DISK
features, fused for CPU). The sessions are built from the very bytes whose SHA-256 was
just checked (loading.py), never from a path read again later.

For each pair of working images:
1. each image goes to DISK in tiles (tiling.py), as RGB float32 in [0, 1], each tile
   padded with zeros to a multiple of 16 (DISK's own stride): memory stays bounded
   whatever the size of the reference window;
2. keypoints outside the image or the mask are dropped, and the `max_keypoints` budget
   is spread over the tiles by their share of the mask, the strongest of each tile kept;
3. LightGlue gets the keypoints normalised as in LightGlue-ONNX (centred on the image,
   divided by half its longest side) and the descriptors, and returns index pairs.

A failure of the runtime on one pair (out of memory, say) is that pair's problem
(`ExternalMatcherFailed`), never a crash of the whole batch.

ONNX Runtime is imported only here, and only when a runner is built.
"""

from importlib import import_module
from typing import Any

import numpy as np
from dsgeorref_geo.contexts.georeferencing.domain.homography import ExternalMatcherFailed
from numpy.typing import NDArray

from ...domain import RunnerSettings, runtime_satisfies
from .tiling import tiled_features

EXTRACTOR = "disk.onnx"
MATCHER = "disk_lightglue_fused_cpu.onnx"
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
        def extract(image: NDArray[np.float32]) -> Any:
            keypoints, scores, descriptors = self._extractor.run(None, {"image": image})
            return keypoints[0], scores[0], descriptors[0]

        return tiled_features(gray, mask, extract, self.settings.max_keypoints)

    def match(
        self,
        target: NDArray[np.uint8],
        target_mask: NDArray[np.uint8],
        reference: NDArray[np.uint8],
        reference_mask: NDArray[np.uint8],
    ) -> tuple[Points, Points, int, int]:
        try:
            return self._match(target, target_mask, reference, reference_mask)
        except ExternalMatcherFailed:
            raise
        except Exception as error:  # out of memory or the runtime's own failure, one pair
            raise ExternalMatcherFailed(f"o casador de IA falhou neste par: {error}") from error

    def _match(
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
