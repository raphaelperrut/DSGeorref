"""ONNX Runtime, the only place that imports it (EPIC-050 Lote 2, EPIC-112 Lote 1): the
sessions of a pack's models, built from the bytes whose SHA-256 was just checked.

They run on the CPU, or on an NVIDIA card when `DSGEOREF_AI_DEVICE` is `cuda` (EPIC-101): the
runtime must then be `onnxruntime-gpu` (infra/ai/README.md). A card that was asked for and does
not answer is an error, never a silent return to the CPU, and the runtime's version says where
it ran (`1.26.0+cuda`), so it is in every candidate, report and provenance."""

import os
from importlib import import_module
from pathlib import Path
from typing import Any

from ...domain import runtime_satisfies

DEVICE_VARIABLE = "DSGEOREF_AI_DEVICE"
CUDA = "CUDAExecutionProvider"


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


def device() -> str:
    """Where the models run, as the operator asked: cpu (the default) or cuda."""
    asked = os.environ.get(DEVICE_VARIABLE, "").strip().lower() or "cpu"
    if asked not in ("cpu", "cuda"):
        raise RuntimeUnavailable(f"{DEVICE_VARIABLE} deve ser cpu ou cuda, e não {asked}")
    return asked


class OnCard:
    """A session that gives the card its memory back after each run. The runtime keeps what it
    took, and with images of many sizes it takes more each time, until the card is full and
    works from the computer's memory, ten times slower."""

    def __init__(self, ort: Any, session: Any) -> None:
        self.session, self.options = session, ort.RunOptions()
        self.options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "gpu:0")

    def run(self, names: Any, feeds: Any) -> Any:
        return self.session.run(names, feeds, self.options)


def _find_libraries(ort: Any) -> None:
    """The CUDA libraries installed with the runtime (`nvidia/*/bin` beside it): some are only
    asked for by name in the middle of a run, so the folders go to the search path too."""
    if hasattr(ort, "__file__"):
        beside = Path(ort.__file__).parents[1] / "nvidia"
        folders = [str(f) for f in sorted(beside.glob("*/bin"))]
        known = os.environ.get("PATH", "").split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join([f for f in folders if f not in known] + known)
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()


def _providers(ort: Any, where: str) -> list[Any]:
    if where == "cpu":
        return ["CPUExecutionProvider"]
    _find_libraries(ort)
    if CUDA not in ort.get_available_providers():
        raise RuntimeUnavailable(
            "o ONNX Runtime instalado não usa a placa de vídeo: instale o onnxruntime-gpu "
            "(ver infra/ai/README.md)"
        )
    # the sizes of the images vary: no exhaustive search of convolutions for each new one
    settings = {
        "cudnn_conv_algo_search": "HEURISTIC",
        "cudnn_conv_use_max_workspace": "0",
        "arena_extend_strategy": "kSameAsRequested",
    }
    return [(CUDA, settings), "CPUExecutionProvider"]


def sessions(
    models: dict[str, bytes],
    names: tuple[str, ...],
    threads: int,
    minimum: str,
    steady: bool = False,
) -> tuple[str, list[Any]]:
    """The runtime's version and one session per named model, in the order of the names.
    `steady`: what they are given always has the same size, so on a card they keep their memory."""
    ort = onnxruntime(minimum)
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    where = device()
    providers = _providers(ort, where)
    try:
        built = [ort.InferenceSession(models[n], options, providers=providers) for n in names]
    except Exception as error:  # the runtime's own errors have no common public base
        raise ModelUnreadable(f"o runtime não leu o modelo: {error}") from error
    if where == "cuda" and any(s.get_providers()[0] != CUDA for s in built):
        raise RuntimeUnavailable(
            "a placa de vídeo não respondeu ao ONNX Runtime: confira o driver da NVIDIA e o CUDA "
            "que o onnxruntime-gpu pede (ver infra/ai/README.md)"
        )
    for session in built:  # the runtime goes back to the CPU by itself, and only prints it
        session.disable_fallback()
    if where == "cpu":
        return str(ort.__version__), built
    kept = built if steady else [OnCard(ort, session) for session in built]
    return f"{ort.__version__}+cuda", kept
