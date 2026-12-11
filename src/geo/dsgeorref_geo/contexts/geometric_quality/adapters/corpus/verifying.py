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

With `--masks DIR` (EPIC-050 Lote 4), the folder `ops georef-masks` wrote for this corpus,
an SGV profile 2.1.0 with `useful_area: analysis_mask` measures coverage and samples the
Jacobian on the terrain of each photo's mask (its bounding box) instead of the fixed
band. Profile and folder go together: an analysis_mask profile without --masks, or
--masks with a band profile, is unusable input; a target without its mask, or a mask of
another photo, is a problem for that pair alone. Each row names the mask by SHA-256.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import rasterio

from dsgeorref_geo.contexts.georeferencing.adapters.masking.reading import terrain_box

from ...domain import corpus, sgv
from ...domain.corpus.records import Manifest
from .checking import candidate_document, corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot
from .masking import SUMMARY as MASKS
from .masking import masks_of

OK, PROBLEMS, UNUSABLE = 0, 3, 1
SUMMARY = "verify.json"


def _reference_crs(files: LocalCorpusFiles, path: str) -> str:
    with rasterio.open(files.locate(path)) as src:
        epsg = None if src.crs is None else src.crs.to_epsg()
    if epsg is None:
        raise corpus.CorpusError("referência sem CRS EPSG no cabeçalho")
    return f"EPSG:{epsg}"


def _terrain(
    masks: Mapping[str, Mapping[str, Any]] | None, target_id: str, document: Mapping[str, Any]
) -> tuple[tuple[float, float, float, float] | None, str | None]:
    """The terrain box of the target's mask and the mask's SHA-256 (none without --masks)."""
    if masks is None:
        return None, None
    entry = masks.get(target_id)
    if entry is None:
        raise corpus.CorpusError("alvo sem máscara analítica na pasta de --masks")
    photo = (
        document["target"]["sha256"],
        document["target"]["width"],
        document["target"]["height"],
    )
    box, sha = terrain_box(Path(entry["folder"]), photo)
    if sha != entry["sha256"]:
        raise corpus.CorpusError("máscara diferente da registrada em masks.json")
    return box, sha


def _verify_pair(
    manifest: Manifest,
    pair_id: str,
    folder: Path,
    files: LocalCorpusFiles,
    profile: sgv.SgvProfile,
    masks: Mapping[str, Mapping[str, Any]] | None = None,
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
        terrain, mask_sha = _terrain(masks, target.asset_id, document)
        found = sgv.verify(document, profile, target.gsd_m, crs, None, terrain)
        verdict = sgv.verdict_document(found)
        if mask_sha is not None:
            row["mask_sha256"] = mask_sha
    except (OSError, ValueError, rasterio.errors.RasterioError) as error:
        return {**row, "problem": str(error)}, None  # CorpusError and SgvError are ValueError
    failed = [g["name"] for g in verdict["hard_gates"] if not g["passed"]]
    beyond = [g["name"] for g in verdict["review_gates"] if g["outcome"] != "accept"]
    row |= {"verdict": verdict["verdict"], "failure_class": verdict["failure_class"]}
    return row | {"hard_gates_failed": failed, "review_gates_not_accepted": beyond}, verdict


def _inputs(
    manifest_path: Path, folder: Path, profile_path: Path, masks: Path | None
) -> tuple[Manifest, dict[str, Any], sgv.SgvProfile, dict[str, dict[str, Any]] | None]:
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    run = load(folder / "run.json", "run.json")
    if not isinstance(run, dict) or run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("os candidatos são de outro corpus (corpus_digest)")
    profile = sgv.parse_sgv_profile(load(profile_path, "perfil do SGV"))
    if (profile.useful_area == "analysis_mask") != (masks is not None):
        raise corpus.CorpusError(
            "perfil com useful_area analysis_mask exige --masks, e --masks só vale para ele"
        )
    return manifest, run, profile, None if masks is None else masks_of(masks, manifest)


def verify_file(
    manifest_path: Path,
    folder: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    masks: Path | None = None,
) -> tuple[dict[str, Any], int]:
    try:
        manifest, run, profile, found = _inputs(manifest_path, folder, profile_path, masks)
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
            files = LocalCorpusFiles(base)
            row, verdict = _verify_pair(manifest, pair_id, folder, files, profile, found)
            if verdict is not None:
                _write(out / f"{pair_id}.json", verdict)
            rows.append(row)
        summary = _summary(manifest, run, profile, rows)
        summary["masks_sha256"] = None if masks is None else _sha256(masks / MASKS)
        _write(out / SUMMARY, summary)
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    return summary, OK if summary["ok"] else PROBLEMS


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        "useful_area": profile.useful_area,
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
