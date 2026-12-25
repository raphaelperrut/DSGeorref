"""`dsgeorref ops relative-mosaic-adjust MOSAIC --anchors FILE --profile FILE --out FILE`
(EPIC-099, ADR-076 D2-D4, REQ-ANC-002, REQ-ANC-004): the photos of a relative mosaic adjusted
to the ground together, from an anchor set (`ops relative-mosaic-anchors`).

Writes `anchored-mosaic` 1.0.0: the state of each component and of its parts, the anchored
photos that contradicted the rest, where every photo falls and how far that may be off, and
`suggestions`, only for the photos the anchor set calls unsettled. It opens no image, writes no
GeoTIFF and touches nothing delivered: a suggestion says where to look again, and matching, the
SGV and the neighbour check still decide (role `bootstrap`). The file is never overwritten.
Exit 0 every unsettled photo has a suggestion (or there is none); 3 some do not; 1 unusable.
"""

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer

from ..domain.anchoring import (
    ANCHORED_VERSION,
    AnchoringProfile,
    parse_anchoring_profile,
    state,
    suggestions,
)
from ..domain.anchors import HOLDING, Anchor, parse_set
from ..domain.locating import half_turn, turn_between
from ..domain.profile import MosaicError
from .building import sha256_of, work_sizes, write_json
from .grounding import Given, Grounded, ground
from .reading import Stored, read_stored

OK, SOME, UNUSABLE = 0, 3, 1
ALONE = "sozinha-"  # the id of a photo that no other overlaps
LEVEL = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _photos(stored: Stored, part: Grounded, crs: str) -> dict[str, dict[str, Any]]:
    """Where each photo of a part falls: its centre in SIRGAS 2000, the turn that puts it north
    up, how far the centre may be off, and its homography from full-resolution pixels."""
    to = Transformer.from_crs(crs, 4674, always_xy=True)
    down = np.diag([1 / stored.scale, 1 / stored.scale, 1.0])
    rows = {}
    for name, matrix in part.to_ground.items():
        size = stored.frames[name].size
        full = matrix @ down
        full = full / full[2, 2]
        x, y, w = full @ [size[0] / 2, size[1] / 2, 1.0]
        longitude, latitude = to.transform(x / w, y / w)
        south = (np.diag([1.0, -1.0, 1.0]) @ full).tolist()
        rows[name] = {
            "longitude": round(float(longitude), 5),
            "latitude": round(float(latitude), 5),
            "turn_deg": half_turn(turn_between(size, LEVEL, south)),
            "uncertainty_m": round(part.uncertainty_m[name], 1),
            "to_ground": full.tolist(),
        }
    return rows


def _part(
    name: str, part: Grounded, anchors: Mapping[str, Sequence[Anchor]], profile: AnchoringProfile
) -> dict[str, Any]:
    holding = [n for n in part.anchored if any(a.kind in HOLDING for a in anchors[n])]
    return {
        "id": name,
        "state": state(len(holding), len(part.anchored) - len(holding),
                       profile.min_anchored_photos),
        "photos": part.photos,
        "anchored_photos": part.anchored,
        "quarantined": part.quarantined,
        "worst_overlap_sigmas": part.overlap_sigmas,
        "worst_bend_sigmas": part.bend_sigmas,
    }  # fmt: skip


def components_of(
    stored: Stored,
    document: Mapping[str, Any],
    profile: AnchoringProfile,
    only: Collection[str] | None = None,
) -> Iterator[tuple[str, Given, list[Grounded]]]:
    """Each component of the mosaic with what pulls it, and its parts on the ground; only the
    ones with a photo of `only`, when given. A photo no other overlaps is a component of its own
    when a person placed points on it."""
    anchors: dict[str, list[Anchor]] = {}
    for anchor in parse_set(document, {n: f.size for n, f in stored.frames.items()}):
        anchors.setdefault(anchor.photo, []).append(anchor)
    sizes = work_sizes(stored.frames, stored.scale)
    seen: set[str] = set()
    for mosaic in stored.document["mosaics"]:
        photos = sorted(mosaic["photos"])
        if seen & set(photos):
            raise MosaicError("mosaico em grupos: use o do relative-mosaic, sem fotos repetidas")
        seen |= set(photos)
        if only is None or set(only) & set(photos):
            given: Given = (stored.of(mosaic), anchors, sizes, stored.scale, profile)
            yield mosaic["id"], given, ground(photos, given)
    for name in sorted(set(anchors) - seen):
        if anchors[name][0].kind == "operator" and (only is None or name in only):
            alone: Given = ([], anchors, sizes, stored.scale, profile)
            yield f"{ALONE}{name}", alone, ground([name], alone)


def adjusted(
    stored: Stored,
    document: Mapping[str, Any],
    profile: AnchoringProfile,
    only: Collection[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    placed: dict[str, dict[str, Any]] = {}
    for name, given, solved in components_of(stored, document, profile, only):
        parts = []
        for k, part in enumerate(solved, 1):
            row = _part(f"{name}/{k}", part, given[1], profile)
            parts.append(row)
            found = _photos(stored, part, str(document["crs"]))
            placed |= {n: {"part": row["id"], **at} for n, at in found.items()}
        whole = "split" if len(parts) > 1 else parts[0]["state"]
        rows.append({"id": name, "state": whole, "parts": parts})
    return rows, placed


def adjusted_document(
    head: Mapping[str, Any],
    rows: list[dict[str, Any]],
    placed: Mapping[str, Mapping[str, Any]],
    unsettled: Sequence[str],
    limit_m: float,
) -> dict[str, Any]:
    """`head`: mosaic, anchors, profile, crs."""
    keys = ("name", "longitude", "latitude", "turn_deg", "uncertainty_m")
    found, left = suggestions(unsettled, placed, limit_m)
    return {
        "schema_version": ANCHORED_VERSION,
        "role": "bootstrap",
        **head,
        "components": rows,
        "photos": [{"name": n, **placed[n]} for n in sorted(placed)],
        "suggestions": [{k: s[k] for k in keys} for s in found],
        "without_suggestion": left,
    }


def adjust_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: anchors, profile, out."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe: um ajuste não é alterado")
        stored = read_stored(path)
        raw, given = Path(options["profile"]), Path(options["anchors"])
        profile = parse_anchoring_profile(json.loads(raw.read_text(encoding="utf-8")))
        document = json.loads(given.read_text(encoding="utf-8"))
        sha = sha256_of(stored.file)
        if document["mosaic"]["sha256"] != sha:
            raise MosaicError("as âncoras são de outro mosaico: refaça o relative-mosaic-anchors")
        rows, placed = adjusted(stored, document, profile)
        head = {
            "mosaic": {"sha256": sha},
            "anchors": {"sha256": sha256_of(given)},
            "profile": {"profile_id": profile.profile_id, "sha256": sha256_of(raw)},
            "crs": document["crs"],
        }
        made = adjusted_document(
            head, rows, placed, document["unsettled"], profile.max_uncertainty_m
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, made)
    left = made["without_suggestion"]
    report = {
        "ok": not left,
        "written": str(out),
        "components": {row["id"]: row["state"] for row in rows},
        "quarantined": sorted(q["photo"] for r in rows for p in r["parts"]
                              for q in p["quarantined"]),
        "suggestions": len(made["suggestions"]),
        "without_suggestion": left,
    }  # fmt: skip
    return report, SOME if left else OK
