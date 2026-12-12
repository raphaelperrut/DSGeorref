"""What an asset class is and what its owner lets us do with it (EPIC-058 Lote 1, D2, D3,
REQ-PUB-003, ADR-047).

Since provider-capabilities 1.1.0 every asset class states:
- `data_kind`: `imagery` (a reference image) or `elevation` (a terrain model);
- `rights`: the versioned record of the terms: attribution text, commercial use, whether
  derivatives must keep the licence (share-alike), whether the asset may be cached and
  transformed, and the date until which this review of the terms holds;
- `encoding`: how stored values become physical ones, only for `elevation` (scale,
  offset, nodata, unit and vertical datum). A unit conversion is never written in code:
  FathomDEM stores centimetres and declares a scale of 0.01.
A class without a rights record, or whose record expired, is never acquired (availability).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SourceError
from .policy import keys

DATA_KINDS = ("imagery", "elevation")
PERMISSION = ("allowed", "forbidden")
COMMERCIAL = ("allowed", "forbidden", "unknown")
UNITS = ("m",)
RIGHTS_KEYS = (
    "attribution",
    "commercial_use",
    "share_alike",
    "cache",
    "transformation",
    "valid_until",
)
ENCODING_KEYS = ("scale", "offset", "nodata", "unit", "vertical_datum")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


@dataclass(frozen=True)
class Rights:
    attribution: str
    commercial_use: str
    share_alike: bool
    cache: str
    transformation: str
    valid_until: str  # ISO date: compared as text, which orders ISO dates correctly

    def document(self) -> dict[str, Any]:
        return {key: getattr(self, key) for key in RIGHTS_KEYS}


@dataclass(frozen=True)
class Encoding:
    scale: float
    offset: float
    nodata: float | None
    unit: str
    vertical_datum: str

    def physical(self, stored: float) -> float:
        return stored * self.scale + self.offset


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def parse_rights(record: Any, reviewed: str, where: str) -> Rights:
    r = keys(record, RIGHTS_KEYS, f"{where}.rights")
    checks = (
        _text(r["attribution"]),
        r["commercial_use"] in COMMERCIAL,
        isinstance(r["share_alike"], bool),
        r["cache"] in PERMISSION,
        r["transformation"] in PERMISSION,
        isinstance(r["valid_until"], str) and bool(DATE.match(r["valid_until"])),
    )
    if not all(checks):
        raise SourceError(f"{where}.rights: registro de direitos malformado")
    if r["valid_until"] < reviewed:
        raise SourceError(f"{where}.rights: valid_until antes de terms_reviewed_at")
    return Rights(
        r["attribution"],
        r["commercial_use"],
        r["share_alike"],
        r["cache"],
        r["transformation"],
        r["valid_until"],
    )


def parse_encoding(record: Any, kind: str, where: str) -> Encoding | None:
    if kind == "imagery":
        if record is not None:
            raise SourceError(f"{where}: encoding só vale para elevation (use null)")
        return None
    e: Mapping[str, Any] = keys(record, ENCODING_KEYS, f"{where}.encoding")
    checks = (
        _number(e["scale"]) and e["scale"] != 0,
        _number(e["offset"]),
        e["nodata"] is None or _number(e["nodata"]),
        e["unit"] in UNITS,
        _text(e["vertical_datum"]),
    )
    if not all(checks):
        raise SourceError(f"{where}.encoding: codificação malformada")
    nodata = None if e["nodata"] is None else float(e["nodata"])
    return Encoding(float(e["scale"]), float(e["offset"]), nodata, e["unit"], e["vertical_datum"])


def parse_kind(value: Any, where: str) -> str:
    if value not in DATA_KINDS:
        raise SourceError(f"{where}: data_kind deve ser {', '.join(DATA_KINDS)}")
    return str(value)
