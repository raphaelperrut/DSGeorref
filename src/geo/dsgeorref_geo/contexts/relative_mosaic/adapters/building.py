"""One mosaic of a relative-mosaic document: aligned, judged and rendered (EPIC-098,
EPIC-101). Used for the components of a lot and for the groups they are cut into."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.graph import Edge
from ..domain.profile import MosaicProfile
from .adjusting import Settled, settle
from .rendering import full_matrices, preview, render

GB = 1024**3


@dataclass(frozen=True)
class Frame:
    """A photo as the alignment and the render need it: no pixels, no features."""

    name: str
    path: Path
    size: tuple[int, int]  # full-resolution width, height


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def edge_row(edge: Edge, scale: int) -> dict[str, Any]:
    """The overlap as the document keeps it: the homography in full-resolution pixels."""
    full = full_matrices({"h": edge.homography}, scale)["h"]
    return {**brief(edge), "homography": (full / full[2, 2]).tolist()}


def brief(edge: Edge) -> dict[str, Any]:
    return {"a": edge.a, "b": edge.b, "inliers": edge.inliers}


def work_sizes(frames: Mapping[str, Frame], scale: int) -> dict[str, tuple[float, float]]:
    return {n: (float(f.size[0] // scale), float(f.size[1] // scale)) for n, f in frames.items()}


def settled(
    part: Sequence[str], edges: Sequence[Edge], frames: Mapping[str, Frame], profile: MosaicProfile
) -> Settled:
    sizes = work_sizes({n: frames[n] for n in part}, profile.work_scale)
    limits = profile.max_edge_residual_px, profile.max_dropped_ratio
    return settle(part, edges, sizes, *limits)


def _refusal(quality: Mapping[str, Any]) -> str:
    if quality["folded"]:
        return f"alinhamento recusado: fotos dobradas: {', '.join(quality['folded'])}"
    worst = max(quality["edges"], key=lambda e: e["residual_px"])
    return (
        f"alinhamento recusado: pior resíduo {quality['residual_max_px']} px, "
        f"entre {worst['a']} e {worst['b']}"
    )


def build(
    name: str,
    part: Sequence[str],
    solution: Settled,
    frames: Mapping[str, Frame],
    profile: MosaicProfile,
    out: Path,
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """The entry of one mosaic: refused with its reason, or built, with its raster in
    `out/<name>`. `options`: dense, quota_bytes."""
    entry: dict[str, Any] = {
        "id": name,
        "photos": list(part),
        "root": solution.root,
        "quality": solution.quality,
        "dropped_overlaps": [{**brief(e), "residual_px": round(r, 3)} for e, r in solution.dropped],
    }
    if not solution.quality["passes"]:
        return {**entry, "state": "refused", "reason": _refusal(solution.quality)}
    folder = out / name
    folder.mkdir(parents=True)
    matrices = full_matrices(solution.to_frame, profile.work_scale)
    made = render([frames[n] for n in part], matrices, profile, folder, options)
    preview(folder / "mosaico.tif", folder / "previa.jpg")
    shift = np.asarray(made["shift"])
    return {
        **entry,
        "state": "built",
        "reason": None,
        "raster": f"{name}/mosaico.tif",
        "raster_sha256": sha256_of(folder / "mosaico.tif"),
        "width": made["width"],
        "height": made["height"],
        "to_mosaic": {n: (shift @ matrices[n]).tolist() for n in part},
        "chosen_pixels": made["chosen"],
        "tiles": made["tiles"],
        "regions": made["regions"],
        "dense_sources": f"{name}/fontes.tif" if options.get("dense") else None,
    }


def write_json(path: Path, document: Any) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
