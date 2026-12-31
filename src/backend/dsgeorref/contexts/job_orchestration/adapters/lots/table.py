"""The collection as a table, one line for each photo, made while it is sent (EPIC-037, ADR-089
D9). Read by a spreadsheet in Portuguese: `;`, a comma in the numbers and the accents marked."""

import csv
import io
from collections.abc import Iterable, Iterator
from typing import Any

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record

HEADER = (
    *("Projeto", "Lote", "Terminado em", "Folhas MI do lote", "Pasta de saída", "Pasta no lugar"),
    *("Foto", "Situação", "Revisão", "Data da foto", "Longitude", "Latitude", "Lugar"),
    *("Erro típico (m)", "Erro da maior parte (m)", "Pixel (m)", "Ortorretificada"),
    *("Imagem de referência", "Data da imagem", "Arquivo"),
)
STATES = {
    "ready": "pronta",
    "review": "para revisar",
    "refused": "recusada",
    "none": "sem georreferência",
}
PLACES = {"georeferenced": "do GeoTIFF", "probable": "provável"}
DECIDED = {"approved": "aprovada", "refused": "recusada"}


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "sim" if value else "não"
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", ",")
    text = str(value)
    # a name that a spreadsheet would run as a formula
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def centre(shape: Record | None) -> tuple[float, float] | None:
    """The middle of the box around the outline, in longitude and latitude."""
    if not shape:
        return None
    east, north = ([float(p[k]) for p in shape["outline"]] for k in (0, 1))
    return (min(east) + max(east)) / 2, (min(north) + max(north)) / 2


def told(photo: Record) -> dict[str, Any]:
    """A photo in the words of who reads the list."""
    row, shape = photo["review"], photo["shape"]
    return {
        "foto": photo["name"],
        "situacao": STATES[photo["state"]],
        "revisao": f"{DECIDED[row['decision']]} por {row['reviewer']}" if row else None,
        "data": photo["date"],
        "lugar": PLACES.get(shape["state"]) if shape else None,
        "erro_m": photo["error_m"],
        "erro_maior_parte_m": photo["error_most_m"],
        "pixel_m": photo["pixel_m"],
        "ortorretificada": photo["orthophoto"],
        "referencia": photo["provider"] or photo["reference"],
        "data_referencia": photo["acquired"],
        "arquivo": photo["path"],
    }


def _lot(row: Record) -> list[Any]:
    lot, found = row["lot"], row["found"]
    ended = lot["finished_at"].astimezone().strftime("%d/%m/%Y %H:%M")
    sheets = ", ".join(found["sheets"]) if found else None
    return [row["project"].name, lot["name"], ended, sheets, row["path"], not row["missing"]]


def _photo(photo: Record) -> list[Any]:
    known, middle = told(photo), centre(photo["shape"]) or (None, None)
    first = [known[k] for k in ("foto", "situacao", "revisao", "data")]
    return [*first, *middle, *list(known.values())[4:]]


def table(lots: Iterable[Record]) -> Iterator[bytes]:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")

    def taken() -> bytes:
        text = out.getvalue()
        out.seek(0)
        out.truncate()
        return text.encode("utf-8")

    writer.writerow(HEADER)
    yield b"\xef\xbb\xbf" + taken()
    for row in lots:
        lot = _lot(row)
        for photo in row["photos"] or [None]:
            cells = [*lot, *(_photo(photo) if photo else [])]
            cells += [None] * (len(HEADER) - len(cells))
            writer.writerow([_cell(c) for c in cells])
        yield taken()
