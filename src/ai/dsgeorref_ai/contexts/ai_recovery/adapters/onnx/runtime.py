"""ONNX Runtime, the only place that imports it (EPIC-050 Lote 2, EPIC-112 Lote 1): the
sessions of a pack's models, on CPU, built from the bytes whose SHA-256 was just checked."""

from importlib import import_module
from typing import Any

from ...domain import runtime_satisfies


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


def sessions(
    models: dict[str, bytes], names: tuple[str, ...], threads: int, minimum: str
) -> tuple[str, list[Any]]:
    """The runtime's version and one session per named model, in the order of the names."""
    ort = onnxruntime(minimum)
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    cpu = ["CPUExecutionProvider"]
    try:
        built = [ort.InferenceSession(models[name], options, providers=cpu) for name in names]
    except Exception as error:  # the runtime's own errors have no common public base
        raise ModelUnreadable(f"o runtime não leu o modelo: {error}") from error
    return str(ort.__version__), built
