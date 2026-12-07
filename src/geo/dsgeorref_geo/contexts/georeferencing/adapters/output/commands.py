"""`dsgeorref ops output-grid CANDIDATE --output-profile FILE [--capture FILE]`
(EPIC-044 Lote 1, REQ-OUT-001, REQ-RAS-002).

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
from .crs import transforms

OK, REFUSED, UNUSABLE = 0, 3, 1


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
        crs = transforms(candidate.frame.crs, profile.delivery_crs)
    except hg.GeoreferencingError as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    digest = out.canonical_digest(document)
    try:
        return out.output_grid(candidate, digest, profile, capture, crs), OK
    except out.OutputRefused as error:
        return {"ok": False, "problems": [str(error)]}, REFUSED
