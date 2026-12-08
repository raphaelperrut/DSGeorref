"""The SGV gate of a publication (EPIC-046 Lote 2, REQ-ART-003, decision D1 of the Owner).

A set whose PRIMARY artifact is a georeferenced raster (COG or GeoTIFF) is a *result*:
it is published only when it carries an SGV report whose verdict is `accepted` or
`reviewable` for the very candidate the raster comes from, that is, a candidate SHA-256
equal to one of the inputs the PRIMARY names in its lineage. No report, a `rejected` one,
or one about another candidate: `ARTIFACT_NOT_AUTHORIZED`. Sets without such a PRIMARY
(masks, corpus evidence, demonstrations from ground truth) are *support* and need no SGV.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from .errors import ArtifactSetError

RESULT_KINDS = ("COG_RASTER", "GEOTIFF_INTERMEDIATE")
ALLOWED = ("accepted", "reviewable")


def needs_sgv(descriptors: Sequence[Mapping[str, Any]]) -> bool:
    return any(d["role"] == "PRIMARY" and d["artifact_kind"] in RESULT_KINDS for d in descriptors)


def sgv_gate(
    descriptors: Sequence[Mapping[str, Any]],
    inputs: Sequence[Mapping[str, str]],
    verdicts: Mapping[str, Mapping[str, Any]],
) -> None:
    """`verdicts`: the SGV reports of the set, already parsed, by artifact id."""
    if not needs_sgv(descriptors):
        return
    primary = next(d for d in descriptors if d["role"] == "PRIMARY")
    shas = {i["artifact_id"]: i["sha256"] for i in inputs}
    candidates = {shas[i] for i in primary.get("lineage_inputs", []) if i in shas}
    for verdict in verdicts.values():
        if verdict["candidate_sha256"] in candidates:
            if verdict["verdict"] in ALLOWED:
                return
            raise ArtifactSetError(
                "ARTIFACT_NOT_AUTHORIZED", f"SGV {verdict['verdict']}: resultado não publicável"
            )
    raise ArtifactSetError(
        "ARTIFACT_NOT_AUTHORIZED", "resultado sem relatório do SGV do candidato de origem"
    )
