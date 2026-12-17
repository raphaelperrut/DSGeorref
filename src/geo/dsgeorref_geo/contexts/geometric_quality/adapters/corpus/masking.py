"""The analysis masks of a corpus's targets (EPIC-045 Lote 2, REQ-MSK-001/002).

`dsgeorref ops georef-masks MANIFEST --mask-profile FILE --out DIR [--root DIR] [--pair ID
...]` builds, for the target of every selected pair (once per target), its analysis mask
in `DIR/<target asset id>/`, checking the photo against the manifest's SHA-256, and
writes `masks.json`, the printed summary bound to the corpus digest and the mask profile:
every mask of the folder (targets left out of this run keep their rows), with the counts
of this run.
`ops georef-run --masks DIR` then looks for features only on each target's terrain.

Masks are immutable: a target whose mask is already in the folder, for the same photo and
the same profile, is reused as it is; one for another photo or profile is a problem, never
overwritten. A target the operator corrected (`ops mask-correct --target`, Lote 3) keeps
its corrected version: building again never undoes a correction. One photo apart never
stops the others: exit 0 every target has its mask; 3 some target is apart (missing or
changed file, too little terrain, unreadable photo), the others have theirs; 1 unusable
manifest, profile, root or output folder.
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from dsgeorref_geo.contexts.georeferencing.adapters.masking.building import build_mask
from dsgeorref_geo.contexts.georeferencing.adapters.masking.reading import mask_reference
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import masking as mk

from ...domain import corpus
from ...domain.corpus.records import Asset, Manifest
from .checking import Checked, corpus_root, load, selected
from .filesystem import LocalCorpusFiles, OutsideRoot

OK, PROBLEMS, UNUSABLE = 0, 3, 1
SUMMARY = "masks.json"
USABLE = ("built", "reused", "corrected")


def _existing(folder: Path, asset: Asset, profile: mk.MaskProfile) -> dict[str, Any]:
    found = mask_reference(folder)
    document = found["document"]
    if document["photo"]["sha256"] != asset.sha256:
        raise mk.MaskRefused("já há na pasta uma máscara de outra foto")
    if document["profile"]["sha256"] != profile.sha256:
        raise mk.MaskRefused("já há na pasta uma máscara de outro perfil")
    return {"status": "reused", "sha256": found["sha256"], "areas": document["areas"]}


def _target(
    asset: Asset,
    base: Path,
    checked: Checked,
    profile: mk.MaskProfile,
    places: tuple[Path, Mapping[str, Any]],
) -> dict[str, Any]:
    """`places`: the output folder and the rows of its previous masks.json, by asset id."""
    out, previous = places
    row: dict[str, Any] = {"asset_id": asset.asset_id, "photo_sha256": asset.sha256}
    folder = out / asset.asset_id
    try:
        kept = previous.get(asset.asset_id, {})
        if kept.get("status") == "corrected":
            _existing(folder, asset, profile)  # the first version is this photo's and profile's
            if mask_reference(out / kept["folder"])["sha256"] != kept["sha256"]:
                raise mk.MaskRefused("versão corrigida diferente da registrada em masks.json")
            return dict(kept)
        if (folder / "analysis-mask.json").exists():
            return {**row, **_existing(folder, asset, profile)}
        if not checked.ok(asset):
            return {**row, "problem": "arquivo ausente ou com SHA-256 diferente do manifesto"}
        document = build_mask(base / asset.path, profile, folder, asset.sha256)
    except hg.GeoreferencingError as error:  # MaskRefused included
        return {**row, "problem": str(error)}
    except (OSError, RasterioError) as error:
        return {**row, "problem": f"foto ilegível: {error}"}
    sha = mask_reference(folder)["sha256"]
    return {**row, "status": "built", "sha256": sha, "areas": document["areas"]}


def _targets(manifest: Manifest, pairs: Iterable[str]) -> list[Asset]:
    assets = {a.asset_id: a for a in manifest.assets}
    wanted = dict.fromkeys(p.target_asset_id for p in selected(manifest, pairs))
    return [assets[asset_id] for asset_id in wanted]


def _previous(out: Path, manifest: Manifest) -> dict[str, Any]:
    """The rows of the masks.json already in `out` for this corpus, by asset id."""
    if not (out / SUMMARY).is_file():
        return {}
    summary = load(out / SUMMARY, "resumo das máscaras")
    if not isinstance(summary, dict) or summary.get("corpus_digest") != manifest.digest:
        raise corpus.CorpusError("a pasta já tem máscaras de outro corpus (corpus_digest)")
    return {row["asset_id"]: row for row in summary.get("targets", [])}


def masks_file(
    manifest_path: Path,
    profile_path: Path,
    out: Path,
    root: Path | None,
    env: Mapping[str, str],
    pairs: Iterable[str] = (),
) -> tuple[dict[str, Any], int]:
    try:
        manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
        profile = mk.parse_mask_profile(load(profile_path, "perfil de máscara"))
        targets = _targets(manifest, pairs)
        previous = _previous(out, manifest)
    except (corpus.CorpusError, hg.GeoreferencingError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    base = corpus_root(manifest, root, env)
    if base is None:
        problem = f"raiz do corpus indisponível: use --root ou {manifest.root_env}"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    try:
        out.mkdir(parents=True, exist_ok=True)
        checked = Checked(LocalCorpusFiles(base))
        places = (out, previous)
        rows = [_target(a, base.resolve(), checked, profile, places) for a in targets]
    except OutsideRoot as error:
        return {"ok": False, "problems": [f"caminho fora da raiz do corpus: {error}"]}, UNUSABLE
    except OSError as error:
        return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
    problems = sum("problem" in r for r in rows)
    chosen = {a.asset_id for a in targets}
    summary = {
        "ok": not problems,
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "mask_profile": profile.reference(),
        "algorithm": dict(mk.ALGORITHM),
        "targets": rows + [r for k, r in previous.items() if k not in chosen],
        "built": sum(r.get("status") == "built" for r in rows),
        "reused": sum(r.get("status") == "reused" for r in rows),
        "corrected": sum(r.get("status") == "corrected" for r in rows),
        "problems": problems,
    }
    (out / SUMMARY).write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary, OK if not problems else PROBLEMS


def masks_of(folder: Path, manifest: Manifest) -> dict[str, dict[str, Any]]:
    """The targets `masks.json` in `folder` gave a mask, by asset id, with the folder of
    each. A summary of another corpus serves only for the photos both have with the same
    bytes (EPIC-059: a manifest derived from the lot, with the same targets and other
    references); one that serves none of them is refused."""
    summary = load(folder / SUMMARY, "resumo das máscaras")
    if not isinstance(summary, dict):
        raise corpus.CorpusError("as máscaras são de outro corpus (corpus_digest)")
    same = summary.get("corpus_digest") == manifest.digest
    photos = {a.asset_id: a.sha256 for a in manifest.assets if a.role == "target"}
    found = {
        row["asset_id"]: {**row, "folder": folder / row.get("folder", row["asset_id"])}
        for row in summary.get("targets", [])
        if row.get("status") in USABLE
        and (same or photos.get(row["asset_id"]) == row.get("photo_sha256"))
    }
    if not same and not found:
        raise corpus.CorpusError("as máscaras são de outro corpus (corpus_digest)")
    return found
