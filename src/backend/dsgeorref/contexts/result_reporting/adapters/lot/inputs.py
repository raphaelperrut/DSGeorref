"""What a delivered lot was made from, as its LEIA-ME.txt names it (EPIC-101): the reference
images and their rights, the terrain model, the model packs and the sheets found in Brazil.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot import heat
from dsgeorref.contexts.result_reporting.domain.lot.readme import (
    MATCHERS,
    NEIGHBOURS,
    UNKNOWN,
    Delivered,
)
from dsgeorref.contexts.result_reporting.domain.lot.review import Review

GEOGRAPHIC = "EPSG:4674"  # what is delivered; the ones in metres are of the work


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def references(manifests: Sequence[Path]) -> dict[str, dict[str, Any]]:
    """Per pair, its reference image."""
    found = {}
    for path in manifests:
        document = read(path)
        sources = {s["source_id"]: s for s in document["sources"]}
        assets = {a["asset_id"]: a for a in document["assets"]}
        for pair in document["pairs"]:
            asset = assets[pair["reference_asset_id"]]
            source = sources[asset["source_id"]]
            rights = source["rights"]
            beside = asset["source_id"] == "vizinhas-entregues"  # lot-neighbours: one file each
            free = rights["license"] == "NOASSERTION"
            found[pair["pair_id"]] = {
                "name": NEIGHBOURS if beside else Path(asset["path"]).stem,
                "provider": source["provider"],
                "acquired": asset.get("acquired"),
                "gsd_m": asset.get("gsd_m"),
                "credit": rights["attribution"],
                "license": rights["access_basis"] if free else rights["license"],
            }
    return found


def used(references: Mapping[str, Any], photos: Sequence[Delivered]) -> list[dict[str, Any]]:
    names = {p.reference for p in photos}
    return list({r["name"]: r for r in references.values() if r["name"] in names}.values())


def terrain(reports: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    models = [r["product"]["dem"] for r in reports if r["product"].get("dem")]
    return list({
        m["provider_id"]: {
            "name": str(m["attribution"]).split(",")[0],
            "license": m["license"],
            "attribution": m["attribution"],
        }
        for m in models
    }.values())  # fmt: skip


def packs(paths: Sequence[str]) -> list[dict[str, Any]]:
    found = []
    for path in paths:
        pack = read(Path(path))
        name = MATCHERS.get(pack["matcher_id"], pack["matcher_id"])
        found.append(
            {
                "name": f"{name}, pacote {pack['id']} {pack['version']}",
                "license": pack["license"]["spdx"],
                "source": pack["license"]["source"],
            }
        )
    return found


def located(path: Any) -> dict[str, Any] | None:
    """What the search in Brazil found, when that is where the positions came from."""
    if path is None:
        return None
    document = read(Path(path))
    points = [g["inliers"] for g in document.get("groups", ()) if g["inliers"] is not None]
    if not document.get("sheets") or not points:
        return None
    return {"sheets": list(document["sheets"]), "points": max(points)}


def systems(reports: Sequence[Mapping[str, Any]]) -> list[str]:
    """In what the delivery is; the image in metres is only of the work."""
    made = {str(o["crs"]) for r in reports for o in r["outputs"]}
    return [GEOGRAPHIC] if GEOGRAPHIC in made else [UNKNOWN]


def deformation(final: Path, name: str) -> dict[str, Any] | None:
    """What `ops lot-heat` measured on a photo; nothing when it did not, or when it is of another
    GeoTIFF than the one there."""
    path, render = (final / f"{name}_georref.{k}.json" for k in ("deformation", "render"))
    try:
        document = read(path)
        same = document["render_sha256"] == hashlib.sha256(render.read_bytes()).hexdigest()
        return heat.parse(document) if same else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def review(final: Path, decided: str | None) -> Review:
    """What people decided on the photos the verifier left for them; nothing, before anyone did."""
    if not decided:
        return Review()
    verdicts = {p.name.split("_georref.")[0]: read(p)["verdict"]
                for p in final.glob("*_georref.sgv-verdict.json")}  # fmt: skip
    reviewable = {name for name, verdict in verdicts.items() if verdict == "reviewable"}
    return Review.parse(read(Path(decided)), reviewable)
