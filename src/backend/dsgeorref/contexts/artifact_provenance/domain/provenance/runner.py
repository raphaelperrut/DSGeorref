"""The runner manifest (REQ-AI-005, EPIC-026 Lote 1): one shape for the classic pipeline
and for models. It records what ran (id, version, kind; for a model, the exact weights by
SHA-256 and their licence), where (device), at which precision, after which preprocessing
steps with their effective parameters, with which seed and which library versions."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import HEX64, IDENT, SEMVER, ProvenanceError, choice, keys, listed, text

RUNNER_KEYS = (
    "runner_id",
    "runner_version",
    "kind",
    "model",
    "device",
    "precision",
    "preprocessing",
    "seed",
    "libraries",
)
KINDS = ("classic", "model")
DEVICES = ("cpu", "cuda", "rocm", "mps")
PRECISIONS = ("fp64", "fp32", "fp16", "bf16", "int8")


@dataclass(frozen=True)
class Model:
    name: str
    version: str
    sha256: str
    license: str


@dataclass(frozen=True)
class Runner:
    runner_id: str
    runner_version: str
    kind: str
    model: Model | None
    device: tuple[str, str | None]
    precision: str
    preprocessing: tuple[tuple[str, Mapping[str, Any]], ...]
    seed: int | None
    libraries: Mapping[str, str]


def _model(record: Any, kind: str, where: str) -> Model | None:
    if (kind == "model") != (record is not None):
        raise ProvenanceError(f"{where}: model existe só (e sempre) quando kind é model")
    if record is None:
        return None
    m = keys(record, ("name", "version", "sha256", "license"), f"{where}.model")
    return Model(
        text(m, "name", where, IDENT),
        text(m, "version", where),
        text(m, "sha256", where, HEX64),
        text(m, "license", where),
    )


def _steps(record: Mapping[str, Any], where: str) -> tuple[tuple[str, Mapping[str, Any]], ...]:
    steps = []
    for item in listed(record, "preprocessing", where):
        step = keys(item, ("step", "params"), f"{where}.preprocessing")
        if not isinstance(step["params"], Mapping):
            raise ProvenanceError(f"{where}.preprocessing: params deve ser um objeto")
        steps.append((text(step, "step", where, IDENT), dict(step["params"])))
    return tuple(steps)


def _libraries(record: Mapping[str, Any], where: str) -> dict[str, str]:
    libraries = record["libraries"]
    if not isinstance(libraries, Mapping) or not libraries:
        raise ProvenanceError(f"{where}: libraries deve listar ao menos uma biblioteca")
    if not all(isinstance(v, str) and v for v in libraries.values()):
        raise ProvenanceError(f"{where}: versões de bibliotecas devem ser texto")
    return dict(libraries)


def parse_runner(record: Any) -> Runner:
    w = "proveniência.activity.runner"
    r = keys(record, RUNNER_KEYS, w)
    kind = choice(r, "kind", KINDS, w)
    device = keys(r["device"], ("kind", "name"), f"{w}.device")
    name = device["name"]
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ProvenanceError(f"{w}.device: name deve ser texto ou null")
    seed = r["seed"]
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        raise ProvenanceError(f"{w}: seed deve ser inteiro ou null")
    return Runner(
        runner_id=text(r, "runner_id", w, IDENT),
        runner_version=text(r, "runner_version", w, SEMVER),
        kind=kind,
        model=_model(r["model"], kind, w),
        device=(choice(device, "kind", DEVICES, f"{w}.device"), name),
        precision=choice(r, "precision", PRECISIONS, w),
        preprocessing=_steps(r, w),
        seed=seed,
        libraries=_libraries(r, w),
    )
