"""`dsgeorref ops georef-verify MANIFEST --candidates DIR --sgv-profile FILE --out DIR
[--root DIR]` (EPIC-024 Lote 4): the Strong Geometric Verifier over a georef-run folder.

For every pair `ops georef-run` ran (its run.json, bound to the corpus digest), the
candidate is checked against its contract and the manifest (same pair, same target and
reference SHA-256), and `sgv.verify` decides it with the target's approximate GSD from the
manifest and the CRS read from the reference file header under the corpus root. The
context is the candidate's own window grown by half a window (the declared prior is not
read here). One sgv-verdict per pair goes to `--out`, plus `verify.json`, the printed
summary, which names the run, the SGV profile and the verifier version.
Exit 0: every pair has a verdict (rejected is a result); 3: some pair could not be
verified; 1: unusable manifest, run, SGV profile, root or output folder.
`read_verdicts` gives georef-evaluate the verdicts back, each tied to its candidate.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import rasterio

from ...domain import corpus, sgv
from ...domain.corpus.records import Manifest
from .checking import candidate_document, corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1
SUMMARY = "verify.json"


def _reference_crs(files: LocalCorpusFiles, path: str) -> str:
    with rasterio.open(files.locate(path)) as src:
        epsg = None if src.crs is None else src.crs.to_epsg()
    if epsg is None:
        raise corpus.CorpusError("referência sem CRS EPSG no cabeçalho")
    return f"EPSG:{epsg}"


def _verify_pair(
    manifest: Manifest, pair_id: str, folder: Path, files: LocalCorpusFiles, profile: sgv.SgvProfile
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    pair = next(p for p in manifest.pairs if p.pair_id == pair_id)
    row: dict[str, Any] = {"pair_id": pair_id, "kind": pair.kind}
    assets = {a.asset_id: a for a in manifest.assets}
    target, reference = assets[pair.target_asset_id], assets[pair.reference_asset_id]
    try:
        document = candidate_document(folder, pair_id, (target.sha256, reference.sha256))
        if target.gsd_m is None:
            raise corpus.CorpusError("alvo sem gsd_m")
        crs = _reference_crs(files, reference.path)
        verdict = sgv.verdict_document(sgv.verify(document, profile, target.gsd_m, crs))
    except (OSError, ValueError, rasterio.errors.RasterioError) as error:
        return {**row, "problem": str(error)}, None  # CorpusError and SgvError are ValueError
    failed = [g["name"] for g in verdict["hard_gates"] if not g["passed"]]
    beyond = [g["name"] for g in verdict["review_gates"] if g["outcome"] != "accept"]
    row |= {"verdict": verdict["verdict"], "failure_class": verdict["failure_class"]}
    return row | {"hard_gates_failed": failed, "review_gates_not_accepted": beyond}, verdict


def _inputs(
    manifest_path: Path, folder: Path, profile_path: Path
) -> tuple[Manifest, dict[str, Any], sgv.SgvProfile]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folder / "run.json", "run.json")
    if not isinstance(run, dict) or run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("os candidatos são de outro corpus (corpus_digest)")
    return manifest, run, sgv.parse_sgv_profile(load(profile_path, "perfil do SGV"))


def verify_file(
    manifest_path: Path,
    folder: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
) -> tuple[dict[str, Any], int]:
    try:
        manifest, run, profile = _inputs(manifest_path, folder, profile_path)
        ran = [str(r["pair_id"]) for r in run["pairs"]]
        if out.resolve() == folder.resolve():
            raise corpus.CorpusError("--out deve ser outra pasta que --candidates")
    except (ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        problem = f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    try:
        out.mkdir(parents=True, exist_ok=True)
        rows = []
        for pair_id in ran:
            row, verdict = _verify_pair(manifest, pair_id, folder, LocalCorpusFiles(base), profile)
            if verdict is not None:
                _write(out / f"{pair_id}.json", verdict)
            rows.append(row)
        summary = _summary(manifest, run, profile, rows)
        _write(out / SUMMARY, summary)
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    return summary, OK if summary["ok"] else PROBLEMS


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _summary(
    manifest: Manifest, run: Mapping[str, Any], profile: sgv.SgvProfile, rows: list[dict[str, Any]]
) -> dict[str, Any]:
    count = {v: sum(r.get("verdict") == v for r in rows) for v in sgv.VERDICTS}
    problems = sum("problem" in r for r in rows)
    return {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "run_profile": run.get("profile"),
        "sgv_profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "verifier_version": sgv.VERIFIER_VERSION,
        "pairs": rows,
        **count,
        "negatives_accepted": sum(
            r["kind"] == "negative" and r.get("verdict") == "accepted" for r in rows
        ),
        "problems": problems,
    }


def read_verdicts(
    folder: Path, run: Mapping[str, Any], candidates: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, tuple[str, str | None]], dict[str, Any], list[str]]:
    """Each candidate's verdict, refused unless bound to that very candidate and run."""
    summary = load(folder / SUMMARY, "verify.json")
    if not isinstance(summary, dict) or summary.get("corpus_digest") != run.get("corpus_digest"):
        raise corpus.CorpusError("os vereditos são de outro corpus (corpus_digest)")
    if summary.get("run_profile") != run.get("profile"):
        raise corpus.CorpusError("os vereditos são de outra rodada (perfil do georef-run)")
    verdicts, problems = {}, []
    for pair_id, document in candidates.items():
        try:
            estimated = document["status"] == "estimated"
            read = sgv.parse_verdict(load(folder / f"{pair_id}.json", "veredito"), estimated)
            if read.candidate_sha256 != sgv.digest(document) or read.candidate_id != pair_id:
                raise corpus.CorpusError("veredito de outro candidato")
            verdicts[pair_id] = (read.verdict, read.failure_class)
        except ValueError as error:
            problems.append(f"{pair_id}: {error}")
    return verdicts, summary, problems
