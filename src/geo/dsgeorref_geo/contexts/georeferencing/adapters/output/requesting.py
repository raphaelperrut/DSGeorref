"""The publication request of a render (EPIC-046 Lote 3, REQ-ART-003).

What `ops georef-render` and `ops georef-render-demo` made, as BC-013 artifacts:

| file | kind | role |
|---|---|---|
| technical.tif | COG_RASTER | PRIMARY (operational) or EVIDENCE (demonstration) |
| delivery.tif | COG_RASTER | SUPPORTING (operational) or EVIDENCE |
| technical/delivery.validity.tif | VALIDITY_MASK | SUPPORTING |
| sgv-verdict.json | SGV_REPORT | EVIDENCE (operational: the SGV gate reads it) |
| output-grid.json, render.json | QUALITY_REPORT | DIAGNOSTIC, EVIDENCE |
| provenance.json | PROVENANCE_MANIFEST | MANIFEST (with a lineage) |

Inputs: the photo, the candidate (or the ground truth of a demonstration) and the output
profile, by SHA-256. An operational render is a *result*: it publishes only with the
verdict of its own candidate, accepted or reviewable. A demonstration from ground truth
has no PRIMARY: it is support, never a result.
"""

from collections.abc import Mapping
from typing import Any

from ..publication import input_id, item, request

COG = "image/tiff; application=geotiff; profile=cloud-optimized"
TIFF = "image/tiff; application=geotiff"
VALIDITY = {"0": "outside_photo", "255": "valid"}


def render_request(report: Mapping[str, Any], project: str, files: set[str]) -> dict[str, Any]:
    """`report`: render.json; `files`: what is in the render folder."""
    operational = bool(report["operational"])
    photo, source = report["photo_sha256"], report["candidate_sha256"]
    origin = [input_id(photo), input_id(source)]
    primary, delivery = ("PRIMARY", "SUPPORTING") if operational else ("EVIDENCE", "EVIDENCE")
    json_ = "application/json"
    technical = {"grid": "technical", "output_role": "canonical"}
    derivative = {"grid": "delivery", "output_role": "derivative"}
    artifacts = [
        item("technical.tif", "COG_RASTER", "technical", COG, primary, origin, **technical),
        item("delivery.tif", "COG_RASTER", "delivery", COG, delivery, origin, **derivative),
    ]
    for kind in ("technical", "delivery"):
        name, lineage = f"{kind}.validity.tif", [kind]
        artifacts.append(
            item(
                name,
                "VALIDITY_MASK",
                f"{kind}-validity",
                TIFF,
                "SUPPORTING",
                lineage,
                classes=VALIDITY,
            )
        )
    artifacts += [
        item("output-grid.json", "QUALITY_REPORT", "output-grid", json_, "DIAGNOSTIC", [origin[1]]),
        item(
            "render.json", "QUALITY_REPORT", "render", json_, "EVIDENCE", ["technical", "delivery"]
        ),
    ]
    if "sgv-verdict.json" in files:
        verdict = ("sgv-verdict.json", "SGV_REPORT", "sgv-verdict", json_, "EVIDENCE", [origin[1]])
        artifacts.append(item(*verdict, schema="sgv-verdict/2.0.0"))
    if "provenance.json" in files:
        trace = (
            "provenance.json",
            "PROVENANCE_MANIFEST",
            "provenance",
            json_,
            "MANIFEST",
            ["render"],
        )
        artifacts.append(item(*trace))
    inputs = [photo, source, report["profile"]["sha256"]]
    component = "georeferencing.output" if operational else "georeferencing.output.demonstration"
    return request(project, (component, str(report["schema_version"])), inputs, artifacts)
