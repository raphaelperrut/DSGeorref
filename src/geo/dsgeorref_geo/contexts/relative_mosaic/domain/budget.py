"""Whether a lot fits the disks and the memory of the computer, before anything is made
(EPIC-103 Lote 1, ADR-077 D1, REQ-RMQ-001).

A lot runs in three stages: `search` (the mosaic and where it falls; `analysis` is the kept
analysis of Brazil), `scenes` (the reference images of the area) and `cascade` (the attempts and
the delivery). Each item of the profile says what one of them writes, per pixel, per sample
(pixel x band), per photo, per scene or per lot, as `[likely, high]`, and whether it stays. What
does not stay is gone before the next stage, so what a disk must hold is the worst stage, not
the sum. What is already there is not asked again.

The answer only admits or refuses. It proposes no coarser pixel, no fewer photos and no looser
threshold: a lot that does not fit is told how much is missing.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import ceil, cos, radians
from typing import Any

from .profile import MosaicError

PROFILE_VERSION = "1.0.0"
STAGE = {"analysis": 0, "search": 0, "scenes": 1, "cascade": 2}
UNITS = ("pixel", "sample", "photo", "scene", "lot")
GB = 1024**3
ITEM = {"id", "place", "folder", "per", "bytes", "stays"}
STEP = {"step", "place", "bytes"}
HEAD = {"schema_version", "profile_id", "reserve_gb", "scene_km", "items", "memory"}
KM_PER_DEGREE = 111.2


def _pair(value: Any, where: str) -> None:
    numbers = isinstance(value, list) and len(value) == 2
    if not numbers or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
        raise MosaicError(f"{where}: bytes deve ser [provável, máximo]")
    if not 0 <= value[0] <= value[1]:
        raise MosaicError(f"{where}: 0 <= provável <= máximo")


def _rows(rows: Any, keys: set[str], optional: set[str], where: str) -> None:
    if not isinstance(rows, list) or not rows:
        raise MosaicError(f"{where}: lista vazia")
    for row in rows:
        if not isinstance(row, dict) or not keys <= set(row) or set(row) - keys - optional:
            raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))}")
        if row["place"] not in STAGE:
            raise MosaicError(f"{where}: place deve ser um de {', '.join(STAGE)}")
        _pair(row["bytes"], where)


def parse_budget_profile(document: Any) -> dict[str, Any]:
    where = "perfil do orçamento"
    if not isinstance(document, dict) or not set(document) >= HEAD:
        raise MosaicError(f"{where}: chaves {', '.join(sorted(HEAD))} (e provisional, note)")
    if set(document) - HEAD - {"provisional", "note"}:
        raise MosaicError(f"{where}: chave desconhecida")
    if document["schema_version"] != PROFILE_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {PROFILE_VERSION}")
    for name, high in (("reserve_gb", 10_000), ("scene_km", 1000)):
        value = document[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= high:
            raise MosaicError(f"{where}: {name} entre 0 e {high}")
    if document["scene_km"] < 1:
        raise MosaicError(f"{where}: scene_km a partir de 1")
    _rows(document["items"], ITEM, {"done", "note"}, f"{where}: items")
    _rows(document["memory"], STEP, {"note"}, f"{where}: memory")
    if any(i["per"] not in UNITS for i in document["items"]):
        raise MosaicError(f"{where}: per deve ser um de {', '.join(UNITS)}")
    return dict(document)


def scenes_over(places: Iterable[tuple[float, float]], side_km: float) -> int:
    """How many squares of `side_km` cover the photos (longitude, latitude), one after another
    from the west: what the catalogue will offer is not known yet."""
    left, count = sorted(places), 0
    while left:
        west = left[0][0]
        width = side_km / (KM_PER_DEGREE * max(cos(radians(left[0][1])), 0.1))
        column = [p for p in left if p[0] <= west + width]
        north = max(p[1] for p in column)
        if north - left[0][1] > side_km / KM_PER_DEGREE:  # the first one stays inside
            north = left[0][1] + side_km / KM_PER_DEGREE
        inside = {p for p in column if north - side_km / KM_PER_DEGREE <= p[1] <= north}
        left = [p for p in left if p not in inside]
        count += 1
    return count


def scenes_for(area_km2: float, side_km: float) -> int:
    """The same with no position known: the ground the photos cover, as if none overlapped."""
    return max(1, ceil(area_km2 / side_km**2))


@dataclass(frozen=True)
class Need:
    item: str
    place: str
    volume: str
    stays: bool
    likely: int  # still to be written
    high: int
    have: int  # already there


def need(
    row: Mapping[str, Any], units: Mapping[str, float], volume: str, have: int, kept: float = 0
) -> Need:
    """What an item still asks for; `have` below 0 means it is finished. `kept`: of its units,
    the ones that are probably on the disk already; the worst case does not count on them."""
    likely, high = (float(b) * units[row["per"]] for b in row["bytes"])
    likely -= float(row["bytes"][0]) * min(kept, units[row["per"]])
    if have < 0:
        likely = high = 0.0
    had = max(have, 0)
    left, most = max(0, ceil(likely) - had), max(0, ceil(high) - had)
    return Need(row["id"], row["place"], volume, bool(row["stays"]), left, most, had)


def peaks(needs: Iterable[Need]) -> dict[str, dict[str, int]]:
    """Per volume, the most it must take at one time and what stays on it, likely and high."""
    rows, found = list(needs), {}
    for volume in sorted({n.volume for n in rows}):
        told: dict[str, int] = {}
        for kind in ("likely", "high"):
            kept = worst = 0
            for stage in sorted(set(STAGE.values())):
                here = [n for n in rows if n.volume == volume and STAGE[n.place] == stage]
                worst = max(worst, kept + sum(getattr(n, kind) for n in here))
                kept += sum(getattr(n, kind) for n in here if n.stays)
            told |= {f"peak_{kind}": worst, f"stays_{kind}": kept}
        found[volume] = told
    return found


def disk_verdict(peak: Mapping[str, int], free: int, reserve: int) -> tuple[str, int]:
    """`fits`, `tight` (only the high estimate does not) or `does_not_fit`, and what is missing."""
    room = free - reserve
    if peak["peak_likely"] > room:
        return "does_not_fit", peak["peak_likely"] - room
    if peak["peak_high"] > room:
        return "tight", peak["peak_high"] - room
    return "fits", 0


def memory_verdict(step: Mapping[str, Any], total: int, available: int) -> str:
    """The whole memory decides; what other programs hold now can be given back."""
    likely, high = step["bytes"]
    if likely > total:
        return "does_not_fit"
    return "tight" if high > available else "fits"


ORDER = ("fits", "tight", "does_not_fit")


def worst(verdicts: Iterable[str]) -> str:
    return max(verdicts, key=ORDER.index, default="fits")


def ground_km2(sizes: Iterable[tuple[int, int]], gsd_m: float) -> float:
    return sum(w * h for w, h in sizes) * gsd_m**2 / 1e6
