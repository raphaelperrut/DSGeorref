"""`dsgeorref ops mask-build PHOTO --mask-profile FILE --out DIR [--sha256 HEX]` (EPIC-045
Lote 1, REQ-MSK-001): the analysis mask of one photo, from its own tones.
`ops mask-preview MASK --photo FILE --out FILE.png --max-px N` and `ops mask-correct MASK
--correction FILE --out DIR` (Lote 3, REQ-MSK-003): see previewing.py and correcting.py;
exit 0 written, 3 refused, 1 unusable input.

Writes `OUT/analysis-mask.json` (analysis-mask 1.0.0) and `OUT/analysis-mask.tif` (the
classes at the photo's size) and prints the document. The photo is never changed and the
output still shows all of it: the mask only says what the analysis may use. Exit 0
written; 3 refused (too little terrain, photo not the registered one, mask already
there); 1 unusable input.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from ...domain import homography as hg
from ...domain import masking as mk
from .building import build_mask
from .correcting import correct_mask
from .previewing import preview_mask

OK, REFUSED, UNUSABLE = 0, 3, 1


def mask_build_file(
    photo: Path, profile_path: Path, out: Path, sha256: str | None = None
) -> tuple[dict[str, Any], int]:
    try:
        profile = mk.parse_mask_profile(json.loads(profile_path.read_text(encoding="utf-8")))
        if not photo.is_file():
            raise hg.GeoreferencingError(f"foto ausente: {photo.name}")
    except (OSError, ValueError) as error:  # GeoreferencingError is a ValueError
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    try:
        return build_mask(photo, profile, out, sha256), OK
    except hg.GeoreferencingError as error:
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except (OSError, RasterioError) as error:
        return {"ok": False, "problems": [f"foto ilegível: {error}"]}, UNUSABLE


def _guarded(action: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], int]:
    try:
        return action(), OK
    except hg.GeoreferencingError as error:  # MaskRefused and MaskUnusable included
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except (OSError, ValueError, RasterioError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE


def mask_preview_file(
    mask: Path, photo: Path, out: Path, max_px: int
) -> tuple[dict[str, Any], int]:
    if not (mask.is_dir() and photo.is_file() and 64 <= max_px <= 8192):
        problem = "máscara ou foto ausente, ou --max-px fora de 64 a 8192"
        return {"ok": False, "problems": [problem]}, UNUSABLE
    return _guarded(lambda: preview_mask(mask, photo, out, max_px))


def mask_correct_file(mask: Path, correction: Path, out: Path) -> tuple[dict[str, Any], int]:
    try:
        mk.parse_correction(json.loads(correction.read_text(encoding="utf-8")))
        if not mask.is_dir():
            raise hg.GeoreferencingError(f"pasta da máscara ausente: {mask.name}")
    except (OSError, ValueError) as error:  # GeoreferencingError is a ValueError
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    return _guarded(lambda: correct_mask(mask, correction, out))
