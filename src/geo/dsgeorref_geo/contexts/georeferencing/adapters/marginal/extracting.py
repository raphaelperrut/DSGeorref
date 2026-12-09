"""Read the regions of the margins and propose the marginal metadata (EPIC-048 Lote 2,
REQ-MTD-001).

1. `regions.json` (marginal-regions 1.0.0) and every crop it names, by SHA-256.
2. Each crop read by the OCR engine (ocr.py), turned the best way; a crop the engine
   cannot read is set aside with its reason and the others go on.
3. The lines become proposals (domain recognizing) and the proposals fields, each with
   its raw text, confidence, engine and version, region and status `proposed`.
4. The first version of `marginal-metadata` 1.0.0 is written to a new file, never over
   an existing one, with its publication request beside it (publishing.py). Without an
   engine the version has no fields and says why: the fields then come from a person, by
   `ops metadata-review` (add).

Nothing here reads the photo, the candidate or anything of the georeferencing.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ...domain import homography as hg
from ...domain import marginal as mg
from .ocr import OcrEngine, OcrFailed, best_reading
from .publishing import metadata_request, request_path

DOCUMENT = "regions.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_regions(folder: Path) -> tuple[dict[str, Any], str]:
    """The regions document of `folder` and its SHA-256; every crop must be its own."""
    path = folder / DOCUMENT
    if not path.is_file():
        raise hg.GeoreferencingError(f"{DOCUMENT} ausente em {folder}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema_version") != "1.0.0":
        raise hg.GeoreferencingError("regiões fora do contrato marginal-regions 1.0.0")
    for region in document.get("regions", []):
        crop = folder / Path(region["crop"]["name"]).name
        if not crop.is_file() or _sha(crop) != region["crop"]["sha256"]:
            raise hg.GeoreferencingError(f"recorte {region['id']} ausente ou alterado")
    return document, _sha(path)


def refuse_existing(out: Path) -> None:
    """A version and its publication request are never written over existing files."""
    for path in (out, request_path(out)):
        if path.exists():
            raise hg.GeoreferencingError(f"{path.name} já existe: uma versão nunca é sobrescrita")


def write_new(document: Mapping[str, Any], out: Path) -> str:
    """Write a document to a new file (never over one); its SHA-256."""
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    with out.open("x", encoding="utf-8") as handle:  # never over an existing file
        handle.write(text)
    return _sha(out)


def _read_all(
    folder: Path, regions: dict[str, Any], engine: OcrEngine
) -> tuple[list[tuple[str | None, list[mg.Line]]], list[dict[str, str]]]:
    """The lines of every crop; a crop the engine cannot read is set aside, with why."""
    read: list[tuple[str | None, list[mg.Line]]] = []
    set_aside = []
    for region in regions["regions"]:
        image = cv2.imread(str(folder / Path(region["crop"]["name"]).name), cv2.IMREAD_GRAYSCALE)
        try:
            if image is None:
                raise OcrFailed("recorte ilegível")
            lines = best_reading(engine, np.asarray(image, np.uint8), region["orientation"])
        except OcrFailed as error:
            set_aside.append({"region": region["id"], "problem": str(error)})
            continue
        read.append((region["id"], lines))
    return read, set_aside


def extract(folder: Path, out: Path, engine: OcrEngine | None, why: str = "") -> dict[str, Any]:
    """Propose the marginal metadata of the regions in `folder` into the new file `out`."""
    refuse_existing(out)
    regions, regions_sha = load_regions(folder)
    read, set_aside = _read_all(folder, regions, engine) if engine is not None else ([], [])
    how = mg.method("ocr", engine.name, engine.version) if engine is not None else None
    fields = [
        mg.entry(p.name, p.raw, p.confidence, how, p.region)
        for p in mg.recognize(read)
        if how is not None
    ]
    document = mg.metadata_document(regions["photo"], regions["mask_sha256"], regions_sha, fields)
    sha = write_new(document, out)
    write_new(metadata_request(document, out.name, "extract"), request_path(out))
    warnings = [] if engine is not None else [f"sem motor de OCR ({why}): transcreva à mão"]
    return {
        "ok": True,
        "metadata": str(out),
        "sha256": sha,
        "engine": how,
        "regions": len(regions["regions"]),
        "set_aside": set_aside,
        "warnings": warnings,
        "document": document,
    }
