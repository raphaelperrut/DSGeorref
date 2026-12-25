"""`dsgeorref ops relative-mosaic-verify MOSAIC --profile FILE --out FILE
[--gsd-m M]` (EPIC-101, ADR-075, REQ-RMV-001/002/004): the verdict on every mosaic of a
relative-mosaic document, its components or its groups.

Measures, from the evidence the document keeps: the residuals after the alignment, the cycles
that do not close (local and long, within the profile's budgets), the overlaps given up, and
the photos the mosaic hangs on (held by one overlap, or whose removal splits it). The gates
are the profile's (domain/verifying.py). With --gsd-m (the ground pixel of the photos), the
ground covered says whether the mosaic is large enough for the national search. Writes
`relative-mosaic-verdict` 1.0.0. Exit 0 no mosaic rejected; 3 some; 1 unusable input.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..domain.cycles import measure
from ..domain.graph import Edge, components, degree
from ..domain.profile import MosaicError
from ..domain.verifying import (
    QualityProfile,
    parse_quality_profile,
    reached,
    verify,
)
from .building import sha256_of, work_sizes, write_json
from .reading import Stored, read_stored

VERDICT_VERSION = "1.0.0"
SOME, UNUSABLE = 3, 1


def _articulations(part: Sequence[str], edges: Sequence[Edge]) -> list[str]:
    """The photos whose removal splits the mosaic."""
    found = []
    for photo in part:
        rest = [p for p in part if p != photo]
        inside = [e for e in edges if photo not in (e.a, e.b)]
        if len(rest) > 1 and len(components(rest, inside)) > 1:
            found.append(photo)
    return found


def _measured(
    mosaic: Mapping[str, Any], stored: Stored, profile: QualityProfile
) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the gates read, and what the report also shows."""
    part, edges = mosaic["photos"], stored.of(mosaic)
    sizes = work_sizes({n: stored.frames[n] for n in part}, stored.scale)
    budgets = profile.budget["local_cycles"], profile.budget["long_cycles"]
    cycles = measure(part, edges, sizes, budgets, profile.hard["max_residual_px"])
    count = degree(edges)
    single = sorted(p for p in part if count.get(p, 0) == 1)
    joints = _articulations(part, edges)
    given_up = len(mosaic["dropped_overlaps"])
    quality = mosaic["quality"]
    small = len(part) == 2  # two photos: one overlap is all there can be
    values = {
        "folded": quality["folded"],
        "parts": len(components(part, edges)),
        "residual_max_px": quality["residual_max_px"],
        "min_overlap_inliers": min((e.inliers for e in edges), default=0),
        "residual_median_px": quality["residual_median_px"],
        "local_cycles_p95_px": cycles["local"]["p95_px"],
        "long_cycles_p95_px": cycles["long"]["p95_px"] if cycles["long"]["cycles"] else 0.0,
        "dropped_overlaps_ratio": round(given_up / max(1, given_up + len(edges)), 4),
        "single_overlap_photos_ratio": 0.0 if small else round(len(single) / len(part), 4),
        "articulation_photos_ratio": round(len(joints) / len(part), 4),
    }
    return values, {
        "cycles": cycles,
        "single_overlap_photos": single,
        "articulation_photos": joints,
    }


def _ground(mosaic: Mapping[str, Any], gsd_m: float | None) -> float | None:
    if gsd_m is None or mosaic["state"] != "built":
        return None
    pixels = sum(int(n) for n in mosaic["chosen_pixels"].values())
    return round(pixels * (gsd_m / 1000) ** 2, 1)


def _judged(
    mosaic: Mapping[str, Any], stored: Stored, profile: QualityProfile, gsd_m: float | None
) -> dict[str, Any]:
    values, shown = _measured(mosaic, stored, profile)
    found = verify(profile, values)
    area = _ground(mosaic, gsd_m)
    state = reached(profile, found["verdict"], len(mosaic["photos"]), area)
    return {
        "id": mosaic["id"],
        "raster_sha256": mosaic.get("raster_sha256"),
        "photos": len(mosaic["photos"]),
        "area_km2": area,
        "state": state,
        **found,
        **shown,
    }


def verify_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, out, gsd_m."""
    try:
        stored = read_stored(path)
        source = Path(options["profile"])
        profile = parse_quality_profile(json.loads(source.read_text(encoding="utf-8")))
        gsd_m = options.get("gsd_m")
        if gsd_m is not None and not 0.1 <= float(gsd_m) <= 100:
            raise MosaicError("--gsd-m entre 0,1 e 100")
        mosaics = [_judged(m, stored, profile, gsd_m) for m in stored.document["mosaics"]]
        document = {
            "schema_version": VERDICT_VERSION,
            "profile": {"id": profile.profile_id, "sha256": sha256_of(source)},
            "mosaic_sha256": sha256_of(stored.file),
            "gsd_m": gsd_m,
            "judges_photos": False,  # REQ-RMV-004: no photo is accepted by its mosaic
            "mosaics": mosaics,
        }
        write_json(Path(options["out"]), document)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    listed = [
        {k: m[k] for k in ("id", "photos", "area_km2", "verdict", "state")}
        | {"gates": [g["gate"] for g in m["hard_gates"] if not g["passed"]]
           + [g["gate"] for g in m["review_gates"] if g["outcome"] != "accept"]}
        for m in mosaics
    ]  # fmt: skip
    ok = all(m["verdict"] != "rejected" for m in mosaics)
    return {"ok": ok, "written": str(options["out"]), "mosaics": listed}, 0 if ok else SOME
