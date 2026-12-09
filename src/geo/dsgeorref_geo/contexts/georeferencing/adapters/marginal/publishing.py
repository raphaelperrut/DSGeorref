"""The publication of a marginal metadata version (EPIC-048 Lote 3, REQ-MTD-001).

Like every BC-006 producer, the marginal metadata never publishes by itself: beside each
version (`metadados.json`) it leaves `metadados.publication-request.json`
(artifact-publication-request 1.0.0), and `dsgeorref ops artifactset-publish FOLDER
--request FOLDER/metadados.publication-request.json --root ROOT` turns it into an
immutable *support* ArtifactSet: one MARGINAL_METADATA artifact (PRIMARY, profile
AVP-METADATA-1, checked against marginal-metadata 1.0.0). Its lineage, by SHA-256: the
photo, the analysis mask and the regions it was read from; a reviewed version adds the
version it reviews and the review file, so each set points to the one before it.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ...domain import marginal as mg
from ..publication import input_id, item, request

SUFFIX = ".publication-request.json"
SCHEMA = "marginal-metadata/1.0.0"


def request_path(out: Path) -> Path:
    """`metadados.json` -> `metadados.publication-request.json`, in the same folder."""
    return out.with_name(out.stem + SUFFIX)


def metadata_request(
    document: Mapping[str, Any], name: str, step: str, extra: Sequence[str] = ()
) -> dict[str, Any]:
    """The request of the version `document`, written as `name`; `step` is `extract` or
    `review`; `extra`: the SHA-256 of the reviewed version and of the review file."""
    inputs = [document["photo"]["sha256"], document["mask_sha256"]]
    inputs += [s for s in (document["regions_sha256"], *extra) if s is not None]
    origin = [input_id(s) for s in dict.fromkeys(inputs)]
    artifact = item(
        name,
        "MARGINAL_METADATA",
        "marginal-metadata",
        "application/json",
        "PRIMARY",
        origin,
        schema=SCHEMA,
    )
    component = f"georeferencing.marginal.{step}"
    project = f"photo:{document['photo']['sha256']}"
    return request(project, (component, mg.METADATA_SCHEMA_VERSION), inputs, [artifact])


def parse_for_publication(document: Any) -> Mapping[str, Any]:
    """The reader BC-013 borrows for the profile AVP-METADATA-1 (fail closed)."""
    found = mg.parse_metadata(document)
    return {"photo_sha256": found.photo_sha256, "parent_sha256": found.parent_sha256}
