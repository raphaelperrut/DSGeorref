"""The publication request of an analysis mask (EPIC-046 Lote 3, REQ-ART-003).

A mask folder becomes a *support* ArtifactSet (no SGV needed): `analysis-mask.tif`
(ANALYSIS_MASK, PRIMARY, its classes declared so the profile checks every pixel value)
and `analysis-mask.json` (QUALITY_REPORT, EVIDENCE). Inputs, by SHA-256: the photo and
the mask profile; a corrected version adds the version it corrects (its analysis-mask.json)
and every correction file, so the new set points to the one before it.
"""

from collections.abc import Mapping
from typing import Any

from ...domain import masking as mk
from ..publication import input_id, item, request

TIFF = "image/tiff; application=geotiff"


def mask_request(document: Mapping[str, Any], parent: str | None = None) -> dict[str, Any]:
    """`document`: the analysis-mask.json; `parent`: SHA-256 of the version corrected."""
    photo = document["photo"]["sha256"]
    inputs = [photo, document["profile"]["sha256"]]
    if parent is not None:
        inputs += [parent, *(c["sha256"] for c in document["corrections"])]
    classes = {str(k): v for k, v in mk.CLASSES.items()}
    origin = [input_id(s) for s in inputs]
    document_item = ("analysis-mask.json", "QUALITY_REPORT", "mask-document", "application/json")
    artifacts = [
        item(
            "analysis-mask.tif", "ANALYSIS_MASK", "mask", TIFF, "PRIMARY", origin, classes=classes
        ),
        item(*document_item, "EVIDENCE", ["mask"]),
    ]
    algorithm = document["algorithm"]
    component = f"georeferencing.masking.{algorithm['id']}"
    return request(f"photo:{photo}", (component, algorithm["version"]), inputs, artifacts)
