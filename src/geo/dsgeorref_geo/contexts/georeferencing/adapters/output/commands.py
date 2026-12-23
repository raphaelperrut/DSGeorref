"""`dsgeorref ops output-grid CANDIDATE --output-profile FILE [--capture FILE]`
(EPIC-044 Lote 1, REQ-OUT-001, REQ-RAS-002) and `dsgeorref ops cog-validate FILE
--output-profile FILE [--grid FILE --kind technical|delivery] [--validity FILE]` (Lote 2).

Prints the output-grid 1.0.0 of an estimated homography candidate: the technical grid in
the reference CRS and the delivery grid in EPSG:4674, both covering the whole photo, with
the native resolution measured on the homography and, with --capture, compared with the
GSD the flight and scan metadata predict. Writes nothing: the renderer comes in Lote 2.
Exit 0 the grid; 3 refused (no homography, horizon inside the photo, resampling beyond the
profile); 1 unusable input.
"""

import json
from pathlib import Path
from typing import Any

from ...domain import homography as hg
from ...domain import output as out
from .crs import output_transforms
from .validating import validate_cog

OK, REFUSED, UNUSABLE = 0, 3, 1
KINDS = ("technical", "delivery")


def _json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise hg.GeoreferencingError(f"{what} ilegível: {path.name}") from error


def output_grid_file(
    candidate_path: Path, profile_path: Path, capture_path: Path | None = None
) -> tuple[dict[str, Any], int]:
    try:
        document = _json(candidate_path, "candidato")
        candidate = hg.parse_candidate(document)
        profile = out.parse_output_profile(_json(profile_path, "perfil de saída"))
        capture = None
        if capture_path is not None:
            capture = out.parse_capture(_json(capture_path, "metadados de captura"))
    except hg.GeoreferencingError as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    digest = out.canonical_digest(document)
    try:
        if candidate.homography is None:
            raise out.OutputRefused("candidato sem homografia: nada a renderizar")
        crs = output_transforms(candidate.homography, candidate.target_size, profile)
        return out.output_grid(candidate, digest, profile, capture, crs), OK
    except out.OutputRefused as error:
        return {"ok": False, "problems": [str(error)]}, REFUSED


def cog_validate_file(
    path: Path,
    profile_path: Path,
    grid_path: Path | None = None,
    kind: str = "technical",
    validity: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """The independent COG validation of a raster under an OutputProfile: structure,
    space (with --grid, the output-grid and the kind it should follow) and content (with
    --validity, the mask file). Exit 0 valid, 3 invalid, 1 unusable input."""
    try:
        profile = out.parse_output_profile(_json(profile_path, "perfil de saída"))
        grid = None
        if grid_path is not None:
            if kind not in KINDS:
                raise hg.GeoreferencingError(f"--kind deve ser {' ou '.join(KINDS)}")
            grid = out.grid_from(_json(grid_path, "output-grid")[kind])
        if not path.is_file():
            raise hg.GeoreferencingError(f"arquivo ausente: {path.name}")
    except (hg.GeoreferencingError, KeyError, TypeError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    problems = validate_cog(path, profile, grid, validity)
    report = {"ok": not problems, "file": path.name, "profile": profile.reference()}
    return {**report, "problems": problems}, OK if not problems else REFUSED
