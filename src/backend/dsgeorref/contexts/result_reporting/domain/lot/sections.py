"""What the LEIA-ME.txt of a lot says of its reports and of its mosaic (EPIC-102, ADR-078), and how
a paragraph of it is wrapped."""

from collections.abc import Mapping, Sequence
from typing import Any

VERDICTS = {"accepted": "aceita", "reviewable": "revisável", "rejected": "rejeitada"}


def wrapped(text: str, first: str = "", width: int = 88) -> list[str]:
    lines, line = [], first
    for word in text.split():
        if len(line) + len(word) + 1 > width and line.strip():
            lines.append(line.rstrip())
            line = " " * len(first)
        line += word + " "
    return [*lines, line.rstrip()]


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _names(names: Sequence[str], most: int = 12) -> str:
    more = f" e mais {len(names) - most}" if len(names) > most else ""
    return ", ".join(names[:most]) + more


def report_lines(history: Sequence[Mapping[str, Any]]) -> list[str]:
    """Which report of the lot this is, and what changed since the one before."""
    if not history:
        return []
    this = history[-1]
    year, month, day = str(this["created_at"])[:10].split("-")
    told = [
        _count(this[key], one, many)
        for key, one, many in (
            ("entered", "foto entrou", "fotos entraram"),
            ("left", "saiu", "saíram"),
            ("changed", "mudou", "mudaram"),
        )
        if this[key]
    ]
    first = this["number"] == 1
    since = "" if first else f" Desde o anterior: {', '.join(told) or 'nenhuma foto mudou'}."
    where = "" if first else ' Os anteriores estão na pasta "relatorios" do lote.'
    return [
        "",
        *wrapped(f"Relatório {this['number']} do lote, de {day}/{month}/{year}.{since}{where}"),
    ]


def mosaic_lines(mosaic: Mapping[str, Any] | None) -> list[str]:
    if mosaic is None or not mosaic["parts"]:
        return []
    parts = mosaic["parts"]
    sizes = ", ".join(str(p["photos"]) for p in parts)
    said = [VERDICTS.get(p["verdict"], "não verificada") for p in parts]
    single = [n for p in parts for n in p["single"]]
    lines = wrapped(
        "Mosaico das fotos, montado antes do georreferenciamento: "
        + _count(len(parts), "parte", "partes que não se tocam")
        + f", com {sizes} fotos. Verificador: {', '.join(said)}.",
        "- ",
    )
    if single:
        lines += wrapped(
            f"Presas ao mosaico por uma sobreposição só ({len(single)}): {_names(single)}.", "- "
        )
    if mosaic["alone"]:
        alone = mosaic["alone"]
        lines += wrapped(f"Sem sobreposição com nenhuma ({len(alone)}): {_names(alone)}.", "- ")
    return lines
