"""EPIC-050 Lote 1 (BC-009, ADR-017, ADR-051, ADR-052): the matcher registry, the ModelPack
manifest 2.0.0 and `ops modelpack-verify`. AI stays optional and opt-in: a pack runs only
when pinned in the registry, licensed, enabled and with every file matching its hash."""

import copy
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.commands import (
    modelpack_verify_file,
)
from dsgeorref_ai.contexts.ai_recovery.domain import (
    PackFile,
    RecoveryError,
    pack_digest,
    parse_manifest,
    parse_registry,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/ai_recovery/ai/registro-de-casadores"
MANIFEST_SCHEMA = ROOT / "contracts/domain/model-pack-manifest.schema.json"
OFFICIAL = ROOT / "infra/ai/matcher-registry.json"
CATALOG = ROOT / "infra/processing-plan/capability-catalog.json"
EXAMPLE_MANIFEST = CONTRACT / "examples/model-pack-manifest.example.json"
EXAMPLE_REGISTRY = CONTRACT / "examples/matcher-registry.example.json"
# The contents of the example pack (fictitious weights, documented in the README).
PACK = {
    "extrator-exemplo.onnx": b"pesos de exemplo do extrator\n",
    "casador-exemplo.onnx": b"pesos de exemplo do casador\n",
}
Doc = dict[str, Any]


def _json(path: Path) -> Doc:
    data: Doc = json.loads(path.read_text(encoding="utf-8"))
    return data


def _pack(folder: Path) -> Path:
    for name, data in PACK.items():
        (folder / name).write_bytes(data)
    return folder


def _write(path: Path, document: Doc) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _verify(tmp_path: Path, manifest: Doc, registry: Doc) -> tuple[Doc, int]:
    folder = tmp_path / "pack"
    folder.mkdir(exist_ok=True)
    _pack(folder)
    return modelpack_verify_file(
        _write(tmp_path / "m.json", manifest), folder, _write(tmp_path / "r.json", registry)
    )


def _failed(report: Doc) -> list[str]:
    return [c["check"] for c in report["checks"] if not c["ok"]]


def test_contracts_examples_and_official_registry(tmp_path: Path) -> None:
    pairs = (
        (MANIFEST_SCHEMA, EXAMPLE_MANIFEST),
        (CONTRACT / "matcher-registry.schema.json", EXAMPLE_REGISTRY),
        (CONTRACT / "matcher-registry.schema.json", OFFICIAL),
        (
            CONTRACT / "modelpack-verification.schema.json",
            CONTRACT / "examples/modelpack-verification.example.json",
        ),
    )
    for schema, document in pairs:
        jsonschema.Draft202012Validator.check_schema(_json(schema))
        jsonschema.validate(_json(document), _json(schema))
    official = parse_registry(_json(OFFICIAL))
    assert [m.matcher_id for m in official.matchers] == ["classico", "disk-lightglue", "loftr"]
    assert [[p.pack_id for p in m.packs] for m in official.matchers] == [
        [],
        ["disk-lightglue-onnx"],
        ["loftr-outdoor-onnx"],
    ]
    # The example report is exactly what the command says about the example pack.
    report, code = modelpack_verify_file(EXAMPLE_MANIFEST, _pack(tmp_path), EXAMPLE_REGISTRY)
    assert code == 0 and report["verdict"] == "usable"
    assert report == _json(CONTRACT / "examples/modelpack-verification.example.json")


def test_every_matcher_is_a_capability_of_the_catalog() -> None:
    """One authority each: the catalog says what a capability is, the registry which
    matcher and packs carry it; a classic matcher is a classic capability, an AI matcher an
    AI one, and every AI capability of the catalog has its matcher."""
    capabilities = {
        f"{c['capability_id']}@{c['capability_version']}": c for c in _json(CATALOG)["capabilities"]
    }
    registry = parse_registry(_json(OFFICIAL))
    for matcher in registry.matchers:
        assert capabilities[matcher.capability]["stage"] == "matching"
        assert capabilities[matcher.capability]["kind"] == matcher.kind
    ai = {ref for ref, c in capabilities.items() if c["kind"] == "ai"}
    assert ai == {m.capability for m in registry.matchers if m.kind == "ai"}
    assert "classic_failure" in capabilities["ia-lightglue@1.0.0"]["preconditions"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["matchers"].pop(0), "precisa de um casador clássico"),
        (lambda r: r["matchers"][0].update(runtime="onnxruntime"), "casador clássico não tem"),
        (lambda r: r["matchers"][1].update(opt_in=False), "é opt-in"),
        (lambda r: r["matchers"][1].update(runtime=None), "declara o runtime"),
        (lambda r: r["matchers"][1].update(capability="classico@1.0.0"), "capability repetido"),
        (
            lambda r: r["matchers"][1]["packs"].append(dict(r["matchers"][1]["packs"][0])),
            "pack repetido",
        ),
        (lambda r: r["matchers"][1]["packs"][0].update(status="retired"), "status deve ser"),
        (lambda r: r.update(extra=1), "campo desconhecido: extra"),
        (lambda r: r["allowed_licenses"].clear(), "allowed_licenses"),
    ],
)
def test_registry_refuses_what_breaks_its_rules(change: Any, message: str) -> None:
    registry = copy.deepcopy(_json(EXAMPLE_REGISTRY))
    change(registry)
    with pytest.raises(RecoveryError, match=message):
        parse_registry(registry)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.update(sha256="0" * 64), "não confere com os arquivos"),
        (lambda m: m.update(signature="assinado"), "signature é null"),
        (lambda m: m["files"][0].update(name="../fora.onnx"), "name fora do formato"),
        (lambda m: m["files"][0].update(url="http://inseguro/x.onnx"), "url fora do formato"),
        (lambda m: m["files"].append(dict(m["files"][0])), "arquivo repetido"),
        (lambda m: m["runtime"].update(engine="torch"), "engine deve ser"),
        (lambda m: m.update(schema_version="1.1.0"), "schema_version deve ser 2.0.0"),
    ],
)
def test_manifest_refuses_what_breaks_its_rules(change: Any, message: str) -> None:
    manifest = copy.deepcopy(_json(EXAMPLE_MANIFEST))
    change(manifest)
    with pytest.raises(RecoveryError, match=message):
        parse_manifest(manifest)


def test_pack_digest_is_canonical() -> None:
    files = parse_manifest(_json(EXAMPLE_MANIFEST)).files
    assert pack_digest(files) == pack_digest(tuple(reversed(files)))  # order does not matter
    other = PackFile(files[0].name, files[0].sha256, files[0].bytes + 1, files[0].url)
    assert pack_digest((other, *files[1:])) != pack_digest(files)  # size does
    moved = PackFile(files[0].name, files[0].sha256, files[0].bytes, "https://outro/x.onnx")
    assert pack_digest((moved, *files[1:])) == pack_digest(files)  # the address does not


def _registry(**pin: Any) -> Doc:
    registry = copy.deepcopy(_json(EXAMPLE_REGISTRY))
    registry["matchers"][1]["packs"][0].update(pin)
    return registry


def _relicensed(spdx: str) -> Doc:
    manifest = copy.deepcopy(_json(EXAMPLE_MANIFEST))
    manifest["license"]["spdx"] = spdx
    return manifest


def test_verify_refuses_and_says_why(tmp_path: Path) -> None:
    manifest = _json(EXAMPLE_MANIFEST)
    cases = [
        (_relicensed("LicenseRef-SuperPoint"), _json(EXAMPLE_REGISTRY), ["license"]),
        (manifest, _registry(status="disabled"), ["status"]),
        (manifest, _registry(sha256="f" * 64), ["pin"]),
        (manifest, _registry(pack_version="2.0.0"), ["pin"]),
        (manifest, _json(OFFICIAL), ["pin"]),  # the example pack is not the official one
        ({**manifest, "matcher_id": "classico"}, _json(EXAMPLE_REGISTRY), ["matcher", "pin"]),
    ]
    for document, registry, failed in cases:
        report, code = _verify(tmp_path, document, registry)
        assert code == 3 and report["verdict"] == "refused" and _failed(report) == failed
        jsonschema.validate(report, _json(CONTRACT / "modelpack-verification.schema.json"))


def test_verify_checks_every_file(tmp_path: Path) -> None:
    folder = _pack(tmp_path)
    (folder / "casador-exemplo.onnx").write_bytes(b"pesos trocados\n")
    (folder / "extrator-exemplo.onnx").unlink()
    report, code = modelpack_verify_file(EXAMPLE_MANIFEST, folder, EXAMPLE_REGISTRY)
    assert code == 3 and _failed(report) == ["files"]
    rows = {row["name"]: row for row in report["files"]}
    assert rows["extrator-exemplo.onnx"]["found_sha256"] is None
    changed = rows["casador-exemplo.onnx"]
    assert changed["found_sha256"] == hashlib.sha256(b"pesos trocados\n").hexdigest()
    assert not changed["ok"]


def test_unusable_and_refused_inputs(tmp_path: Path) -> None:
    folder = _pack(tmp_path)
    assert modelpack_verify_file(tmp_path / "nada.json", folder, EXAMPLE_REGISTRY)[1] == 1
    assert modelpack_verify_file(EXAMPLE_MANIFEST, tmp_path / "nada", EXAMPLE_REGISTRY)[1] == 1
    (tmp_path / "torto.json").write_text("{", encoding="utf-8")
    assert modelpack_verify_file(tmp_path / "torto.json", folder, EXAMPLE_REGISTRY)[1] == 1
    broken = _write(tmp_path / "b.json", {**_json(EXAMPLE_MANIFEST), "sha256": "0" * 64})
    report, code = modelpack_verify_file(broken, folder, EXAMPLE_REGISTRY)
    assert code == 3 and "não confere" in report["problems"][0]


def test_the_cli_verifies_a_pack(tmp_path: Path) -> None:
    folder = _pack(tmp_path)
    argv = ["ops", "modelpack-verify", str(EXAMPLE_MANIFEST), "--dir", str(folder)]
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    assert main.main([*argv, "--registry", str(EXAMPLE_REGISTRY)], env, out, io.StringIO()) == 0
    assert json.loads(out.getvalue())["verdict"] == "usable"
    out = io.StringIO()
    assert main.main([*argv, "--registry", str(OFFICIAL)], env, out, io.StringIO()) == 3
    assert json.loads(out.getvalue())["status"] is None


def test_independent_ai_capability_lifecycle_and_promotion(tmp_path: Path) -> None:
    """REQ-AI-013: each pin has its own lifecycle (provisional, promoted, disabled), a pack
    is versioned by id, version and digest, rolling back is disabling the newer pin, and
    none of it touches the classic matcher, which never has a pack."""
    manifest = _json(EXAMPLE_MANIFEST)
    for status in ("provisional", "promoted"):
        report, code = _verify(tmp_path, manifest, _registry(status=status))
        assert code == 0 and report["verdict"] == "usable", status
    report, code = _verify(tmp_path, manifest, _registry(status="disabled"))
    assert code == 3 and _failed(report) == ["status"]
    # rollback: a newer pin of the same pack is disabled, the older one keeps running
    rolled = _registry(status="promoted")
    newer = {**rolled["matchers"][1]["packs"][0], "pack_version": "1.1.0", "sha256": "e" * 64}
    rolled["matchers"][1]["packs"].append({**newer, "status": "disabled", "note": "rollback"})
    parsed = parse_registry(rolled)
    assert [p.status for p in parsed.matchers[1].packs] == ["promoted", "disabled"]
    assert _verify(tmp_path, manifest, rolled)[1] == 0
    classic = parsed.matchers[0]
    assert classic.kind == "classic" and classic.packs == () and not classic.opt_in
    # the official registry: the DISK + LightGlue pack was promoted by the EPIC-050 benchmark;
    # the LoFTR pack is provisional until the EPIC-112 one
    official = parse_registry(_json(OFFICIAL))
    assert [p.status for m in official.matchers for p in m.packs] == ["promoted", "provisional"]
