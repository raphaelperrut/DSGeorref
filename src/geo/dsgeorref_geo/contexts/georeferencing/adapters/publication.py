"""The publication request a BC-006 producer leaves beside its outputs (EPIC-046 Lote 3).

BC-006 never publishes by itself: it writes `publication-request.json`
(artifact-publication-request 1.0.0, BC-013) next to what it made, and
`dsgeorref ops artifactset-publish FOLDER --request FOLDER/publication-request.json --root
ROOT` turns it into an immutable ArtifactSet, after every validator and the SGV gate.

Ids are derived, never random, so the same input is always the same input: an input is
`uuid5(URL, "dsgeorref:sha256:<sha256>")`; a project the corpus or the photo names is
`uuid5(URL, "dsgeorref:project:<name>")`.
"""

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio

REQUEST = "publication-request.json"
REQUEST_VERSION = "1.0.0"


def input_id(sha256: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dsgeorref:sha256:{sha256}"))


def project_id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dsgeorref:project:{name}"))


def software_bill() -> list[dict[str, str]]:
    return [
        {"name": "gdal", "version": rasterio.__gdal_version__},
        {"name": "rasterio", "version": rasterio.__version__},
        {"name": "numpy", "version": np.__version__},
        {"name": "opencv", "version": cv2.__version__},
    ]


def request(
    project: str,
    producer: tuple[str, str],
    inputs: Iterable[str],
    artifacts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """The request: `inputs` by SHA-256 (in order, without repeats)."""
    shas = list(dict.fromkeys(inputs))
    return {
        "schema_version": REQUEST_VERSION,
        "project_id": project_id(project),
        "artifact_set_version": 1,
        "producer": {"component": producer[0], "version": producer[1], "execution_id": None},
        "inputs": [{"artifact_id": input_id(s), "sha256": s} for s in shas],
        "lineage": {
            "processing_plan_id": None,
            "software_bill": software_bill(),
            "parent_artifact_set_ids": [],
        },
        "artifacts": [dict(a) for a in artifacts],
    }


def item(
    name: str,
    kind: str,
    logical: str,
    media: str,
    role: str,
    lineage: Sequence[str],
    **properties: Any,
) -> dict[str, Any]:
    """One artifact of the request, at the same path in the folder and in the set."""
    return {
        "source": name, "relative_path": name, "artifact_kind": kind, "logical_name": logical,
        "media_type": media, "role": role, "lineage_inputs": list(lineage),
        "properties": properties,
    }  # fmt: skip


def write_request(folder: Path, document: Mapping[str, Any], name: str = REQUEST) -> None:
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    (folder / name).write_text(text, encoding="utf-8")
