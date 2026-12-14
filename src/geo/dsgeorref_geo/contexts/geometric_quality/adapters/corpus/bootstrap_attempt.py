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
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.adapters.output.producing import render_photo
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.georeferencing.domain import output as out
from dsgeorref_geo.contexts.georeferencing.domain.gcps import gcp_selection_document
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import sgv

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


@dataclass(frozen=True)
class Settings:
    matching: homography.MatchingProfile
    sgv: sgv.SgvProfile
    output: out.OutputProfile
    out: Path
    external: tuple[Any, homography.MatcherUse] | None = None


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
        render_photo(seed.path, seed.candidate, settings.output, None, folder)
    return raster


def _metric(verdict: Mapping[str, Any], name: str) -> float | None:
    found = verdict.get("metrics", {}).get(name)
    return None if found is None or found.get("value") is None else float(found["value"])


def attempt(dependent: Photo, seed: Photo, settings: Settings) -> g.Edge:
    """The intra edge of `dependent` through `seed`: verified or refused, with evidence.
    A dependent with no candidate of its own (EPIC-055, ADR-065) is matched in the seed's
    whole area: its rendering is all the reference there is."""
    own = footprint(dependent.candidate)
    crs, box = own or footprint(seed.candidate) or ("", (0.0, 0.0, 0.0, 0.0))
    window = box if own is None else _grown(box)
    reference = seed_reference(seed, settings)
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
    name = f"{dependent.pair_id}--{seed.pair_id}"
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
    evidence = g.Evidence(
        sgv.digest(document),
        sgv.digest(verdict),
        verdict["verdict"],
        _metric(verdict, "transfer_error_p50_m"),
        _metric(verdict, "coverage_cells"),
        _metric(verdict, "inlier_ratio"),
    )
    reason = "sgv_accepted" if accepted else _refusal(document, verdict)
    state = "verified" if accepted else "refused"
    return g.Edge(name, "intra", dependent.pair_id, seed.pair_id, state, reason, None, evidence)


def _refusal(candidate: Mapping[str, Any], verdict: Mapping[str, Any]) -> str:
    failure = candidate.get("failure")
    if failure is not None:
        return f"estimation_failed:{failure['code']}"
    return f"sgv_{verdict['verdict']}:{verdict.get('failure_class') or 'review'}"
