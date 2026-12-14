"""`dsgeorref ops provisional-components MANIFEST --profile FILE --out DIR [--run DIR]
[--metadata DIR] [--root DIR]` (EPIC-054 Lote 2, ADR-064, REQ-DIS-001): the provisional
spatial components of a lot, from several sources of clues, never a proof of overlap.

The photos are the targets of the positive pairs: of the run with --run (a georef-run
folder of the same corpus; the probable area of each photo is the box of its estimated
candidate), else of the manifest (D1). Clues (D2): the file name sequence; the marginal
metadata of --metadata (the newest version of each photo's marginal-metadata 1.0.0, found
by the photo's SHA-256); the probable areas; and, with a corpus root and a visual budget in
the profile, the similarity of thumbnails, best pairs first. Writes the new
`provisional-components.json` (provisional-components 1.0.0) in --out, never over one;
prints the summary. Exit 0; 3 with something set aside (a metadata file or a photo that
could not be read, listed in problems, the rest goes on); 1 unusable inputs.
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from ...domain import corpus
from ...domain.corpus.records import Manifest
from .bootstrap_attempt import footprint
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles, OutsideRoot
from .provisional_sources import readings_of, visual_source

OK, PROBLEMS, UNUSABLE = 0, 3, 1
DOCUMENT = "provisional-components.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def targets(manifest: Manifest, run_dir: Path | None) -> tuple[list[str], dict[str, Any]]:
    """The positive pairs (of the run, or of the manifest) and the input's reference."""
    positive = {p.pair_id for p in manifest.pairs if p.kind == "positive"}
    if run_dir is None:
        return sorted(positive), {"kind": "manifest"}
    run = load(run_dir / "run.json", "run.json")
    if not isinstance(run, dict) or run.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("a execução é de outro corpus (corpus_digest)")
    pairs = [str(r["pair_id"]) for r in run["pairs"] if str(r["pair_id"]) in positive]
    return pairs, {"kind": "run", "sha256": _sha(run_dir / "run.json")}


def photos_of(
    manifest: Manifest, pairs: list[str], run_dir: Path | None
) -> tuple[list[pc.Photo], dict[str, tuple[str, pc.clues.Box]]]:
    assets = {a.asset_id: a for a in manifest.assets}
    by_pair = {p.pair_id: p for p in manifest.pairs}
    photos: dict[str, pc.Photo] = {}
    areas: dict[str, tuple[str, pc.clues.Box]] = {}
    for pair_id in pairs:
        asset = assets[by_pair[pair_id].target_asset_id]
        name = PurePosixPath(asset.path).name
        photos.setdefault(asset.asset_id, pc.Photo(asset.asset_id, asset.asset_id, name))
        path = None if run_dir is None else run_dir / f"{pair_id}.json"
        if path is not None and path.is_file() and asset.asset_id not in areas:
            found = footprint(load(path, "candidato"))
            if found is not None:
                areas[asset.asset_id] = found
    return sorted(photos.values(), key=lambda p: p.node_id), areas


def provisional_components_file(
    manifest_path: Path, profile_path: Path, out_dir: Path, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: run (a georef-run folder or None), metadata (a folder or None), root,
    env."""
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        profile = pc.parse_profile(load(profile_path, "perfil dos componentes"))
        pairs, source = targets(manifest, options.get("run"))
        source.setdefault("sha256", _sha(manifest_path))
        photos, areas = photos_of(manifest, pairs, options.get("run"))
        if (out_dir / DOCUMENT).exists():
            raise corpus.CorpusError(f"{DOCUMENT} já existe em --out (versões são imutáveis)")
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    problems: list[str] = []
    by_sha: dict[str, list[str]] = {}
    for asset in manifest.assets:
        by_sha.setdefault(asset.sha256, []).append(asset.asset_id)
    readings = readings_of(options.get("metadata"), by_sha, profile, problems)
    base = corpus_root(manifest, options.get("root"), options.get("env", {}))
    similarity = None
    if profile.visual_budget > 0 and base is None:
        problems.append("pista visual não examinada: sem raiz do corpus (--root)")
    elif profile.visual_budget > 0 and base is not None:
        files = LocalCorpusFiles(base)
        assets = {a.asset_id: a for a in manifest.assets}
        try:
            located = {p.node_id: files.locate(assets[p.node_id].path) for p in photos}
        except OutsideRoot as error:
            return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, 1
        similarity = visual_source(located, profile.thumbnail_px, problems)
    links, budget = pc.gather(photos, pc.Known(readings, areas), profile, similarity)
    now = datetime.now(UTC)
    head = {
        "components_id": f"componentes-{manifest.corpus_id}-{now:%Y%m%dT%H%M%SZ}",
        "created_at": now.isoformat(timespec="seconds"),
        "input": source,
        "previous": None,
        "profile_sha256": _sha(profile_path),
        "budget": budget,
    }
    document = pc.components_document(head, profile, photos, links, ())
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / DOCUMENT).write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return _summary(document, problems), OK if not problems else PROBLEMS


def _summary(document: Mapping[str, Any], problems: list[str]) -> dict[str, Any]:
    links = document["links"]
    sources = {s: sum(any(c["source"] == s for c in k["clues"]) for k in links) for s in pc.SOURCES}
    return {
        "ok": not problems,
        "components_id": document["components_id"],
        "photos": len(document["photos"]),
        "links": len(links),
        "joined": sum(k["joins"] for k in links),
        "conflicts": sum(any(c["conflict"] for c in k["clues"]) for k in links),
        "clues_by_source": sources,
        "components": sorted((len(c["nodes"]) for c in document["components"]), reverse=True),
        "budget": document["budget"],
        "problems": problems,
    }
