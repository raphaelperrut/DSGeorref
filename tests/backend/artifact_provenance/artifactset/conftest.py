"""A small ArtifactSet bundle built by hand: a COG in SIRGAS 2000, an analysis mask in
photo space, an SGV report and a mask preview, with their manifest 2.0.0."""

import hashlib
import json
import uuid
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.artifact_provenance.domain import artifactset as ast
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

WHEN = "2026-12-08T05:00:00+00:00"
SET_ID, PROJECT = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
IDS = {
    name: str(uuid.uuid5(uuid.NAMESPACE_URL, name))
    for name in ("cog", "mask", "sgv", "png", "photo")
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cog(path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (np.arange(256 * 256, dtype=np.uint32) % 251).astype(np.uint8).reshape(1, 256, 256)
    transform = from_origin(-48.0, -15.0, 0.0001, 0.0001)
    profile = {"driver": "COG", "width": 256, "height": 256, "count": 1, "dtype": "uint8",
               "crs": "EPSG:4674", "transform": transform, "nodata": 0, "compress": "DEFLATE",
               "blocksize": 128, "overview_count": 1}  # fmt: skip
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data)
    return {"crs": "EPSG:4674", "bbox": [-48.0, -15.0256, -47.9744, -15.0], "shape": [256, 256],
            "resolution": [0.0001, 0.0001], "nodata": 0.0, "pixel_is_area": True,
            "bands": [{"index": 1, "data_type": "uint8"}]}  # fmt: skip


def _mask(path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(
            path, "w", driver="GTiff", width=40, height=30, count=1, dtype="uint8"
        ) as dst,
    ):
        dst.write(np.zeros((1, 30, 40), np.uint8))
    return {"crs": None, "shape": [30, 40], "bands": [{"index": 1, "data_type": "uint8"}]}


def descriptor(
    folder: Path,
    name: str,
    kind: str,
    relative: str,
    media: str,
    role: str,
    profile: str,
    geo: Any = None,
) -> dict[str, Any]:
    path = folder / relative
    return {"artifact_id": IDS[name], "artifact_kind": kind, "logical_name": name,
            "relative_path": relative, "media_type": media, "size_bytes": path.stat().st_size,
            "sha256": _sha(path), "role": role, "validation_profile_id": profile,
            "created_at": WHEN, "geospatial": geo, "lineage_inputs": [IDS["photo"]],
            "properties": {}}  # fmt: skip


def write_manifest(folder: Path, document: dict[str, Any]) -> dict[str, Any]:
    sealed = ast.sealed(document)
    (folder / "manifest.json").write_text(
        json.dumps(sealed, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return sealed


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    folder = tmp_path / "set"
    cog, mask = _cog(folder / "results/georef.tif"), _mask(folder / "mask/analysis-mask.tif")
    (folder / "reports").mkdir()
    (folder / "reports/sgv.json").write_text('{"verdict":"accepted"}', encoding="utf-8")
    (folder / "previews").mkdir()
    import cv2

    cv2.imwrite(str(folder / "previews/mask.png"), np.zeros((10, 10, 3), np.uint8))
    tiff = "image/tiff; application=geotiff"
    artifacts = [
        descriptor(
            folder,
            "cog",
            "COG_RASTER",
            "results/georef.tif",
            f"{tiff}; profile=cloud-optimized",
            "PRIMARY",
            "AVP-COG-1",
            cog,
        ),
        descriptor(
            folder,
            "mask",
            "ANALYSIS_MASK",
            "mask/analysis-mask.tif",
            tiff,
            "SUPPORTING",
            "AVP-MASK-1",
            mask,
        ),
        descriptor(
            folder,
            "sgv",
            "SGV_REPORT",
            "reports/sgv.json",
            "application/json",
            "EVIDENCE",
            "AVP-JSON-1",
        ),
        descriptor(
            folder,
            "png",
            "MASK_PREVIEW",
            "previews/mask.png",
            "image/png",
            "PREVIEW",
            "AVP-PREVIEW-1",
        ),
    ]
    artifacts[3]["lineage_inputs"] = [IDS["mask"]]
    write_manifest(folder, {
        "schema_version": "2.0.0", "artifact_set_id": SET_ID, "artifact_set_version": 1,
        "project_id": PROJECT, "attempt_id": None,
        "producer": {"component": "georeferencing", "version": "1.0.0", "execution_id": None},
        "created_at": WHEN, "inputs": [{"artifact_id": IDS["photo"], "sha256": "a" * 64}],
        "artifacts": artifacts,
        "lineage": {"processing_plan_id": None, "parent_artifact_set_ids": [],
                    "software_bill": [{"name": "gdal", "version": "3"}]},
        "publication": {"status": "PUBLISHED", "staging_id": "staging-1", "published_at": WHEN},
        "root_digest": "0" * 64,
    })  # fmt: skip
    return folder
