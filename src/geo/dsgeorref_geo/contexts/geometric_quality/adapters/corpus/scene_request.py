"""`dsgeorref ops reference-request LOT_RESULTS --manifest FILE --out FILE [--candidates DIR]
[--epoch START END] [--exclude-tried SOURCE ...] [--uncertainty-m M] [--verdicts DIR ...]`
(EPIC-059 Lote 5a, ADR-068 D2, D9).

The scene search request (`scene-search-request` 1.0.0) of the photos a lot left without a
usable result (`lot-results` 1.0.0, EPIC-057): each one by its asset id, with
- its probable area, in degrees: the reference window of its positive pair in the manifest
  (where the photo was looked for, uncertainty 0: the window has its own margin); without a
  window, the footprint of its estimated candidate in `--candidates` (a failed estimate:
  `--uncertainty-m`, 1000 m by default); without either, `unknown` (the search refuses it);
- the sources it already tried without success: a photo with a direct attempt excludes the
  `--exclude-tried` sources (the CBERS-4A of the lot, D9: an alternative source next).
The epoch is `--epoch`, or the years the manifest gives for the photos' acquisition, or,
without them, their decades (1960 gives 1960 to 1969).
With `--verdicts` (the lot's pairs matched again by the semi-dense matcher, EPIC-112), a photo
accepted there is not searched for either.
Exit 0 written; 3 no photo to search (nothing written); 1 unusable input.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyproj

from dsgeorref_geo.contexts.reference_discovery.domain.scenes import parse_scene_request

from ...domain import corpus
from .bootstrap_attempt import footprint
from .cascade import accepted_photos
from .checking import load

OK, NOTHING, UNUSABLE = 0, 3, 1
WGS84 = "EPSG:4326"
CANDIDATE_UNCERTAINTY_M = 1000.0
NOT_ID = re.compile(r"[^a-z0-9-]+")


def lot_slug(lot_id: str) -> str:
    """The lot's id as the request takes it (lowercase, digits and hyphens): the AST-10
    partitions have an underscore (`ast10-validation_protected-2`)."""
    return NOT_ID.sub("-", lot_id.lower()).strip("-")


def _degrees(crs: str, box: tuple[float, float, float, float]) -> list[float]:
    to = pyproj.Transformer.from_crs(crs, WGS84, always_xy=True)
    return [round(v, 6) for v in to.transform_bounds(*box, densify_pts=21)]


def _area(pair: Mapping[str, Any] | None, candidates: Path | None, uncertainty: float) -> Any:
    """(area, uncertainty, origin) of a photo."""
    window = None if pair is None else pair.get("reference_window")
    if window is not None:
        bounds = _degrees(window["crs"], tuple(window["bounds"]))
        return {"kind": "bbox", "bounds": bounds}, 0.0, "reference_window"
    path = None if pair is None or candidates is None else candidates / f"{pair['pair_id']}.json"
    found = None if path is None or not path.is_file() else footprint(load(path, "candidato"))
    if found is not None:
        return {"kind": "bbox", "bounds": _degrees(*found)}, uncertainty, "candidate"
    return {"kind": "unknown"}, 0.0, None


def _epoch(manifest: Mapping[str, Any], photos: list[str], given: Any) -> list[int] | None:
    if given:
        start, end = (int(v) for v in given)
        if start > end:
            raise corpus.CorpusError("--epoch: o início vem antes do fim")
        return [start, end]
    assets = [a for a in manifest["assets"] if a["asset_id"] in photos]
    years = [int(str(a["acquired"])[:4]) for a in assets if a.get("acquired")]
    if years:
        return [min(years), max(years)]
    decades = [int(a["decade"]) for a in assets if a.get("decade") is not None]
    return [min(decades), max(decades) + 9] if decades else None


def _left(lot: Mapping[str, Any], options: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The photos without a usable result, nor one accepted in `--verdicts` (EPIC-112)."""
    solved = accepted_photos(Path(options["manifest"]), options.get("verdicts") or [])
    return [p for p in lot["photos"] if not p["usable"] and p["image_id"] not in solved]


def request_file(lot_path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: manifest, out, candidates, epoch, exclude_tried, uncertainty_m, verdicts."""
    try:
        lot = load(lot_path, "lot-results")
        manifest = load(Path(options["manifest"]), "manifesto")
        corpus.validate(corpus.parse(manifest))
        out = Path(options["out"])
        if out.exists():
            raise corpus.CorpusError(f"{out.name} já existe")
        candidates = None if options.get("candidates") is None else Path(options["candidates"])
        uncertainty = float(options.get("uncertainty_m") or CANDIDATE_UNCERTAINTY_M)
        tried = sorted(set(options.get("exclude_tried") or []))
        positive = {p["target_asset_id"]: p for p in manifest["pairs"] if p["kind"] == "positive"}
        rows, photos = [], []
        for photo in _left(lot, options):
            image = photo["image_id"]
            area, margin, origin = _area(positive.get(image), candidates, uncertainty)
            attempted = photo.get("direct_status") not in (None, "unreported")
            photos.append({"photo_id": image, "area": area, "uncertainty_m": margin,
                           "exclude_sources": tried if attempted else []})  # fmt: skip
            rows.append({"photo_id": image, "area_from": origin, "tried": attempted})
        if not photos:
            return {"ok": True, "photos": [], "written": None}, NOTHING
        ids = [p["photo_id"] for p in photos]
        epoch = _epoch(manifest, ids, options.get("epoch"))
        request = {"schema_version": "1.0.0", "lot_id": lot_slug(lot["lot_id"]), "epoch": epoch,
                   "photos": photos}  # fmt: skip
        parse_scene_request(request)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(request, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"ok": True, "lot_id": request["lot_id"], "epoch": epoch, "photos": rows,
            "written": str(out)}, OK  # fmt: skip
