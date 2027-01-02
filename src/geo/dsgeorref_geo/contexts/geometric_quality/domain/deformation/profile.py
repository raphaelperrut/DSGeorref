"""The profile of the heat map (EPIC-038, ADR-094 D4): how fine it is, which points speak for
a cell, and where the colours change, the same in every lot."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

PROFILE_VERSION = "1.0.0"
NUMBERS = {"cells_per_side": (4, 128), "nearest_points": (1, 50), "min_points": (1, 50)}
KEYS = {"schema_version", "profile_id", "provisional", "note", "reach_ratio",
        "precision_breaks_m", "stretch_breaks_pct", *NUMBERS}  # fmt: skip


class HeatError(ValueError):
    """A heat map profile or document that breaks its form."""


@dataclass(frozen=True)
class HeatProfile:
    profile_id: str
    sha256: str
    cells_per_side: int
    nearest_points: int
    min_points: int
    reach_ratio: float
    precision_breaks_m: tuple[float, ...]
    stretch_breaks_pct: tuple[float, ...]


def _breaks(document: Any, name: str) -> tuple[float, ...]:
    values = document[name]
    numbers = isinstance(values, list) and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in values
    )
    if not numbers or not 2 <= len(values) <= 8 or sorted(set(values)) != values:
        raise HeatError(f"perfil do mapa de calor: {name} de 2 a 8 números, em ordem")
    return tuple(float(v) for v in values)


def parse_heat_profile(document: Any) -> HeatProfile:
    where = "perfil do mapa de calor"
    if not isinstance(document, dict) or set(document) != KEYS:
        raise HeatError(f"{where}: chaves {', '.join(sorted(KEYS))}")
    if document["schema_version"] != PROFILE_VERSION:
        raise HeatError(f"{where}: schema_version deve ser {PROFILE_VERSION}")
    for name, (low, high) in NUMBERS.items():
        if type(document[name]) is not int or not low <= document[name] <= high:
            raise HeatError(f"{where}: {name} de {low} a {high}")
    reach = document["reach_ratio"]
    if isinstance(reach, bool) or not isinstance(reach, int | float) or not 0 < reach <= 1:
        raise HeatError(f"{where}: reach_ratio entre 0 e 1")
    if document["min_points"] > document["nearest_points"]:
        raise HeatError(f"{where}: min_points passa de nearest_points")
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return HeatProfile(
        profile_id=str(document["profile_id"]),
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        cells_per_side=document["cells_per_side"],
        nearest_points=document["nearest_points"],
        min_points=document["min_points"],
        reach_ratio=float(reach),
        precision_breaks_m=_breaks(document, "precision_breaks_m"),
        stretch_breaks_pct=_breaks(document, "stretch_breaks_pct"),
    )
