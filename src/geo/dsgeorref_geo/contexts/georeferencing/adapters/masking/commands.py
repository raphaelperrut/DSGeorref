"""`dsgeorref ops mask-build PHOTO --mask-profile FILE --out DIR [--sha256 HEX]` (EPIC-045
Lote 1, REQ-MSK-001): the analysis mask of one photo, from its own tones.

Writes `OUT/analysis-mask.json` (analysis-mask 1.0.0) and `OUT/analysis-mask.tif` (the
classes at the photo's size) and prints the document. The photo is never changed and the
output still shows all of it: the mask only says what the analysis may use. Exit 0
written; 3 refused (too little terrain, photo not the registered one, mask already
there); 1 unusable input.
"""

import json
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from ...domain import homography as hg
from ...domain import masking as mk
from .building import build_mask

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
