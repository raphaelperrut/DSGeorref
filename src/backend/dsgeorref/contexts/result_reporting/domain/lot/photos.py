"""Every photo of a lot, the georeferenced ones and the ones that are not (EPIC-113 Lote 6,
ADR-084): where the file of each is, where the original it came from is, and why there is none.

`fotos.json` is `lot-photos` 1.0.0; `fotos.csv` says the same, with the quality of each, to open
in a Brazilian Excel; and each photo without a file has its own document, with every reference
image it was compared with and how it went.
"""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.packages import COLUMNS, cell
from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot
from dsgeorref.contexts.result_reporting.domain.lot.review import REFUSED, Review

VERSION = "1.1.0"  # 1.1.0: what a person decided (EPIC-035)
ALONE = "1.1.0"  # of the document of a photo without a file
IMAGES, UNDELIVERED = "georreferenciadas", "sem-georreferencia"
REASONS = {
    "without_place": "A busca não achou onde esta foto cai.",
    "not_tried": "Tem um lugar provável, mas não foi comparada com nenhuma imagem de referência.",
    "rejected": "Foi comparada com as imagens de referência, e nenhuma deu pontos suficientes "
    "para o SGV, o verificador, aceitar.",
    "reviewable": "Teve pontos para uma posição, mas duvidosa: o sistema não a entrega sozinho.",
    "does_not_fit": "Teve pontos bons, mas não encaixou nas fotos vizinhas já entregues.",
    "refused": "Uma pessoa a recusou na revisão. O arquivo dela está na pasta recusadas.",
}
WEIGHT = {"accepted": ("does_not_fit", 3), "reviewable": ("reviewable", 2)}


@dataclass(frozen=True)
class Original:
    """A photo as it came: its file, the address of it and what the search said of its place."""

    name: str
    file: str | None = None
    path: str | None = None
    sha256: str | None = None
    place: Mapping[str, Any] | None = None  # longitude, latitude, turn_deg
    tries: Sequence[Mapping[str, Any]] = field(default_factory=tuple)

    @property
    def reason(self) -> str:
        found = [WEIGHT.get(t["verdict"], ("rejected", 1)) for t in self.tries]
        if found:
            return max(found, key=lambda f: f[1])[0]
        return "without_place" if self.place is None else "not_tried"


def rows(
    lot: Lot, originals: Sequence[Original], home: str, separator: str, review: Review
) -> list[dict[str, Any]]:
    """One for each photo, in order. `home`: the folder of the delivery."""
    delivered = {p.name for p in lot.photos}
    known = {o.name: o for o in originals}
    found = []
    for name in sorted(delivered | set(known)):
        original = known.get(name, Original(name))
        file = f"{name}_georref_epsg_4674.tif"
        refused = name in delivered and review.refused(name)
        made = name in delivered and not refused
        folder, why = (REFUSED, "refused") if refused else (IMAGES, original.reason)
        there = {"file": f"{folder}/{file}", "path": separator.join((home, folder, file))}
        found.append({
            "name": name,
            "status": "georeferenced" if made else "not_georeferenced",
            "georeferenced": there if made else None,
            "refused": there if refused else None,
            "original": {
                "file": original.file, "path": original.path, "sha256": original.sha256
            },
            "reason": None if made else {"code": why, "text": REASONS[why]},
            "review": review.decisions.get(name),
            "probable_place": None if original.place is None else dict(original.place),
        })  # fmt: skip
    return found


def document(lot: Lot, found: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    made = sum(r["status"] == "georeferenced" for r in found)
    refused = sum(r["refused"] is not None for r in found)
    summary = {"photos": len(found), "georeferenced": made, "not_georeferenced": len(found) - made,
               "refused": refused}  # fmt: skip
    return {"schema_version": VERSION, "lot_id": lot.lot_id, "crs": "EPSG:4674",
            "summary": summary, "photos": list(found)}  # fmt: skip


def undelivered(row: Mapping[str, Any], original: Original) -> dict[str, Any]:
    """What is known of a photo without a file."""
    kept = ("name", "status", "original", "reason", "probable_place")
    head = {"schema_version": ALONE, **{k: row[k] for k in kept}}
    return head | {"tries": [dict(t) for t in original.tries]}


HEADER = (
    *("Foto", "Situação", "Arquivo georreferenciado", "Endereço do georreferenciado"),
    *("Foto original", "Endereço da original", "SHA-256 da original", "Por que não"),
)


def table(lot: Lot, found: Sequence[Mapping[str, Any]], review: Review) -> bytes:
    """Every photo, and the quality of the ones that have a file."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([*HEADER, *(title for _, title in COLUMNS[1:]), "Revisão"])
    delivered = {p.name: p for p in lot.photos}
    for row in found:
        geo, original, reason = row["georeferenced"] or {}, row["original"], row["reason"] or {}
        photo = delivered.get(row["name"])
        place = row["probable_place"] or {}
        quality = [getattr(photo, key) if photo else place.get(key) for key, _ in COLUMNS[1:]]
        writer.writerow([cell(v) for v in (
            row["name"], "georreferenciada" if geo else "sem georreferência", geo.get("file"),
            geo.get("path"), original["file"], original["path"], original["sha256"],
            reason.get("text"), *quality, review.said(row["name"]),
        )])  # fmt: skip
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")
