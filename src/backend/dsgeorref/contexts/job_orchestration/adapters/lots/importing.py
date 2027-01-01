"""The folder of a lot that the scripts made before, or outside, this server (ADR-091).

Nothing is processed: the GeoTIFFs, the verdicts and the points are the ones already there. What
the screens need and is missing is written beside them: the order, which says that the folder was
brought and not made, `completar.json` of the cascade that delivered, and then the output folder,
where each GeoTIFF is one more name of the same file. Nothing that is there is changed.
"""

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import PHOTO

from .output import BROUGHT, CASCADE, ORDER, POSITIONS, RENDER, _document

FINAL, KNOWN, FIRST = "entrega/final", "completar.json", "rodada-0/manifesto.json"
CANDIDATE_CAMERA = "**/*.camera.json"


class ImportRefused(Exception):
    """Why the folder cannot be brought, as the code of a message, and what it names."""

    def __init__(self, code: str, **values: Any) -> None:
        super().__init__(code)
        self.code, self.values = code, values


@dataclass(frozen=True)
class Brought:
    folder: Path
    cascade: str
    photos_from: Path
    photos: int
    delivered: int
    positioned: int | None
    gsd_m: float | None
    decade: int | None
    ended_at: datetime


def _ended(final: Path) -> datetime:
    """When the last GeoTIFF was ready, as its own record says."""
    told = []
    for path in final.glob("*_georref.provenance.json"):
        try:
            told.append(datetime.fromisoformat(_document(path)["activity"]["ended_at"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not told:
        raise ImportRefused("import_records", path=final)
    return max(told)


def _pixel(manifest: Any) -> float | None:
    """The pixel of the photographs, when it is the same for all of them."""
    rows = manifest.get("assets", []) if isinstance(manifest, dict) else []
    found = {r.get("gsd_m") for r in rows if r.get("role") == "target"} - {None}
    return float(found.pop()) if len(found) == 1 else None


def _decade(order: Any) -> int | None:
    epoch = order.get("epoch") if isinstance(order, dict) else None
    return int(epoch[0]) // 10 * 10 if isinstance(epoch, list) and epoch else None


def examine(folder: Path, cascade: str, photos: Path) -> Brought:
    """Only reads. Every delivered photo has to have its photograph in `photos`."""
    final = folder / cascade / FINAL
    names = {p.name.removesuffix(RENDER) for p in final.glob(f"*{RENDER}")}
    if not names:
        raise ImportRefused("import_folder", path=final)
    if not photos.is_dir():
        raise ImportRefused("import_photos", path=photos)
    there = {p.stem for p in photos.iterdir() if p.is_file() and PHOTO.fullmatch(p.name)}
    if missing := sorted(names - there):
        raise ImportRefused("import_missing", photo=missing[0], many=len(missing), path=photos)
    order = _document(folder / ORDER)
    if order is not None and not order.get(BROUGHT):
        raise ImportRefused("import_made_here", path=folder)
    places = _document(folder / POSITIONS)
    return Brought(
        folder=folder,
        cascade=cascade,
        photos_from=photos,
        photos=len(there),
        delivered=len(names),
        positioned=len(places.get("photos", [])) if isinstance(places, dict) else None,
        gsd_m=_pixel(_document(folder / cascade / FIRST)),
        decade=_decade(_document(folder / cascade / "pedido.json")),
        ended_at=_ended(final),
    )


def cameras(brought: Brought) -> Iterator[Mapping[str, Any]]:
    """The camera and the terrain that the photos were fitted with, each once."""
    seen = set()
    for path in sorted((brought.folder / brought.cascade).glob(CANDIDATE_CAMERA)):
        found = _document(path)
        try:
            told = (found["camera_profile"]["sha256"], found["dem"]["mirror_sha256"])
        except (KeyError, TypeError):
            continue
        if told not in seen:
            seen.add(told)
            yield {"camera": told[0], "terrain": told[1]}


def _write(path: Path, document: Mapping[str, Any]) -> None:
    text = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
    path.write_text(text, encoding="utf-8")


def prepare(brought: Brought, lot_id: UUID, title: str, camera: Path | None) -> None:
    """The order and what the scripts would have kept of the cascade. One that the scripts
    themselves wrote stays as it is."""
    folder, name = brought.folder, f"lote-{lot_id.hex[-12:]}"
    positions = folder / POSITIONS
    known = {
        "Alternativas": str(folder / "alternativas"), "Lote": name,
        "Projeto": str(camera) if camera else "", "Informacoes": "", "Mosaico": "",
        "Posicoes": str(positions) if positions.is_file() else "", BROUGHT: True,
    }  # fmt: skip
    kept = folder / brought.cascade / KNOWN
    before = _document(kept) if kept.is_file() else None
    if not kept.is_file() or (isinstance(before, dict) and before.get(BROUGHT)):
        _write(kept, known)
    order = {
        "Saida": str(folder), "Lote": name, "Titulo": title,
        "FotosOriginais": str(brought.photos_from), BROUGHT: True, CASCADE: brought.cascade,
    }  # fmt: skip
    _write(folder / ORDER, order)
