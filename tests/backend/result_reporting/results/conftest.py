"""A georeferencing run on disk, as georef-run, georef-verify and georef-provenance leave it,
built from the published examples (EPIC-030 Lote 3). No geo stack: the images are small
byte strings and the documents are the contracts' examples, bound by SHA-256."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACTS = ROOT / "contracts/contexts"
Doc = dict[str, Any]

# pair id -> (target path, how the attempt ended)
IMAGES = {
    "a1-positivo": ("fotos/faixa-a/a1.tif", "accepted"),
    "a2-positivo": ("fotos/faixa-a/a2.tif", "reviewable"),
    "b1-positivo": ("fotos/b1.tif", "rejected"),
    "c1-positivo": ("c1.tif", "failed"),
    "d1-positivo": ("fotos/faixa-d/d1.tif", "missing"),
    "e1-positivo": ("fotos/faixa-e/=e1.tif", "changed"),
    "f1-positivo": ("fotos/f1.tif", "problem"),
}
# A run problem the taxonomy has no code for: f1 is told apart, the lot goes on.
PROBLEM = "sem janela da busca para o alvo"
NEGATIVE = "a1-negativo"


def example(relative: str) -> Doc:
    return json.loads((CONTRACTS / relative).read_text(encoding="utf-8"))


def canonical(document: Any) -> str:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, document: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _candidate(pair_id: str, ending: str) -> Doc:
    name = "homography-candidate-failed" if ending == "failed" else "homography-candidate"
    document = example(
        f"georeferencing/geo/correspondencias-e-homografia/examples/{name}.example.json"
    )
    document["candidate_id"] = pair_id
    return document


def _verdict(candidate: Doc, ending: str) -> Doc:
    verdict = example(
        "geometric_quality/geo/strong-geometric-verifier/examples/sgv-verdict.example.json"
    )
    verdict.update(candidate_id=candidate["candidate_id"], candidate_sha256=canonical(candidate))
    if ending in ("accepted", "reviewable"):
        verdict.update(verdict=ending, failure_class=None)
    else:
        failure = "no_candidate" if ending == "failed" else "insufficient_evidence"
        verdict.update(verdict="rejected", failure_class=failure)
        verdict["hard_gates"][0].update(passed=False)
    return verdict


def _provenance(pair_id: str, files: tuple[Path, Path], image_sha: str, verdict: Doc) -> Doc:
    document = copy.deepcopy(
        example(
            "artifact_provenance/dat/proveniencia-e-lineage-de-artefatos/examples/provenance.example.json"
        )
    )
    document["artifact_set"]["id"] = f"georef-manifest-{pair_id}"
    document["artifact_set"]["items"] = [
        {"name": f"{folder}/{pair_id}.json", "media_type": "application/json", "sha256": sha(f)}
        for folder, f in zip(("candidatos", "vereditos"), files, strict=True)
    ]
    document["inputs"][0]["sha256"] = image_sha
    failed = verdict["failure_class"] == "no_candidate"
    document["outcome"] = {
        "status": "failed" if failed else "succeeded",
        "verdict": {
            "verdict": verdict["verdict"],
            "failure_class": verdict["failure_class"],
            "evidence_sha256": verdict["evidence_digest"],
        },
    }
    return document


def _assets_and_pairs(root: Path) -> tuple[list[Doc], list[Doc]]:
    assets, pairs = [], []
    for pair_id, (path, _) in IMAGES.items():
        data = f"imagem {pair_id}".encode()
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
        asset_id = pair_id.removesuffix("-positivo")
        digest = hashlib.sha256(data).hexdigest()
        assets.append({"asset_id": asset_id, "role": "target", "path": path, "sha256": digest})
        pairs.append({"pair_id": pair_id, "kind": "positive", "target_asset_id": asset_id})
    pairs.append({"pair_id": NEGATIVE, "kind": "negative", "target_asset_id": "a1"})
    return assets, pairs


def build_run(base: Path) -> dict[str, Path]:
    """The corpus root, the manifest and the three folders of a run of the seven images."""
    root, folders = base / "corpus", {k: base / k for k in ("candidatos", "vereditos", "prov")}
    assets, pairs = _assets_and_pairs(root)
    manifest = {"corpus_id": "teste", "storage": {"root_env": "TESTE_ROOT"}}
    manifest.update(assets=assets, pairs=pairs)
    digest, profile = (
        canonical(manifest),
        {
            "profile_id": "classico-teste",
            "profile_version": "0.1.0",
            "sha256": "e" * 64,
        },
    )
    rows = [{"pair_id": NEGATIVE, "kind": "negative", "problem": "fora do lote"}]
    for asset, (pair_id, (_, ending)) in zip(assets, IMAGES.items(), strict=True):
        if ending == "problem":
            rows.append({"pair_id": pair_id, "kind": "positive", "problem": PROBLEM})
            continue
        candidate = _candidate(pair_id, ending)
        verdict = _verdict(candidate, ending)
        files = (
            write(folders["candidatos"] / f"{pair_id}.json", candidate),
            write(folders["vereditos"] / f"{pair_id}.json", verdict),
        )
        name = f"georef-manifest-{pair_id}.json"
        write(folders["prov"] / name, _provenance(pair_id, files, asset["sha256"], verdict))
        rows.append({"pair_id": pair_id, "kind": "positive", "status": candidate["status"]})
    run = {"corpus_digest": digest, "profile": profile, "window_source": "manifest", "pairs": rows}
    write(folders["candidatos"] / "run.json", run)
    sgv = {"profile_id": "sgv-teste", "profile_version": "0.1.0", "sha256": "f" * 64}
    write(folders["vereditos"] / "verify.json", {**run, "run_profile": profile, "sgv_profile": sgv})
    (root / IMAGES["d1-positivo"][0]).unlink()
    (root / IMAGES["e1-positivo"][0]).write_bytes(b"outra imagem")
    return {"root": root, "manifest": write(base / "manifesto.json", manifest), **folders}


@pytest.fixture
def ran(tmp_path: Path) -> dict[str, Path]:
    return build_run(tmp_path)
