"""The provenance of a render (EPIC-044 Lote 3, REQ-CRS-006): a BC-013 provenance
document 1.0.0 that ties the published outputs of a photo to what made them.

- artifact set: every file of the output folder (both COGs, both validity masks, the
  output grid and render.json), by the SHA-256 of their bytes;
- inputs: what the caller names (the photo as a corpus asset, the candidate and the
  verdict as members of the georeference artifact set);
- activity `render`: start and end, and the runner (the inverse homography, or for the
  orthophoto the camera over the terrain model (`camera_dem_remap`, EPIC-111), sampled by
  cv2.remap with the profile's resampling, the edge margin and the library versions);
- policies: the output profile, plus what the caller names (the SGV profile that
  accepted the photo);
- outcome: succeeded, with the SGV verdict.
The technical COG is the canonical output; the delivery COG (EPSG:4674) is a derivative of
the same photo and homography, rendered straight from the original, never a replacement:
both are items of the same artifact set and carry the same lineage.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from ...domain import output as out
from ...domain.output.grid import EDGE
from ..pipeline import libraries, program

RUNNER_ID, RUNNER_VERSION = "render-cog", "1.0.0"
MEDIA = {
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".json": "application/json",
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def provenance_digest(document: Mapping[str, Any]) -> str:
    """The digest BC-013 knows a provenance document by: canonical JSON, UTF-8."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def runner(profile: out.OutputProfile, method: str = "inverse_homography_remap") -> dict[str, Any]:
    return {
        "runner_id": RUNNER_ID,
        "runner_version": RUNNER_VERSION,
        "kind": "classic",
        "model": None,
        "device": {"kind": "cpu", "name": None},
        "precision": "fp32",
        "preprocessing": [
            {
                "step": method,
                "params": {"imagery": profile.imagery_resampling, "edge_margin_px": EDGE},
            }
        ],
        "seed": None,
        "libraries": libraries() | program(),
    }


def render_provenance(
    lineage: Mapping[str, Any],
    files: Sequence[tuple[str, str]],
    profile: out.OutputProfile,
    times: tuple[str, str],
) -> dict[str, Any]:
    """`lineage`: artifact_set (id), project, retention, inputs, policies and verdict;
    `files`: (name, SHA-256) of every published file."""
    items = [
        {"name": name, "media_type": MEDIA[name[name.rfind(".") :]], "sha256": sha}
        for name, sha in files
    ]
    policy = {
        "kind": "output_profile",
        "id": profile.profile_id,
        "version": profile.profile_version,
        "sha256": profile.sha256,
    }
    return {
        "schema_version": "1.0.0",
        "artifact_set": {
            "id": lineage["artifact_set"],
            "project": lineage["project"],
            "retention": lineage["retention"],
            "items": items,
        },
        "inputs": [dict(i) for i in lineage["inputs"]],
        "activity": {
            "operation": "render",
            "started_at": times[0],
            "ended_at": times[1],
            "runner": runner(profile, lineage.get("method", "inverse_homography_remap")),
            "job": None,
        },
        "policies": [policy, *(dict(p) for p in lineage["policies"])],
        "outcome": {"status": "succeeded", "verdict": dict(lineage["verdict"])},
    }
