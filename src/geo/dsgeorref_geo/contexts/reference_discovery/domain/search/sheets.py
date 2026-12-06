"""Brazilian systematic map sheets: INOM nomenclature and MI numbers (EPIC-022 Lote 1).

INOM (International Map of the World nomenclature) is computed exactly, in SIRGAS 2000
geographic coordinates (EPSG:4674), down to 1:25,000:

    SD-23        1:1,000,000  hemisphere N/S, 4-degree band A..V, 6-degree zone 1..60
    SD-23-V      1:500,000    V X / Y Z quadrants (2 x 2)
    SD-23-V-C    1:250,000    A B / C D quadrants (2 x 2)
    SD-23-V-C-I  1:100,000    I II III / IV V VI (3 x 2)
    ...-1        1:50,000     1 2 / 3 4 (2 x 2)
    ...-NO       1:25,000     NO NE / SO SE (2 x 2)

MI ("Mapa Índice") numbers are not computable: they go through a table (MI -> INOM)
given to `SheetIndex`, so the domain never guesses a sheet.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .errors import SearchError

Bounds = tuple[float, float, float, float]  # lon min, lat min, lon max, lat max
ROMAN = {"I": 0, "II": 1, "III": 2, "IV": 3, "V": 4, "VI": 5}
LEVELS: tuple[tuple[dict[str, tuple[int, int]], int, int], ...] = (
    ({"V": (0, 0), "X": (1, 0), "Y": (0, 1), "Z": (1, 1)}, 2, 2),  # 1:500k
    ({"A": (0, 0), "B": (1, 0), "C": (0, 1), "D": (1, 1)}, 2, 2),  # 1:250k
    ({k: (v % 3, v // 3) for k, v in ROMAN.items()}, 3, 2),  # 1:100k
    ({"1": (0, 0), "2": (1, 0), "3": (0, 1), "4": (1, 1)}, 2, 2),  # 1:50k
    ({"NO": (0, 0), "NE": (1, 0), "SO": (0, 1), "SE": (1, 1)}, 2, 2),  # 1:25k
)
MILLION = re.compile(r"^([NS])([A-V])-?(\d{1,2})$")


def normalise(code: str) -> str:
    """Upper case, dots and spaces as dashes: 'sd.23 v c i' -> 'SD-23-V-C-I'."""
    parts = [p for p in re.split(r"[\s.\-_]+", code.strip().upper()) if p]
    if len(parts) >= 2 and re.fullmatch(r"[NS][A-V]", parts[0]):
        return "-".join(parts)
    if parts and (m := re.fullmatch(r"([NS][A-V])(\d{1,2})", parts[0])):
        return "-".join([m.group(1), m.group(2), *parts[1:]])
    raise SearchError(f"folha INOM inválida: {code!r}")


def inom_bounds(code: str) -> Bounds:
    """Exact bounds of an INOM sheet, EPSG:4674 (lon, lat)."""
    parts = normalise(code).split("-")
    m = MILLION.match(f"{parts[0]}-{parts[1]}")
    zone = int(parts[1])
    if m is None or not 1 <= zone <= 60:
        raise SearchError(f"folha INOM inválida: {code!r}")
    band = ord(m.group(2)) - ord("A")
    lon0, lon1 = -180.0 + 6 * (zone - 1), -180.0 + 6 * zone
    lat0, lat1 = (
        (4.0 * band, 4.0 * (band + 1)) if m.group(1) == "N" else (-4.0 * (band + 1), -4.0 * band)
    )
    if len(parts) - 2 > len(LEVELS):
        raise SearchError(f"folha INOM abaixo de 1:25.000: {code!r}")
    for part, (cells, columns, rows) in zip(parts[2:], LEVELS, strict=False):
        if part not in cells:
            raise SearchError(f"folha INOM inválida: {code!r} ({part})")
        col, row = cells[part]
        width, height = (lon1 - lon0) / columns, (lat1 - lat0) / rows
        lon0, lat1 = lon0 + col * width, lat1 - row * height
        lon1, lat0 = lon0 + width, lat1 - height
    return lon0, lat0, lon1, lat1


def mi_key(code: str) -> str:
    """'0337' -> '337', '2815a' -> '2815A': leading zeros and case never matter."""
    return code.strip().upper().lstrip("0") or "0"


@dataclass(frozen=True)
class SheetIndex:
    """MI number -> INOM code, from a versioned table (never computed)."""

    mi_to_inom: Mapping[str, str]
    source: str

    def bounds(self, system: str, code: str) -> Bounds:
        if system == "INOM":
            return inom_bounds(code)
        key = mi_key(code)
        inom = self.mi_to_inom.get(key)
        if inom is None:
            raise SearchError(f"MI {code} não está na tabela ({self.source})")
        return inom_bounds(inom)
