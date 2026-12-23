"""The georeferenced outputs of one photo (EPIC-044 Lotes 2 and 3): its output grid, the
technical and the delivery COG with their validity masks, each validated, their
provenance, then published at once.

All is written in a staging folder next to the destination; only when both COGs and both
masks pass the validator, and the photo still has the registered SHA-256, is the staging
folder renamed to the destination, in one step. A destination that already exists is
never overwritten (outputs are immutable: a new render goes to a new folder). On any
failure nothing is published and the staging folder is removed.

Roles (REQ-CRS-006): `technical.tif` is the canonical output, in the CRS of the reference
the homography maps to, or in SIRGAS 2000 / UTM when the output profile says so (crs.py);
`delivery.tif` (EPSG:4674) is a derivative of the same photo and homography, rendered
straight from the original, never a replacement. Tags `DSGEOREF_ROLE` say which is which;
both are in the same provenance, with the same inputs.

Files: `output-grid.json`, `technical.tif`, `technical.validity.tif`, `delivery.tif`,
`delivery.validity.tif`, `render.json` (what was made, by SHA-256), with a lineage,
`provenance.json` (BC-013 provenance document of the render), with a verdict,
`sgv-verdict.json` (the SGV's verdict on the candidate rendered) and
`publication-request.json` (EPIC-046 Lote 3, requesting.py), for `ops artifactset-publish`
to make the folder an immutable ArtifactSet; until then the folder is a work product.

With `Names(stem)` (the photo's original name, `ops georef-render`), the files of every
photo share one folder and carry that name: `<stem>_georref_epsg_<code>.tif` for each COG
(the EPSG code of its CRS; 4674 for the delivery
one), its `.validity.tif`, and `<stem>_georref.render.json`, `.provenance.json`,
`.publication-request.json` and the rest. Each file is moved in only after all of the
photo's files passed, and none of the photo's names may already be there.
"""

import glob
import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...domain import homography as hg
from ...domain import output as out
from ..publication import REQUEST, write_request
from .cog import write_cog, write_validity
from .crs import output_transforms
from .ortho import Product, area, dem_summary, lineage_of, locator
from .ortho import tags as product_tags
from .provenancing import now, provenance_digest, render_provenance
from .rendering import InputChanged, Photo, file_sha256, read_photo, write_intermediate
from .requesting import render_request
from .validating import validate_cog, validate_validity

KINDS = ("technical", "delivery")
ROLES = {"technical": "canonical", "delivery": "derivative"}
RENDER_SCHEMA_VERSION = "1.1.0"  # 1.1.0: product (EPIC-111 Lote 4)
HOMOGRAPHY = Product("homography", "not_requested")  # rendered without a georef project


class OutputInvalid(hg.GeoreferencingError):
    """A COG or a mask that does not pass the validator: never published."""


@dataclass(frozen=True)
class Source:
    """What is rendered: a homography for a photo, and what it is known by."""

    renderable: out.Renderable
    sha256: str  # of the candidate (or, in a demonstration, of the ground truth)
    operational: bool = True
    verdict: Mapping[str, Any] | None = None  # the SGV's verdict on this candidate
    project: str = "dsgeorref"  # what the publication request names the project by
    product: Product = HOMOGRAPHY  # the rule's answer (ADR-062)


@dataclass(frozen=True)
class Names:
    """The file names of a render. Without a stem, the photo's own folder with the fixed
    names (`technical.tif`, `render.json`, ...). With the photo's original name as stem, the
    files of every photo share one folder: `<stem>_georref_epsg_<code>.tif` for each COG
    (the EPSG code of its CRS), `.validity.tif` next to it, and `<stem>_georref.<name>` for
    the rest (render.json, provenance.json, ...)."""

    stem: str | None = None
    codes: tuple[tuple[str, str], ...] = ()  # (kind, EPSG code) once the grids are known

    def bound(self, technical: str, delivery: str) -> "Names":
        return Names(self.stem, (("technical", _code(technical)), ("delivery", _code(delivery))))

    def file(self, name: str) -> str:
        if self.stem is None:
            return name
        kind, _, rest = name.partition(".")
        codes = dict(self.codes)
        if kind in codes and rest in ("tif", "validity.tif"):
            return f"{self.stem}_georref_epsg_{codes[kind]}.{rest}"
        return f"{self.stem}_georref.{name}"


def _code(crs: str) -> str:
    authority, _, code = crs.partition(":")
    if authority.upper() != "EPSG" or not code.isdigit():
        raise out.OutputRefused(f"CRS sem código EPSG para o nome do arquivo: {crs}")
    return code


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _tags(
    kind: str, source: Source, profile: out.OutputProfile, dem: Mapping[str, Any] | None
) -> dict[str, str]:
    return product_tags(dem, source.product) | {
        "DSGEOREF_GRID": kind,
        "DSGEOREF_ROLE": ROLES[kind],
        "DSGEOREF_OPERATIONAL": "yes" if source.operational else "no (demonstração)",
        "DSGEOREF_OUTPUT_PROFILE": f"{profile.profile_id}@{profile.profile_version}",
        "DSGEOREF_OUTPUT_PROFILE_SHA256": profile.sha256,
        "DSGEOREF_CANDIDATE_SHA256": source.sha256,
        "DSGEOREF_PHOTO_SHA256": source.renderable.target_sha256,
    }


def _kind(
    kind: str,
    photo: Photo,
    source: Source,
    document: Mapping[str, Any],
    profile: out.OutputProfile,
    staging: Path,
    terrain: Any = None,
    names: Names = Names(),
) -> dict[str, Any]:
    """`terrain`: the terrain model window when the orthophoto was chosen."""
    homography = source.renderable.homography
    if homography is None:
        raise out.OutputRefused("candidato sem homografia: nada a renderizar")
    grid = out.grid_from(document[kind])
    crs = output_transforms(homography, source.renderable.target_size, profile)
    to_technical = crs.to_technical if kind == "delivery" else None
    if kind == "technical" and crs.technical is not None:
        to_technical = crs.technical.to_map
    raw, mask_raw = staging / f"{kind}.raw.tif", staging / f"{kind}.mask.raw.tif"
    pose, dem = source.product.pose, None
    locate = None
    if terrain is not None and pose is not None:
        locate, dem = locator(grid, pose, terrain, to_technical), dem_summary(terrain.provenance)
    valid = write_intermediate(raw, photo, grid, homography, profile, to_technical, locate)
    raster = staging / names.file(f"{kind}.tif")
    validity = staging / names.file(f"{kind}.validity.tif")
    write_cog(raw, raster, profile, _tags(kind, source, profile, dem))
    write_validity(raw, mask_raw, validity, profile)
    raw.unlink()
    mask_raw.unlink()
    problems = validate_cog(raster, profile, grid, validity)
    problems += validate_validity(validity, profile, grid)
    if problems:
        raise OutputInvalid(f"{kind}: " + "; ".join(problems))
    return {
        "grid": kind,
        "role": ROLES[kind],
        "crs": grid.crs,
        "file": {"name": raster.name, "sha256": file_sha256(raster)},
        "validity": {"name": validity.name, "sha256": file_sha256(validity)},
        "valid_pixels": valid,
        "pixels": grid.width * grid.height,
    }


def _publish(
    staging: Path,
    report: dict[str, Any],
    profile: out.OutputProfile,
    lineage: Mapping[str, Any] | None,
    started: str,
    names: Names = Names(),
) -> None:
    _write(staging / names.file("render.json"), report)
    if lineage is not None:
        files = sorted((f.name, file_sha256(f)) for f in staging.iterdir())
        document = render_provenance(lineage, files, profile, (started, now()))
        _write(staging / names.file("provenance.json"), document)
        report["provenance_sha256"] = provenance_digest(document)


def _terrain(source: Source, document: Mapping[str, Any], crs: out.Transforms) -> tuple[Any, Any]:
    """The terrain model over the technical grid, in the homography's map CRS (the pose's),
    read once, when the orthophoto was chosen."""
    product, homography = source.product, source.renderable.homography
    if (
        homography is None
        or product.product != "orthophoto"
        or product.window is None
        or product.pose is None
    ):
        return None, None
    grid = out.grid_from(document["technical"])
    terrain = product.window(area(grid, crs.technical), homography.frame.crs)
    return terrain, dem_summary(terrain.provenance)


def render_source(
    photo_path: Path,
    source: Source,
    profile: out.OutputProfile,
    capture: out.CaptureMetadata | None,
    destination: Path,
    lineage: Mapping[str, Any] | None = None,
    names: Names = Names(),
) -> dict[str, Any]:
    """Render, validate and publish the outputs of a source's photo. With `names.stem`,
    `destination` is the folder the files of every photo share."""
    started, renderable = now(), source.renderable
    if renderable.homography is None:
        raise out.OutputRefused("candidato sem homografia: nada a renderizar")
    crs = output_transforms(renderable.homography, renderable.target_size, profile)
    names = names.bound(crs.technical_crs(renderable.homography.frame.crs), profile.delivery_crs)
    _free(destination, names)
    document = out.output_grid(renderable, source.sha256, profile, capture, crs)
    terrain, dem = _terrain(source, document, crs)
    if dem is not None and lineage is not None:
        inputs, policy = lineage_of(dem)
        lineage = {
            **lineage,
            "inputs": [*lineage["inputs"], *inputs],
            "policies": [*lineage["policies"], policy],
            "method": "camera_dem_remap",
        }
    photo = read_photo(photo_path, renderable.target_sha256, profile)
    if photo.size != renderable.target_size:
        raise InputChanged("a foto não tem o tamanho do candidato")
    staging = _staging(destination, names)
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        made = [_kind(k, photo, source, document, profile, staging, terrain, names) for k in KINDS]
        if file_sha256(photo_path) != renderable.target_sha256:
            raise InputChanged("a foto mudou durante a renderização")
        _write(staging / names.file("output-grid.json"), document)
        report = {
            "schema_version": RENDER_SCHEMA_VERSION,
            "operational": source.operational,
            "photo_sha256": renderable.target_sha256,
            "candidate_sha256": source.sha256,
            "profile": profile.reference(),
            "output_grid_sha256": out.canonical_digest(document),
            "outputs": made,
            "product": {**source.product.document(), "dem": dem},
            "warnings": list(document["resolution"]["warnings"]),
        }
        _publish(staging, report, profile, lineage, started, names)
        if source.verdict is not None:  # evidence for the publication, an input of the render
            _write(staging / names.file("sgv-verdict.json"), source.verdict)
        files = {f.name for f in staging.iterdir()}
        request = render_request(report, source.project, files, names.file)
        write_request(staging, request, names.file(REQUEST))
        _place(staging, destination, names)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return report


def _free(destination: Path, names: Names) -> None:
    """Outputs are immutable: a destination already there is never written over."""
    if names.stem is None and destination.exists():
        raise OutputInvalid(f"destino já existe, saídas são imutáveis: {destination.name}")
    if names.stem is not None and any(destination.glob(f"{glob.escape(names.stem)}_georref*")):
        raise OutputInvalid(f"saídas de {names.stem} já existem, são imutáveis")


def _staging(destination: Path, names: Names) -> Path:
    if names.stem is None:
        return destination.parent / f".staging-{destination.name}"
    destination.mkdir(parents=True, exist_ok=True)
    return destination / f".staging-{names.stem}"


def _place(staging: Path, destination: Path, names: Names) -> None:
    """The photo's own folder at once; in a shared folder, each file, checked first."""
    if names.stem is None:
        staging.rename(destination)
        return
    files = sorted(staging.iterdir())
    if any((destination / f.name).exists() for f in files):
        raise OutputInvalid(f"saídas de {names.stem} já existem, são imutáveis")
    for path in files:
        path.rename(destination / path.name)
    staging.rmdir()


def render_photo(
    photo_path: Path,
    candidate_document: Mapping[str, Any],
    profile: out.OutputProfile,
    capture: out.CaptureMetadata | None,
    destination: Path,
    lineage: Mapping[str, Any] | None = None,
    verdict: tuple[Mapping[str, Any], str] | None = None,
    product: Product | None = None,
    names: Names = Names(),
) -> dict[str, Any]:
    """The outputs of an accepted candidate's photo (the caller checked the verdict).
    `verdict`: the SGV's verdict and the project (corpus) it is published under;
    `product`: the rule's answer (EPIC-111 Lote 4), the homography when not given."""
    candidate = hg.parse_candidate(candidate_document)
    digest = out.canonical_digest(candidate_document)
    chosen = product or HOMOGRAPHY
    if verdict is None:
        source = Source(candidate, digest, product=chosen)
    else:
        source = Source(candidate, digest, verdict=verdict[0], project=verdict[1], product=chosen)
    return render_source(photo_path, source, profile, capture, destination, lineage, names)
