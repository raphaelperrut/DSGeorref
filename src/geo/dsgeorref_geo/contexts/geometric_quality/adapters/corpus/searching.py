"""`dsgeorref ops georef-search MANIFEST --profile FILE --out DIR --sheet SYSTEM:CODE
[--root DIR] [--pair ID ...]` (EPIC-022 Lote 3).

Builds a BC-005 search request from a corpus: every target of the chosen pairs (sizes
read from the file header, GSD from the manifest), every reference (CRS and extent read
from the file, usable for localization and matching), all with the same sheet prior.
Checks each file's SHA-256 once, runs the probable search with the files at hand and the
national MI table, and writes request.json, candidates.json (reference-candidate-set) and
search.json, the summary bound to the corpus digest (`ops georef-run --search DIR` reads
it). Exit 0: every target got a result (a coded refusal is a result); 3: some file is
missing or changed; 1: unusable manifest, profile, sheet, root or output folder.
"""

import json
import re
import warnings
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import rasterio
from rasterio.errors import NotGeoreferencedWarning

from dsgeorref_geo.contexts.reference_discovery.adapters.searching import search
from dsgeorref_geo.contexts.reference_discovery.adapters.sheet_table import national_sheet_table
from dsgeorref_geo.contexts.reference_discovery.domain import search as rd

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest
from .checking import Checked, corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1
SHEET = re.compile(r"^(INOM|MI):(.+)$")


def _target(asset: Asset, path: Path, prior: dict[str, str]) -> dict[str, Any]:
    if asset.gsd_m is None:
        raise corpus.CorpusError(f"{asset.asset_id}: alvo sem gsd_m")
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path) as src,
    ):
        width, height = src.width, src.height
    return {
        "target_id": asset.asset_id,
        "sha256": asset.sha256,
        "width": width,
        "height": height,
        "gsd_m": asset.gsd_m,
        "prior": prior,
    }


def _reference(asset: Asset, path: Path) -> dict[str, Any]:
    with rasterio.open(path) as src:
        epsg = src.crs.to_epsg() if src.crs else None
        if epsg is None:
            raise corpus.CorpusError(f"{asset.asset_id}: referência sem CRS EPSG")
        left, bottom, right, top = src.bounds
        gsd = abs(src.transform.a)
    return {
        "asset_id": asset.asset_id,
        "sha256": asset.sha256,
        "crs": f"EPSG:{epsg}",
        "bounds": [left, bottom, right, top],
        "gsd_m": gsd,
        "uses": ["localization", "matching"],
    }


def _request(
    manifest: Manifest, wanted: Iterable[str], prior: dict[str, str], root: Path, checked: Checked
) -> tuple[dict[str, Any], dict[str, Path], list[str]]:
    wanted = list(wanted)
    if unknown := sorted(set(wanted) - {p.pair_id for p in manifest.pairs}):
        raise corpus.CorpusError(f"par inexistente no corpus: {', '.join(unknown)}")
    pairs = [p for p in manifest.pairs if not wanted or p.pair_id in wanted]
    assets = {a.asset_id: a for a in manifest.assets}
    targets = list(dict.fromkeys(p.target_asset_id for p in pairs))
    references = list(dict.fromkeys(p.reference_asset_id for p in pairs))
    files, problems, entries, refs = {}, [], [], []
    for asset_id in targets + references:
        if not checked.ok(assets[asset_id]):
            problems.append(f"{asset_id}: arquivo ausente ou com SHA-256 diferente do manifesto")
            continue
        files[asset_id] = root / assets[asset_id].path
        if asset_id in targets:
            entries.append(_target(assets[asset_id], files[asset_id], prior))
        else:
            refs.append(_reference(assets[asset_id], files[asset_id]))
    document = {
        "schema_version": "1.0.0",
        "request_id": f"busca-{manifest.corpus_id}",
        "targets": entries,
        "references": refs,
    }
    return document, files, problems


def _row(result: rd.TargetResult) -> dict[str, Any]:
    first = result.candidates[0] if result.candidates else None
    loc = result.localization
    return {
        "target_id": result.target_id,
        "status": result.status,
        "refusal": None if result.refusal is None else result.refusal[0],
        "localization_inliers": None if loc is None else loc.inliers,
        "localization_note": result.localization_note,
        "first_source": None if first is None else first.source,
        "windows": len(result.candidates),
        "truncated": result.truncated,
        "seconds": result.budget[3],
    }


def search_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    sheet: str,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
) -> tuple[dict[str, Any], int]:
    found = SHEET.match(sheet.strip())
    if found is None:
        return {
            "ok": False,
            "problems": ["--sheet deve ser MI:<número> ou INOM:<código>"],
        }, UNUSABLE
    prior = {"kind": "sheet", "system": found.group(1), "code": found.group(2)}
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        profile = rd.parse_search_profile(load(profile_path, "perfil de busca"))
    except (corpus.CorpusError, rd.SearchError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        return {
            "ok": False,
            "problems": [f"raiz do corpus indisponível: use --root ou {manifest.root_env}"],
        }, UNUSABLE
    try:
        document, files, problems = _request(
            manifest, pairs, prior, base.resolve(), Checked(LocalCorpusFiles(base))
        )
        if problems and not (document["targets"] and document["references"]):
            return {"ok": False, "corpus_digest": manifest.digest, "problems": problems}, PROBLEMS
        request = rd.parse_request(document)
        candidates = search(request, profile, national_sheet_table(), files)
        out.mkdir(parents=True, exist_ok=True)
    except (corpus.CorpusError, rd.SearchError, OutsideRoot, OSError) as error:
        return {"ok": False, "problems": [str(error) or type(error).__name__]}, UNUSABLE
    written = rd.candidate_set_document(candidates)
    (out / "request.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    (out / "candidates.json").write_text(
        json.dumps(written, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    summary = {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "prior": prior,
        "profile": written["profile"],
        "targets": [_row(t) for t in candidates.targets],
        "problems": problems,
    }
    (out / "search.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary, OK if not problems else PROBLEMS
