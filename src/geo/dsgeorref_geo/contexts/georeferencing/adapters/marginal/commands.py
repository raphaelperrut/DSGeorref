"""`dsgeorref ops metadata-regions PHOTO --mask DIR --out DIR` (EPIC-048 Lote 1,
REQ-MTD-001): the regions of the margins of a photo, where its marks and text are, each
cut into a PNG, with `regions.json` (marginal-regions 1.0.0). Only the margins the
analysis mask calls marginal metadata; the photo is only read. Exit 0 written (also when
the margins have no marks: an empty list); 3 refused (mask not the photo's, regions.json
already there); 1 unusable input.
"""

from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from ...domain import homography as hg
from .regioning import cut_regions

OK, REFUSED, UNUSABLE = 0, 3, 1


def metadata_regions_file(photo: Path, mask: Path, out: Path) -> tuple[dict[str, Any], int]:
    if not (photo.is_file() and mask.is_dir()):
        return {"ok": False, "problems": ["foto ou pasta da máscara ausente"]}, UNUSABLE
    try:
        return cut_regions(photo, mask, out), OK
    except hg.GeoreferencingError as error:  # MaskRefused and MaskUnusable included
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except (OSError, ValueError, RasterioError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
