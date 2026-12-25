"""EPIC-050 Lote 2 (ADR-052, REQ-AI-005, REQ-SDR-003): the DISK + LightGlue runner is built
only from a verified pack, only from the bytes that were hashed, and only when ONNX Runtime
is installed; `ops modelpack-probe` says whether it runs, and runs the same way twice.

ONNX Runtime and the weights are optional: the real probe runs only where both are
present (DSGEOREF_MODELPACK_DIR names the folder with the two files of the official pack;
the weights never enter the repository). Everything else runs everywhere."""

import hashlib
import io
import json
import os
from importlib import import_module
from pathlib import Path
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks import probing
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.probing import modelpack_probe_file
from dsgeorref_ai.contexts.ai_recovery.adapters.onnx import disk_lightglue, runtime
from dsgeorref_ai.contexts.ai_recovery.domain import (
    PackFile,
    RecoveryError,
    RunnerSettings,
    pack_digest,
    parse_manifest,
    parse_registry,
    runtime_satisfies,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/ai_recovery/ai/registro-de-casadores"
OFFICIAL = ROOT / "infra/ai/matcher-registry.json"
PACK = ROOT / "infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json"
PROBE_SCHEMA = CONTRACT / "modelpack-probe.schema.json"
WEIGHTS = os.environ.get("DSGEOREF_MODELPACK_DIR")
Doc = dict[str, Any]


def _json(path: Path) -> Doc:
    data: Doc = json.loads(path.read_text(encoding="utf-8"))
    return data


def _fake_pack(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A pack with the runner's two file names but junk bytes, pinned in a registry."""
    folder = tmp_path / "pack"
    folder.mkdir()
    files = []
    for name in (disk_lightglue.EXTRACTOR, disk_lightglue.MATCHER):
        data = f"não é um modelo: {name}\n".encode()
        (folder / name).write_bytes(data)
        url = f"https://example.org/{name}"
        files.append(
            {
                "name": name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "url": url,
            }
        )
    manifest = {**_json(PACK), "files": files}
    manifest["sha256"] = pack_digest(tuple(PackFile(**f) for f in files))
    registry = _json(OFFICIAL)
    registry["matchers"][1]["packs"][0]["sha256"] = manifest["sha256"]
    (tmp_path / "m.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "r.json").write_text(json.dumps(registry), encoding="utf-8")
    return tmp_path / "m.json", folder, tmp_path / "r.json"


def test_the_official_pack_is_pinned_promoted() -> None:
    pack = parse_manifest(_json(PACK))
    registry = parse_registry(_json(OFFICIAL))
    pin = registry.matcher("disk-lightglue").pin(pack.pack_id, pack.version)  # type: ignore[union-attr]
    assert pin is not None and pin.sha256 == pack.sha256 and pin.status == "promoted"
    assert {f.name for f in pack.files} == {disk_lightglue.EXTRACTOR, disk_lightglue.MATCHER}
    assert pack.license_spdx == "Apache-2.0" and pack.runtime == "onnxruntime"
    assert all(
        f.url.startswith("https://github.com/fabio-sim/LightGlue-ONNX/releases/download/v1.0.0/")
        for f in pack.files
    )


def test_runner_settings_and_runtime_versions() -> None:
    assert RunnerSettings() == RunnerSettings(4096, 1)
    for bad in ({"max_keypoints": 10}, {"threads": 0}, {"threads": 65}):
        with pytest.raises(RecoveryError):
            RunnerSettings(**bad)
    assert runtime_satisfies("1.32.0", "1.16.0") and runtime_satisfies("1.16.0", "1.16.0")
    assert not runtime_satisfies("1.15.9", "1.16.0") and not runtime_satisfies("dev", "1.16.0")
    assert runtime_satisfies("1.20.1+cpu", "1.16.0")


def test_without_onnx_runtime_the_probe_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(name: str) -> Any:
        if name == "onnxruntime":
            raise ImportError(name)
        return import_module(name)

    monkeypatch.setattr(runtime, "import_module", missing)
    report, code = modelpack_probe_file(*_fake_pack(tmp_path))
    assert code == 1 and "não está instalado" in report["problems"][0]


def test_an_old_runtime_is_refused_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Old:
        __version__ = "1.15.0"

    monkeypatch.setattr(runtime, "import_module", lambda name: Old())
    report, code = modelpack_probe_file(*_fake_pack(tmp_path))
    assert code == 1 and "mais antigo que 1.16.0" in report["problems"][0]


def test_a_pack_that_fails_verification_never_builds_a_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[str] = []
    monkeypatch.setattr(runtime, "import_module", lambda name: built.append(name))
    manifest, folder, registry = _fake_pack(tmp_path)
    (folder / disk_lightglue.MATCHER).write_bytes(b"trocado depois de pinado\n")
    report, code = modelpack_probe_file(manifest, folder, registry)
    assert code == 3 and "files" in report["problems"][0] and not built
    assert report["verification"]["verdict"] == "refused"
    example = CONTRACT / "examples/model-pack-manifest.example.json"  # no runner for its files
    found = modelpack_probe_file(
        example, folder, CONTRACT / "examples/matcher-registry.example.json"
    )
    assert found[1] == 3 and not built


def test_bytes_the_runtime_cannot_read_are_a_refused_pack(tmp_path: Path) -> None:
    pytest.importorskip("onnxruntime")
    report, code = modelpack_probe_file(*_fake_pack(tmp_path))
    assert code == 3 and "não leu o modelo" in report["problems"][0]


def test_the_cli_takes_the_probe_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        runtime, "import_module", lambda name: (_ for _ in ()).throw(ImportError(name))
    )
    manifest, folder, registry = _fake_pack(tmp_path)
    argv = [
        "ops",
        "modelpack-probe",
        str(manifest),
        "--dir",
        str(folder),
        "--registry",
        str(registry),
    ]
    out = io.StringIO()
    code = main.main(
        [*argv, "--keypoints", "1024", "--threads", "2"],
        {"DSGEOREF_LANGUAGE": "pt-BR"},
        out,
        io.StringIO(),
    )
    assert code == 1 and json.loads(out.getvalue())["ok"] is False
    out = io.StringIO()
    assert main.main([*argv, "--keypoints", "8"], {}, out, io.StringIO()) == 3  # out of budget


@pytest.mark.skipif(
    not WEIGHTS, reason="sem DSGEOREF_MODELPACK_DIR: os pesos não ficam no repositório"
)
def test_the_official_pack_runs_the_same_way_twice() -> None:
    pytest.importorskip("onnxruntime")
    report, code = modelpack_probe_file(PACK, Path(str(WEIGHTS)), OFFICIAL)
    jsonschema.validate(report, _json(PROBE_SCHEMA))
    assert code == 0 and report["repeatable"] and report["matches"] >= 50
    assert report["corner_error_px"] <= 2.0


def test_the_probe_contract_and_example() -> None:
    schema = _json(PROBE_SCHEMA)
    jsonschema.Draft202012Validator.check_schema(schema)
    example = _json(CONTRACT / "examples/modelpack-probe.example.json")
    jsonschema.validate(example, schema)
    assert example["matcher"]["pack_sha256"] == parse_manifest(_json(PACK)).sha256


class _Runtime:
    """onnxruntime-gpu in a machine whose card answers, or not."""

    __version__ = "1.26.0"

    def __init__(self, installed: bool, answers: bool) -> None:
        self.installed, self.answers = installed, answers
        self.asked: list[Any] = []
        self.kept: list[int] = []  # the sessions that may not go back to the processor

    class SessionOptions:
        pass

    class RunOptions:
        def add_run_config_entry(self, key: str, value: str) -> None:
            self.told = (key, value)

    def get_available_providers(self) -> list[str]:
        return (
            [runtime.CUDA, "CPUExecutionProvider"] if self.installed else ["CPUExecutionProvider"]
        )

    def InferenceSession(self, data: bytes, options: Any, providers: list[Any]) -> Any:
        self.asked.append(providers)
        used = [p if isinstance(p, str) else p[0] for p in providers]
        kept = used if self.answers else used[-1:]
        told = {
            "get_providers": lambda _: kept,
            "disable_fallback": lambda _: self.kept.append(1),
            "run": lambda _, names, feeds, options=None: options,
        }
        return type("Session", (), told)()


def test_the_models_run_on_the_card_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    def start(module: _Runtime, where: str | None) -> tuple[str, list[Any]]:
        monkeypatch.setattr(runtime, "import_module", lambda name: module)
        if where is None:
            monkeypatch.delenv(runtime.DEVICE_VARIABLE, raising=False)
        else:
            monkeypatch.setenv(runtime.DEVICE_VARIABLE, where)
        return runtime.sessions({"m": b""}, ("m",), 1, "1.16.0")

    card = _Runtime(installed=True, answers=True)
    assert start(card, None)[0] == "1.26.0" and card.asked == [["CPUExecutionProvider"]]
    assert start(card, "cuda")[0] == "1.26.0+cuda" and card.asked[-1][0][0] == runtime.CUDA
    assert len(card.kept) == 2
    # the card gets its memory back after each run
    (session,) = start(card, "cuda")[1]
    assert session.run(None, {}).told == ("memory.enable_memory_arena_shrinkage", "gpu:0")
    # never a silent return to the processor
    with pytest.raises(runtime.RuntimeUnavailable, match="onnxruntime-gpu"):
        start(_Runtime(installed=False, answers=True), "cuda")
    with pytest.raises(runtime.RuntimeUnavailable, match="driver"):
        start(_Runtime(installed=True, answers=False), "cuda")
    with pytest.raises(runtime.RuntimeUnavailable, match="cpu ou cuda"):
        start(card, "vulkan")


def test_on_the_card_a_match_at_the_limit_may_come_and_go() -> None:
    first, _ = probing.scene()
    rows, cols = np.nonzero(np.ones(first.shape, bool)[::16, ::16])
    a = np.stack([cols, rows], 1) * 16.0
    b = cv2.perspectiveTransform(a.reshape(-1, 1, 2), probing.WARP).reshape(-1, 2)

    class Runner:
        settings = RunnerSettings()

        def __init__(self, version: str, lost: int) -> None:
            self.version, self.lost, self.runs = version, lost, 0

        def match(self, *_: Any) -> tuple[Any, Any, int, int]:
            self.runs += 1
            keep = len(a) - (self.lost if self.runs == 2 else 0)
            return a[:keep], b[:keep], len(a), len(a)

    assert probing.probe(Runner("1.26.0+cuda", 3))["passed"]
    assert not probing.probe(Runner("1.26.0+cuda", len(a) // 10))["passed"]
    assert not probing.probe(Runner("1.26.0", 3))["passed"]  # the processor repeats itself
