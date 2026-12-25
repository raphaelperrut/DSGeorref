"""`dsgeorref ops relative-mosaic-groups MOSAIC --profile FILE --out DIR` (EPIC-101, ADR-075):
a large relative mosaic cut into smaller ones, for the national search.

Reads the evidence kept in `mosaico-relativo.json` (1.2.0); the photos are not matched again,
only checked against their SHA-256 and rendered. Every component is used, even one refused as
a whole: a group is aligned on its own, so what bent the whole does not bend the parts. The
photos fall into groups by where the alignment puts them (domain/grouping.py), and each group
borrows photos from the ones beside it. Writes a relative-mosaic document in --out whose
mosaics are the groups (`grupo-N`, the component each came from, and the photos it borrowed),
and before them each cut component that was built whole (its raster stays where it is): the
largest mosaic is the one searched in the whole of Brazil. So every command that takes a
mosaic takes a group. Exit 0 every group built; 3 some refused;
1 unusable input.
"""

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.graph import Edge, Matrix, components
from ..domain.grouping import Group, grouped
from ..domain.profile import MosaicError, MosaicProfile
from .building import GB, build, settled, work_sizes, write_json
from .command import read_profile
from .reading import EVIDENCE, NAME, Stored, read_stored, unchanged

SOME, UNUSABLE = 3, 1


def _centre(matrix: Matrix, size: tuple[float, float]) -> tuple[float, float]:
    x, y, z = matrix @ [size[0] / 2, size[1] / 2, 1.0]
    return float(x / z), float(y / z)


def _component_groups(
    part: Sequence[str], edges: Sequence[Edge], stored: Stored, profile: MosaicProfile
) -> list[Group]:
    limits = profile.target_photos, profile.max_photos, profile.shared_photos
    if len(part) <= profile.max_photos:
        return grouped(part, edges, {}, *limits)
    solution = settled(part, edges, stored.frames, profile)
    sizes = work_sizes({n: stored.frames[n] for n in part}, profile.work_scale)
    centres = {n: _centre(m, sizes[n]) for n, m in solution.to_frame.items()}
    return grouped(part, solution.edges, centres, *limits)


def _document(stored: Stored, mosaics: Sequence[Any], profile: tuple[str, str]) -> dict[str, Any]:
    kept = ("work_scale", "materialization", "photos", "pairs", "weak_bridges_dropped", "left_out")
    return {
        "schema_version": EVIDENCE,
        "profile": {"id": profile[0], "sha256": profile[1]},
        **{k: stored.document[k] for k in kept},
        "mosaics": list(mosaics),
    }


def _loaded(path: Path, options: Mapping[str, Any]) -> tuple[Stored, MosaicProfile, str, Path]:
    stored = read_stored(path)
    profile, sha = read_profile(Path(options["profile"]))
    if profile.work_scale != stored.scale:
        raise MosaicError("o perfil tem outro work_scale: use o do mosaico")
    out = Path(options["out"])
    if out.exists() and any(out.iterdir()):
        raise MosaicError(f"--out precisa ser uma pasta nova ou vazia: {out}")
    unchanged(stored.document)
    return stored, profile, sha, out


def _built(
    stored: Stored, profile: MosaicProfile, out: Path, options: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Every group of every component, in the document's order."""
    rendering = {"dense": False, "quota_bytes": float(options.get("quota_gb") or 50) * GB}
    mosaics: list[dict[str, Any]] = []
    number = 0
    for mosaic in stored.document["mosaics"]:
        edges = stored.of({**mosaic, "dropped_overlaps": []})
        groups = _component_groups(mosaic["photos"], edges, stored, profile)
        if len(groups) > 1 and mosaic["state"] == "built":
            mosaics.append(_whole(mosaic, stored.file.parent, out))
        for group in groups:
            inside = [e for e in edges if e.a in group.photos and e.b in group.photos]
            part = components(group.photos, inside)[0]  # a borrowed photo may hold by nothing
            solution = settled(part, inside, stored.frames, profile)
            number += 1
            entry = build(f"grupo-{number}", part, solution, stored.frames, profile, out, rendering)
            mosaics.append(
                {**entry, "component": mosaic["id"],
                 "shared_photos": [p for p in group.shared if p in part]}
            )  # fmt: skip
    return mosaics


def _whole(mosaic: Mapping[str, Any], folder: Path, out: Path) -> dict[str, Any]:
    """The component itself, with its raster where it already is."""
    raster = Path(os.path.relpath(folder / mosaic["raster"], out)).as_posix()
    return {**mosaic, "raster": raster, "component": mosaic["id"], "shared_photos": []}


def groups_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, out, quota_gb."""
    try:
        stored, profile, sha, out = _loaded(path, options)
        out.mkdir(parents=True, exist_ok=True)
        mosaics = _built(stored, profile, out, options)
        write_json(out / NAME, _document(stored, mosaics, (profile.profile_id, sha)))
    except (OSError, ValueError, KeyError, TypeError, np.linalg.LinAlgError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    built = [m for m in mosaics if m["state"] == "built"]
    listed = [
        {**{k: m[k] for k in ("id", "component", "state", "reason")}, "photos": len(m["photos"]),
         "shared": len(m["shared_photos"]), "dropped": len(m["dropped_overlaps"])}
        for m in mosaics
    ]  # fmt: skip
    report = {"ok": bool(built) and len(built) == len(mosaics), "out": str(out), "groups": listed}
    return json.loads(json.dumps(report)), 0 if report["ok"] else SOME
