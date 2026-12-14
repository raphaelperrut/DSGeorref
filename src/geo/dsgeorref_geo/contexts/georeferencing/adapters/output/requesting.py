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

from collections.abc import Callable, Mapping
from typing import Any

from ..publication import input_id, item, request

COG = "image/tiff; application=geotiff; profile=cloud-optimized"
TIFF = "image/tiff; application=geotiff"
VALIDITY = {"0": "outside_photo", "255": "valid"}


def render_request(
    report: Mapping[str, Any],
    project: str,
    files: set[str],
    named: Callable[[str], str] = str,
) -> dict[str, Any]:
    """`report`: render.json; `files`: what is in the render folder; `named`: the file name
    each fixed name has (the photo's original name in a shared folder, producing.Names)."""
    operational = bool(report["operational"])
    photo, source = report["photo_sha256"], report["candidate_sha256"]
    artifacts = _artifacts([input_id(photo), input_id(source)], operational, named, files)
    inputs = [photo, source, report["profile"]["sha256"]]
    component = "georeferencing.output" if operational else "georeferencing.output.demonstration"
    return request(project, (component, str(report["schema_version"])), inputs, artifacts)


def _artifacts(
    origin: list[str], operational: bool, named: Callable[[str], str], files: set[str]
) -> list[dict[str, Any]]:
    primary, delivery = ("PRIMARY", "SUPPORTING") if operational else ("EVIDENCE", "EVIDENCE")
    json_ = "application/json"
    technical = {"grid": "technical", "output_role": "canonical"}
    derivative = {"grid": "delivery", "output_role": "derivative"}
    artifacts = [
        item(named("technical.tif"), "COG_RASTER", "technical", COG, primary, origin, **technical),
        item(named("delivery.tif"), "COG_RASTER", "delivery", COG, delivery, origin, **derivative),
    ]
    for kind in ("technical", "delivery"):
        name, lineage = named(f"{kind}.validity.tif"), [kind]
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
    grid = ("QUALITY_REPORT", "output-grid", json_, "DIAGNOSTIC", [origin[1]])
    summary = ("QUALITY_REPORT", "render", json_, "EVIDENCE", ["technical", "delivery"])
    artifacts += [item(named("output-grid.json"), *grid), item(named("render.json"), *summary)]
    verdict = ("SGV_REPORT", "sgv-verdict", json_, "EVIDENCE", [origin[1]])
    if named("sgv-verdict.json") in files:
        artifacts.append(item(named("sgv-verdict.json"), *verdict, schema="sgv-verdict/2.0.0"))
    trace = ("PROVENANCE_MANIFEST", "provenance", json_, "MANIFEST", ["render"])
    if named("provenance.json") in files:
        artifacts.append(item(named("provenance.json"), *trace))
    return artifacts
