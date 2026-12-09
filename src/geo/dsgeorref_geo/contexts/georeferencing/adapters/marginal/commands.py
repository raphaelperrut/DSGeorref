"""The marginal metadata commands (EPIC-048, REQ-MTD-001). Exit 0 written; 3 refused (the
inputs do not fit each other or the contracts, a version already there); 1 unusable
input. None of them changes the photo or anything of the georeferencing.

- `ops metadata-regions PHOTO --mask DIR --out DIR` (Lote 1): the regions of the margins,
  each cut into a PNG, with `regions.json` (marginal-regions 1.0.0); an empty list when
  the margins have no marks.
- `ops metadata-extract REGIONS --out FILE [--engine tesseract|none] [--languages L]`
  (Lote 2): the first version of `marginal-metadata`, every field proposed; without an
  engine (none asked, or tesseract or a language missing) a version with no fields and a
  warning, still exit 0: the fields then come from a person.
- `ops metadata-review METADATA --review FILE --out FILE` (Lote 2): the new version with
  a person's review (metadata-review 1.0.0).
- `ops metadata-capture METADATA --out FILE [--scan-dpi N]` (Lote 3): the reviewed fields
  as capture metadata (EPIC-044), only by this explicit command; refused when nothing was
  reviewed.

Each version leaves its publication request beside it (publishing.py).
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from ...domain import homography as hg
from ...domain import marginal as mg
from .extracting import extract, write_new
from .ocr import OcrUnavailable, tesseract
from .regioning import cut_regions
from .reviewing import review

OK, REFUSED, UNUSABLE = 0, 3, 1


def _guarded(work: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], int]:
    try:
        return work(), OK
    except hg.GeoreferencingError as error:  # MaskRefused, ReviewRefused and the like
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except FileExistsError as error:
        return {"ok": False, "problems": [f"versão já existe: {error.filename}"]}, REFUSED
    except (OSError, ValueError, KeyError, TypeError, RasterioError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE


def metadata_regions_file(photo: Path, mask: Path, out: Path) -> tuple[dict[str, Any], int]:
    if not (photo.is_file() and mask.is_dir()):
        return {"ok": False, "problems": ["foto ou pasta da máscara ausente"]}, UNUSABLE
    return _guarded(lambda: cut_regions(photo, mask, out))


def metadata_extract_file(
    regions: Path, out: Path, engine: str = "tesseract", languages: str = "por+eng"
) -> tuple[dict[str, Any], int]:
    if not regions.is_dir():
        return {"ok": False, "problems": ["pasta das regiões ausente"]}, UNUSABLE
    if engine not in ("tesseract", "none"):
        return {"ok": False, "problems": [f"motor desconhecido: {engine}"]}, UNUSABLE
    try:
        reader, why = (tesseract(languages), "") if engine == "tesseract" else (None, "none")
    except OcrUnavailable as error:
        reader, why = None, str(error)
    return _guarded(lambda: extract(regions, out, reader, why))


def _capture(metadata: Path, out: Path, scan_dpi: float | None) -> dict[str, Any]:
    if out.exists():
        raise hg.GeoreferencingError(f"{out.name} já existe: nunca é sobrescrito")
    data = metadata.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    capture, used, left = mg.capture_from(json.loads(data.decode("utf-8")), sha, scan_dpi)
    return {
        "ok": True,
        "capture": str(out),
        "sha256": write_new(capture, out),
        "metadata_sha256": sha,
        "used": used,
        "left_out": left,
        "document": capture,
    }


def metadata_capture_file(
    metadata: Path, out: Path, scan_dpi: float | None = None
) -> tuple[dict[str, Any], int]:
    if not metadata.is_file():
        return {"ok": False, "problems": ["metadados ausentes"]}, UNUSABLE
    if scan_dpi is not None and not scan_dpi > 0:
        return {"ok": False, "problems": ["--scan-dpi deve ser positivo"]}, UNUSABLE
    return _guarded(lambda: _capture(metadata, out, scan_dpi))


def metadata_review_file(metadata: Path, change: Path, out: Path) -> tuple[dict[str, Any], int]:
    if not (metadata.is_file() and change.is_file()):
        return {"ok": False, "problems": ["metadados ou revisão ausentes"]}, UNUSABLE
    return _guarded(lambda: review(metadata, change, out))
