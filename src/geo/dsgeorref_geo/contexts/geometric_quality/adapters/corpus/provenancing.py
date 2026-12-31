"""`dsgeorref ops georef-provenance MANIFEST --candidates DIR --verdicts DIR --out DIR
[--project ID] [--retention project|pinned]` (EPIC-026 Lote 3, REQ-ART-001, REQ-AI-005).

Writes one provenance document (BC-013 contract 1.0.0) per pair `ops georef-run` ran, in
`OUT/provenance/`, and the corpus assets the documents cite in `OUT/assets.json`, ready
for `ops provenance-check`:
- artifact set `georef-<window source>-<pair>`: the candidate and the verdict files, by
  the SHA-256 of their bytes;
- inputs: the target and the reference as corpus assets (manifest SHA-256), and, for
  search windows, the search candidates file as an external source, and, for a run with
  `--masks` (EPIC-045 Lote 2), the target's analysis mask by SHA-256 and, for a corrected
  mask (Lote 3), every correction that made it, in order;
- activity `georeference`, with the pair's start and end from run.json and the classic
  runner manifest (the run's, with the candidate's own seed and libraries);
- policies: the matching profile and the SGV profile, by SHA-256;
- outcome: succeeded or failed as the candidate, with the SGV verdict.
The verdicts must be the ones `ops georef-verify` wrote for this very run. A run without
timing or runner manifest (written before EPIC-026) is refused: run it again.
Exit 0 written; 3 some pair could not be described (nothing written); 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import corpus, sgv
from .checking import load

OK, PROBLEMS, UNUSABLE = 0, 3, 1
JSON = "application/json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ref(profile: Mapping[str, Any]) -> dict[str, str]:
    return {k: profile[k] for k in ("profile_id", "profile_version", "sha256")}


def _mask_input(run: Mapping[str, Any], pair_id: str, target: str) -> list[dict[str, Any]]:
    """The analysis mask the pair's features came from (EPIC-045 Lote 2), if any."""
    row: Mapping[str, Any] = next((r for r in run["pairs"] if r["pair_id"] == pair_id), {})
    if "mask" not in row:
        return []
    sha = row["mask"]["sha256"]
    found = [
        {
            "role": "analysis_mask",
            "name": f"{target}/analysis-mask.json",
            "sha256": sha,
            "origin": {"kind": "external", "id": f"georef-masks:{sha}"},
        }
    ]
    for n, correction in enumerate(row["mask"].get("corrections", []), start=1):
        found.append(
            {
                "role": "mask_correction",
                "name": f"{target}/correction-{n}.json",
                "sha256": correction,
                "origin": {"kind": "external", "id": f"mask-correct:{correction}"},
            }
        )
    return found


def _inputs(
    manifest: corpus.Manifest, pair_id: str, run: Mapping[str, Any]
) -> list[dict[str, Any]]:
    pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
    assets = {a.asset_id: a for a in manifest.assets}
    out = []
    for role, asset_id in (
        ("target", pair.target_asset_id),
        ("reference", pair.reference_asset_id),
    ):
        asset = assets[asset_id]
        out.append(
            {
                "role": role,
                "name": Path(asset.path).name,
                "sha256": asset.sha256,
                "origin": {"kind": "asset", "id": asset.asset_id},
            }
        )
    out += _mask_input(run, pair_id, pair.target_asset_id)
    if run["window_source"] == "search":
        sha = run["search_sha256"]
        out.append(
            {
                "role": "search_windows",
                "name": "candidates.json",
                "sha256": sha,
                "origin": {"kind": "external", "id": f"georef-search:{sha}"},
            }
        )
    return out


def _policies(run: Mapping[str, Any], verdict: Mapping[str, Any]) -> list[dict[str, Any]]:
    matching, sgv = run["profile"], verdict["profile"]
    return [
        {
            "kind": "matching_profile",
            "id": matching["profile_id"],
            "version": matching["profile_version"],
            "sha256": matching["sha256"],
        },
        {
            "kind": "sgv_profile",
            "id": sgv["profile_id"],
            "version": sgv["profile_version"],
            "sha256": sgv["sha256"],
        },
    ]


def _outcome(candidate: Mapping[str, Any], verdict: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "status": "succeeded" if candidate["status"] == "estimated" else "failed",
        "verdict": {
            "verdict": verdict["verdict"],
            "failure_class": verdict["failure_class"],
            "evidence_sha256": verdict["evidence_digest"],
        },
    }


def _document(
    manifest: corpus.Manifest,
    row: Mapping[str, Any],
    folders: tuple[Path, Path],
    run: Mapping[str, Any],
    context: Mapping[str, Any],
) -> dict[str, Any]:
    pair_id = row["pair_id"]
    paths = (folders[0] / f"{pair_id}.json", folders[1] / f"{pair_id}.json")
    candidate, verdict = load(paths[0], "candidato"), load(paths[1], "veredito")
    if verdict["candidate_sha256"] != sgv.digest(candidate):
        raise corpus.CorpusError(f"{pair_id}: o veredito é de outro candidato")
    determinism = candidate["determinism"]
    # the candidate names the libraries of the images; the run, also the one of the AI
    libraries = {**run["runner"]["libraries"], **determinism["libraries"]}
    runner = {**run["runner"], "seed": determinism["seed"], "libraries": libraries}
    items = [
        {"name": f"{folder}/{pair_id}.json", "media_type": JSON, "sha256": _sha(path)}
        for folder, path in zip(("candidatos", "vereditos"), paths, strict=True)
    ]
    return {
        "schema_version": "1.0.0",
        "artifact_set": {
            "id": f"georef-{run['window_source']}-{pair_id}",
            "project": context["project"],
            "retention": context["retention"],
            "items": items,
        },
        "inputs": _inputs(manifest, pair_id, run),
        "activity": {
            "operation": "georeference",
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "runner": runner,
            "job": None,
        },
        "policies": _policies(run, verdict),
        "outcome": _outcome(candidate, verdict),
    }


def _open(
    manifest_path: Path, folders: tuple[Path, Path]
) -> tuple[corpus.Manifest, dict[str, Any]]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folders[0] / "run.json", "run.json")
    summary = load(folders[1] / "verify.json", "verify.json")
    if (
        run.get("corpus_digest") != manifest.digest
        or summary.get("corpus_digest") != manifest.digest
    ):
        raise corpus.CorpusError("candidatos ou vereditos de outro corpus (corpus_digest)")
    if summary.get("run_profile") != run.get("profile"):
        raise corpus.CorpusError("os vereditos são de outra rodada (perfil de matching)")
    if "runner" not in run or any(
        "started_at" not in r for r in run["pairs"] if "problem" not in r
    ):
        raise corpus.CorpusError(
            "rodada sem horários ou manifesto do executor: refaça o georef-run"
        )
    return manifest, run


def provenance_file(
    manifest_path: Path, folders: tuple[Path, Path], out: Path, context: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`folders`: candidates and verdicts; `context`: project (default: corpus id), retention."""
    try:
        manifest, run = _open(manifest_path, folders)
    except (ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    context = {
        "project": context.get("project") or manifest.corpus_id,
        "retention": context.get("retention") or "project",
    }
    try:
        documents = [
            _document(manifest, row, folders, run, context)
            for row in run["pairs"]
            if "problem" not in row
        ]
        (out / "provenance").mkdir(parents=True, exist_ok=True)
        for document in documents:
            name = document["artifact_set"]["id"]
            (out / "provenance" / f"{name}.json").write_text(
                json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        assets = [
            {"id": a.asset_id, "project": context["project"], "sha256": a.sha256}
            for a in manifest.assets
        ]
        (out / "assets.json").write_text(
            json.dumps({"schema_version": "1.0.0", "assets": assets}, indent=1) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
        return {"ok": False, "problems": [f"proveniência não gravada: {error}"]}, PROBLEMS
    skipped = [r["pair_id"] for r in run["pairs"] if "problem" in r]
    return {
        "ok": True,
        "documents": len(documents),
        "project": context["project"],
        "folder": str(out / "provenance"),
        "assets": str(out / "assets.json"),
        "skipped_pairs_with_problems": skipped,
    }, OK
