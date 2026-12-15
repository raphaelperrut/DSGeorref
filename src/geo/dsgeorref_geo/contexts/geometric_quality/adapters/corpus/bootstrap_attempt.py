"""One attempt of the intra-batch bootstrap (EPIC-053 Lote 2, ADR-063): a dependent photo
against a seed photo.

1. The seed's technical COG is rendered once from its verified homography (EPIC-044), in
   the seed's CRS: it is the reference of the attempt, a picture of the same epoch as the
   dependent, placed on the map by evidence already verified.
2. The dependent is matched against it with the run's own matching profile (classic, or
   the AI matcher the run used), in a window around the dependent's probable area (its own
   candidate, grown by a quarter on each side). The result is the dependent's own
   homography, from its pixels to the map: the direct evidence of the edge.
3. The dependent's SGV judges that candidate with the run's SGV profile, as any other
   candidate. The edge is verified only if it accepts; its measurements are what attempts
   through different neighbours are compared by.

Candidate, GCPs and verdict of every attempt stay in `tentativas/`, named
`<dependent>--<seed>`, so the graph's SHA-256 point at files one can open.

EPIC-055 Lote 3 (ADR-065, D4): the reference may be a mosaic of several neighbours'
renders, in rank order (the first valid pixel wins), in `mosaicos/<a>+<b>/`; the attempt
is then `<dependent>--<a>+<b>` and its edge names them all.
EPIC-055 Lote 4 (D5): with the project, a reference renders as the product its rule
chooses, and every attempt gets its camera pose (graph_project.py).
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.merge import merge

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import render_photo
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from dsgeorref_geo.contexts.georeferencing.domain.gcps import gcp_selection_document
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import sgv
from .checking import load
from .graph_project import Projected

GROW = 0.25
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Photo:
    """What an attempt needs of a photo of the run."""

    pair_id: str
    asset_id: str  # the target photo
    reference_id: str  # the pair's external reference
    path: Path
    sha256: str
    gsd_m: float
    candidate: Mapping[str, Any]
    mask: Path | None = None  # the folder of its analysis mask (the run's --masks)
    terrain: Box | None = None  # the mask's terrain box, the SGV's useful area then
    support: bool = False  # a photo recovered at hop 1, a reference at hop 2 (ADR-065)
    pose: tuple[Path, str] | None = None  # where its candidate and camera pose are (Lote 4)


@dataclass(frozen=True)
class Settings:
    matching: homography.MatchingProfile
    sgv: sgv.SgvProfile
    output: out.OutputProfile
    out: Path
    external: tuple[Any, homography.MatcherUse] | None = None
    project: Projected | None = None  # --project (EPIC-055 Lote 4, ADR-065 D5)


def footprint(candidate: Mapping[str, Any]) -> tuple[str, Box] | None:
    """The CRS and the box of an estimated candidate's photo on the map."""
    if candidate.get("status") != "estimated" or candidate.get("homography") is None:
        return None
    width, height = candidate["target"]["width"], candidate["target"]["height"]
    corners = np.array([[0, 0, 1], [width, 0, 1], [width, height, 1], [0, height, 1]], float)
    mapped = corners @ np.asarray(candidate["homography"], float).T
    x, y = mapped[:, 0] / mapped[:, 2], mapped[:, 1] / mapped[:, 2]
    box = (float(x.min()), float(y.min()), float(x.max()), float(y.max()))
    return str(candidate["reference"]["crs"]), box


def overlaps(a: Box, b: Box) -> float:
    """The share of box `a` that box `b` covers."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height / ((a[2] - a[0]) * (a[3] - a[1]))


def _grown(box: Box) -> Box:
    dx, dy = (box[2] - box[0]) * GROW, (box[3] - box[1]) * GROW
    return box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def seed_reference(seed: Photo, settings: Settings) -> Path:
    """The seed's technical COG, rendered once; a photo recovered at hop 1 is rendered from
    the attempt that recovered it, in `apoios/` (EPIC-055)."""
    folder = settings.out / ("apoios" if seed.support else "seeds") / seed.pair_id
    raster = folder / "technical.tif"
    if not raster.is_file():
        product = None if settings.project is None else settings.project.product(seed.pose)
        render_photo(seed.path, seed.candidate, settings.output, None, folder, product=product)
    return raster


def _metric(verdict: Mapping[str, Any], name: str) -> float | None:
    found = verdict.get("metrics", {}).get(name)
    return None if found is None or found.get("value") is None else float(found["value"])


def mosaic_reference(references: Sequence[Photo], settings: Settings) -> Path:
    """The renders of several neighbours as one reference (EPIC-055 Lote 3, ADR-065): on
    the first one's grid, the first valid pixel wins (they are in rank order); outside
    every render is nodata 0, which the reference reader leaves out."""
    name = "+".join(r.pair_id for r in references)
    raster = settings.out / "mosaicos" / name / "technical.tif"
    if raster.is_file():
        return raster
    sources = [seed_reference(r, settings) for r in references]
    data, transform = merge(sources, nodata=0, method="first")
    with rasterio.open(sources[0]) as first:
        profile = {"crs": first.crs, "dtype": first.dtypes[0], "count": first.count}
    raster.parent.mkdir(parents=True, exist_ok=True)
    profile |= {"driver": "GTiff", "width": data.shape[2], "height": data.shape[1]}
    profile |= {"transform": transform, "nodata": 0, "tiled": True, "compress": "deflate"}
    with rasterio.open(raster, "w", **profile) as out:
        out.write(data)
    return raster


def _area(dependent: Photo, references: Sequence[Photo]) -> tuple[str, Box]:
    """The CRS and the window of the attempt: the dependent's own probable area, grown;
    with no candidate of its own (ADR-065), the references' whole area."""
    own = footprint(dependent.candidate)
    if own is not None:
        return own[0], _grown(own[1])
    areas = [a for a in (footprint(r.candidate) for r in references) if a is not None]
    if not areas:
        return "", (0.0, 0.0, 0.0, 0.0)
    boxes = [a[1] for a in areas]
    union = (
        min(b[0] for b in boxes), min(b[1] for b in boxes),
        max(b[2] for b in boxes), max(b[3] for b in boxes),
    )  # fmt: skip
    return areas[0][0], union


def attempt(dependent: Photo, references: Sequence[Photo], settings: Settings) -> g.Edge:
    """The intra edge of `dependent` through one neighbour, or a mosaic of several (the
    first is the edge's target, the rest its `mosaic`): verified or refused, with
    evidence. A dependent with no candidate of its own (EPIC-055, ADR-065) is matched in
    its neighbours' whole area: their renderings are all the reference there is."""
    crs, window = _area(dependent, references)
    if len(references) == 1:
        reference = seed_reference(references[0], settings)
    else:
        reference = mosaic_reference(references, settings)
    pair = pipeline.PairInput(
        candidate_id=dependent.pair_id,
        target_path=dependent.path,
        target_sha256=dependent.sha256,
        target_gsd_m=dependent.gsd_m,
        reference_path=reference,
        reference_sha256=_sha(reference),
        frame=homography.MapFrame(crs),
        window=window,
        mask=dependent.mask,
    )
    candidate, gcps = pipeline.georeference_with_gcps(pair, settings.matching, settings.external)
    document = homography.candidate_document(candidate)
    name = f"{dependent.pair_id}--{'+'.join(r.pair_id for r in references)}"
    folder = settings.out / "tentativas"
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / f"{name}.json", document)
    if gcps is not None:
        selection = gcp_selection_document(gcps, name, _sha(folder / f"{name}.json"))
        _write(folder / f"{name}.gcps.json", selection)
    verdict = sgv.verdict_document(
        sgv.verify(document, settings.sgv, dependent.gsd_m, crs, None, dependent.terrain)
    )
    _write(folder / f"{name}.verdict.json", verdict)
    accepted = verdict["verdict"] == "accepted"
    reason = "sgv_accepted" if accepted else _refusal(document, verdict)
    if settings.project is not None:  # no recovery but in the orthophoto (graph_project.py)
        settings.project.fit(folder / f"{name}.json")
        why = settings.project.judge(folder / f"{name}.json") if accepted else None
        accepted, reason = (False, why) if why is not None else (accepted, reason)
    evidence = g.Evidence(
        sgv.digest(document),
        sgv.digest(verdict),
        verdict["verdict"],
        _metric(verdict, "transfer_error_p50_m"),
        _metric(verdict, "coverage_cells"),
        _metric(verdict, "inlier_ratio"),
        pose_digest((folder, name)),  # the lineage of 1.3.0 (EPIC-056, ADR-066)
        pair.reference_sha256,
    )
    state = "verified" if accepted else "refused"
    first, *rest = (r.pair_id for r in references)
    return g.Edge(
        name, "intra", dependent.pair_id, first, state, reason, None, evidence,
        mosaic=tuple(rest),
    )  # fmt: skip


def pose_digest(pose: tuple[Path, str] | None) -> str | None:
    """The digest of a camera pose (`<name>.camera.json` in the folder), as the graph's
    lineage records it (EPIC-056, ADR-066); None where there is none."""
    if pose is None:
        return None
    path = pose[0] / f"{pose[1]}.camera.json"
    return sgv.digest(load(path, "pose de câmera")) if path.is_file() else None


def _refusal(candidate: Mapping[str, Any], verdict: Mapping[str, Any]) -> str:
    failure = candidate.get("failure")
    if failure is not None:
        return f"estimation_failed:{failure['code']}"
    return f"sgv_{verdict['verdict']}:{verdict.get('failure_class') or 'review'}"
