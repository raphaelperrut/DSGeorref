"""`dsgeorref ops georef-evaluate MANIFEST --candidates DIR [--root DIR]` (EPIC-023 Lote 5).

Reads the folder `ops georef-run` wrote (its run.json says which pairs ran), checks each
candidate against its contract and against the manifest (same pair, same target and
reference SHA-256), reads the ground truth of the positive pairs with its SHA-256
checked, and prints the evaluation report (domain/corpus/evaluation.py).
Exit 0: report complete; 3: some pair has no usable candidate or ground truth; 1:
unusable manifest, candidate folder or root.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.domain import homography

from ...domain import corpus
from ...domain.corpus.evaluation import evaluate
from ...domain.corpus.gcp import GcpFile, gcp_violations, parse_gcp_set
from ...domain.corpus.records import Manifest
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1


def _candidate(folder: Path, pair_id: str, expected: tuple[str, str]) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((folder / f"{pair_id}.json").read_text(encoding="utf-8"))
    parsed = homography.parse_candidate(document)
    if (
        parsed.candidate_id != pair_id
        or (parsed.target_sha256, parsed.reference_sha256) != expected
    ):
        raise corpus.CorpusError("candidato de outro par ou de outros arquivos")
    return document


def _gcp(files: LocalCorpusFiles, manifest: Manifest, gcp_set_id: str) -> GcpFile:
    entry = next(g for g in manifest.gcp_sets if g.gcp_set_id == gcp_set_id)
    if files.size(entry.path) is None or files.sha256(entry.path) != entry.sha256:
        raise corpus.CorpusError("gabarito ausente ou com SHA-256 diferente do manifesto")
    gcp = parse_gcp_set(files.read_json(entry.path))
    if problems := gcp_violations(gcp):
        raise corpus.CorpusError(problems[0])
    return gcp


def _inputs(
    manifest: Manifest, folder: Path, files: LocalCorpusFiles, ran: list[str]
) -> tuple[dict[str, dict[str, Any]], dict[str, GcpFile], list[str]]:
    sha = {a.asset_id: a.sha256 for a in manifest.assets}
    candidates, gcps, problems = {}, {}, []
    for pair in (p for p in manifest.pairs if p.pair_id in ran):
        try:
            expected = (sha[pair.target_asset_id], sha[pair.reference_asset_id])
            candidates[pair.pair_id] = _candidate(folder, pair.pair_id, expected)
            if pair.gcp_set_id:
                gcps[pair.gcp_set_id] = _gcp(files, manifest, pair.gcp_set_id)
        except (OSError, ValueError) as error:  # CorpusError and GeoreferencingError too
            problems.append(f"{pair.pair_id}: {error}")
    return candidates, gcps, problems


def evaluate_file(
    manifest_path: Path, folder: Path, root: Path | None, env: Mapping[str, str]
) -> tuple[dict[str, Any], int]:
    try:
        manifest = corpus.validate(
            corpus.parse(json.loads(manifest_path.read_text(encoding="utf-8")))
        )
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        if run.get("corpus_digest") != manifest.digest:
            raise corpus.CorpusError("os candidatos são de outro corpus (corpus_digest)")
        ran = [str(r["pair_id"]) for r in run["pairs"]]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    base = root or (Path(env[manifest.root_env]) if env.get(manifest.root_env) else None)
    if base is None or not base.is_dir():
        return {
            "ok": False,
            "problems": [f"raiz do corpus indisponível: use --root ou {manifest.root_env}"],
        }, UNUSABLE
    try:
        candidates, gcps, problems = _inputs(manifest, folder, LocalCorpusFiles(base), ran)
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    report = evaluate(manifest, candidates, gcps, ran)
    report = {"ok": not problems, "profile": run.get("profile"), **report, "problems": problems}
    return report, OK if not problems else PROBLEMS
