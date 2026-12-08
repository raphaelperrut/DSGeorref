"""The georeferenced outputs of one photo (EPIC-044 Lote 2): its output grid, the technical
and the delivery COG with their validity masks, each validated, then published at once.

All is written in a staging folder next to the destination; only when both COGs and both
masks pass the validator, and the photo still has the registered SHA-256, is the staging
folder renamed to the destination, in one step. A destination that already exists is
never overwritten (outputs are immutable: a new render goes to a new folder). On any
failure nothing is published and the staging folder is removed.

Files: `output-grid.json`, `technical.tif`, `technical.validity.tif`, `delivery.tif`,
`delivery.validity.tif` and `render.json` (what was made, by SHA-256).
"""

import json
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import homography as hg
from ...domain import output as out
from .cog import write_cog, write_validity
from .crs import transforms
from .rendering import InputChanged, Photo, file_sha256, read_photo, write_intermediate
from .validating import validate_cog, validate_validity

KINDS = ("technical", "delivery")
RENDER_SCHEMA_VERSION = "1.0.0"


class OutputInvalid(hg.GeoreferencingError):
    """A COG or a mask that does not pass the validator: never published."""


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _kind(
    kind: str,
    photo: Photo,
    candidate: hg.HomographyCandidate,
    document: Mapping[str, Any],
    profile: out.OutputProfile,
    staging: Path,
) -> dict[str, Any]:
    if candidate.homography is None:
        raise out.OutputRefused("candidato sem homografia: nada a renderizar")
    grid = out.grid_from(document[kind])
    crs = transforms(candidate.frame.crs, profile.delivery_crs)
    to_technical = crs.to_technical if kind == "delivery" else None
    raw, mask_raw = staging / f"{kind}.raw.tif", staging / f"{kind}.mask.raw.tif"
    valid = write_intermediate(raw, photo, grid, candidate.homography, profile, to_technical)
    tags = {
        "DSGEOREF_GRID": kind,
        "DSGEOREF_OUTPUT_PROFILE": f"{profile.profile_id}@{profile.profile_version}",
        "DSGEOREF_OUTPUT_PROFILE_SHA256": profile.sha256,
        "DSGEOREF_CANDIDATE_SHA256": str(document["candidate"]["sha256"]),
        "DSGEOREF_PHOTO_SHA256": candidate.target_sha256,
    }
    raster, validity = staging / f"{kind}.tif", staging / f"{kind}.validity.tif"
    write_cog(raw, raster, profile, tags)
    write_validity(raw, mask_raw, validity, profile)
    raw.unlink()
    mask_raw.unlink()
    problems = validate_cog(raster, profile, grid, validity) + validate_validity(
        validity, profile, grid
    )
    if problems:
        raise OutputInvalid(f"{kind}: " + "; ".join(problems))
    return {
        "grid": kind,
        "crs": grid.crs,
        "file": {"name": raster.name, "sha256": file_sha256(raster)},
        "validity": {"name": validity.name, "sha256": file_sha256(validity)},
        "valid_pixels": valid,
        "pixels": grid.width * grid.height,
    }


def render_photo(
    photo_path: Path,
    candidate_document: Mapping[str, Any],
    profile: out.OutputProfile,
    capture: out.CaptureMetadata | None,
    destination: Path,
) -> dict[str, Any]:
    """Render, validate and publish the outputs of an accepted candidate's photo."""
    if destination.exists():
        raise OutputInvalid(f"destino já existe, saídas são imutáveis: {destination.name}")
    candidate = hg.parse_candidate(candidate_document)
    digest = out.canonical_digest(candidate_document)
    crs = transforms(candidate.frame.crs, profile.delivery_crs)
    document = out.output_grid(candidate, digest, profile, capture, crs)
    photo = read_photo(photo_path, candidate.target_sha256, profile)
    if photo.size != candidate.target_size:
        raise InputChanged("a foto não tem o tamanho do candidato")
    staging = destination.parent / f".staging-{destination.name}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        made = [_kind(k, photo, candidate, document, profile, staging) for k in KINDS]
        if file_sha256(photo_path) != candidate.target_sha256:
            raise InputChanged("a foto mudou durante a renderização")
        report = {
            "schema_version": RENDER_SCHEMA_VERSION,
            "photo_sha256": candidate.target_sha256,
            "candidate_sha256": digest,
            "profile": profile.reference(),
            "output_grid_sha256": out.canonical_digest(document),
            "outputs": made,
            "warnings": list(document["resolution"]["warnings"]),
        }
        _write(staging / "output-grid.json", document)
        _write(staging / "render.json", report)
        staging.rename(destination)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return report
