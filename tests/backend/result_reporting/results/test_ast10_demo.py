"""EPIC-030 Lote 3: the AST-10 development demonstration of the per-image results
(REQ-EPIC-037), built only from what the repository already records: the corpus manifest,
the file verification, the EPIC-023 and EPIC-024 baselines and the EPIC-026 provenance.
No image enters the repository; the full export runs on the Owner's computer."""

import json
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy
from dsgeorref.contexts.result_reporting.domain import results as rs

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
DEMO = "benchmark-epic-030-resultados.json"
TAXONOMY = official_taxonomy()


def _load(name: str) -> Any:
    return json.loads((CORPUS / name).read_text(encoding="utf-8"))


def _code(status: str, matching: dict[str, Any], verdict: dict[str, Any]) -> str | None:
    if status == "failed":
        entry = TAXONOMY.of("BC-006", matching["failure"])
    elif status == "rejected":
        entry = TAXONOMY.of("BC-007", verdict["failure_class"])
    else:
        return None
    assert entry is not None
    return entry.code


def derive() -> dict[str, Any]:
    """The demonstration, from the recorded files alone."""
    manifest, verified = _load("corpus-manifest.json"), _load("relatorio-verificacao.json")
    matching = {r["pair_id"]: r for r in _load("benchmark-epic-023-dev-classico.json")["pairs"]}
    sgv = _load("benchmark-epic-024-dev-sgv.json")
    provenance = _load("benchmark-epic-026-proveniencia.json")
    sets = {s["artifact_set"]: s["sha256"] for s in provenance["sets"]}
    assets = {a["asset_id"]: a for a in manifest["assets"]}
    pairs = {p["pair_id"]: p for p in manifest["pairs"]}
    assert verified["ok"] and verified["corpus_digest"] == sgv["corpus_digest"]
    rows = []
    for verdict in sgv["pairs"]:
        if verdict["mode"] != "manifesto" or verdict["kind"] != "positive":
            continue
        pair_id = verdict["pair_id"]
        asset = assets[pairs[pair_id]["target_asset_id"]]
        image = rs.image(asset["asset_id"], asset["path"], asset["sha256"])
        failed = matching[pair_id]["status"] == "failed"
        status = rs.decide(failed, verdict["verdict"], verdict["failure_class"])
        rows.append(
            {
                "image": image.document(),
                "attempt": pair_id,
                "status": status,
                "code": _code(status, matching[pair_id], verdict),
                "provenance_sha256": sets[f"georef-manifest-{pair_id}"],
            }
        )
    rows.sort(key=lambda r: r["image"]["relative_path"])
    counts = {s: sum(r["status"] == s for r in rows) for s in rs.STATUSES}
    codes: dict[str, int] = {}
    for row in rows:
        if row["code"] is not None:
            codes[row["code"]] = codes.get(row["code"], 0) + 1
    return {
        "corpus_digest": sgv["corpus_digest"],
        "taxonomy_version": TAXONOMY.version,
        "summary": {"images": len(rows), **counts},
        "codes": dict(sorted(codes.items())),
        "results": rows,
    }


def test_ast10_development_demo_is_derived_from_the_recorded_data() -> None:
    demo = _load(DEMO)
    derived = derive()
    assert {k: demo[k] for k in derived} == derived
    # Every development photo has a result, once; none is accepted today (EPIC-024).
    development = set(_load("corpus-manifest.json")["splits"]["development"]["leakage_groups"])
    targets = {
        a["asset_id"]
        for a in _load("corpus-manifest.json")["assets"]
        if a["role"] == "target" and a["leakage_group"] in development
    }
    assert {r["image"]["id"] for r in demo["results"]} == targets
    assert demo["summary"]["images"] == 15 and demo["summary"]["accepted"] == 0
