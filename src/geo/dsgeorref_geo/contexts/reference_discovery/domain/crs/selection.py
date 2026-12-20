"""Choosing the WorkingMetricCRS of an area, with the reason (EPIC-093, ADR-072, REQ-CRS-004).

The working CRS is chosen, never assumed: among the candidates of the profile's family
(SIRGAS 2000 / UTM), the ones whose area of use, widened by the profile's margin (a UTM zone
serves a little past its 6 degrees; the distortion decides how far), covers the area, that are
projected and in metres, and whose largest scale distortion over the area stays within the
profile's limit; of those, the least distorted (to the ppm; ties: the zone of the area's
hemisphere, so a southern area gets positive northings, then the lowest EPSG code). EPSG:3857 is
never a working CRS, whatever its unit: its scale grows with the latitude. A CRS the caller
asks for by name goes through the same checks. With no candidate the selection is refused,
with each candidate's reason. The target CRS (the delivery) is the profile's.

The adapter measures each candidate (area of use, scale factors on a grid over the area);
this module decides and explains, and `parse_selection` recomputes the decision from the
measured candidates of a stored document.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

SELECTION_SCHEMA_VERSION = "1.0.0"
PROFILE_SCHEMA_VERSION = "1.0.0"
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
NEVER = {"EPSG:3857": "Web Mercator: a escala varia com a latitude; serve só para visualização"}
FAMILIES = ("sirgas2000-utm",)
AOI_KEYS = ("west", "south", "east", "north")  # degrees, EPSG:4674, longitude first


class SelectionError(ValueError):
    """A profile, an area or a stored selection that breaks its contract."""


@dataclass(frozen=True)
class SelectionProfile:
    profile_id: str
    family: str
    max_distortion_ppm: float
    area_of_use_margin_deg: float  # a projected CRS serves a little past its area of use
    target_crs: str


@dataclass(frozen=True)
class Candidate:
    """A CRS as the adapter measured it over the area."""

    crs: str
    name: str
    projected: bool
    unit: str
    covers: bool
    max_distortion_ppm: float | None  # None: it could not be measured over the area
    hemisphere: str | None = None  # "south" (false northing 10 000 km), "north" or None


def _number(document: Mapping[str, Any], key: str, low: float, high: float) -> float:
    value = document[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise SelectionError(f"perfil de seleção de CRS: {key} entre {low:g} e {high:g}")
    return float(value)


def parse_profile(document: Any) -> SelectionProfile:
    where = "perfil de seleção de CRS"
    keys = ("schema_version", "profile_id", "family", "max_distortion_ppm",
            "area_of_use_margin_deg", "target_crs")  # fmt: skip
    extra = set(document) - {*keys, "provisional", "note"} if isinstance(document, Mapping) else 0
    if not isinstance(document, Mapping) or extra or any(k not in document for k in keys):
        raise SelectionError(f"{where}: chaves {', '.join(keys)} (e provisional, note)")
    if document["schema_version"] != PROFILE_SCHEMA_VERSION:
        raise SelectionError(f"{where}: schema_version deve ser {PROFILE_SCHEMA_VERSION}")
    if document["family"] not in FAMILIES:
        raise SelectionError(f"{where}: family usa só {', '.join(FAMILIES)}")
    limit = _number(document, "max_distortion_ppm", 1e-9, 99_999)
    margin = _number(document, "area_of_use_margin_deg", 0, 6)
    if not isinstance(document["target_crs"], str) or not EPSG.match(document["target_crs"]):
        raise SelectionError(f"{where}: target_crs é um EPSG")
    return SelectionProfile(str(document["profile_id"]), document["family"], limit, margin,
                            document["target_crs"])  # fmt: skip


def parse_aoi(aoi: Any) -> dict[str, float]:
    if not isinstance(aoi, Mapping) or set(aoi) != set(AOI_KEYS):
        raise SelectionError(f"área: chaves {', '.join(AOI_KEYS)} (graus, EPSG:4674)")
    west, south, east, north = (aoi[k] for k in AOI_KEYS)
    values = [west, south, east, north]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
        raise SelectionError("área: números")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise SelectionError("área: oeste < leste e sul < norte, em graus")
    return {k: float(aoi[k]) for k in AOI_KEYS}


def why_not(candidate: Candidate, profile: SelectionProfile) -> str | None:
    """The reason a candidate cannot be the working CRS, or None when it can."""
    if candidate.crs in NEVER:
        return NEVER[candidate.crs]
    if not candidate.projected or candidate.unit != "metre":
        return "não é projetado em metros"
    if not candidate.covers:
        return (
            f"a área de uso do CRS, com {profile.area_of_use_margin_deg:g}° de margem, não "
            "cobre a área"
        )
    if candidate.max_distortion_ppm is None:
        return "a distorção não pôde ser medida na área"
    if candidate.max_distortion_ppm > profile.max_distortion_ppm:
        return (f"distorção de {candidate.max_distortion_ppm:.0f} ppm acima do limite de "
                f"{profile.max_distortion_ppm:.0f} ppm")  # fmt: skip
    return None


def _code(crs: str) -> int:
    return int(crs.split(":")[1])


def _row(candidate: Candidate, reason: str | None, chosen: bool) -> dict[str, Any]:
    distortion = candidate.max_distortion_ppm
    return {
        "crs": candidate.crs,
        "name": candidate.name,
        "projected": candidate.projected,
        "unit": candidate.unit,
        "covers_area": candidate.covers,
        "hemisphere": candidate.hemisphere,
        "max_distortion_ppm": None if distortion is None else round(distortion, 3),
        "chosen": chosen,
        "why_not": reason,
    }


def _explain(
    chosen: Candidate | None,
    candidates: Sequence[Candidate],
    reasons: Mapping[str, str | None],
    profile: SelectionProfile,
    requested: str | None,
) -> str:
    if chosen is None:
        why = "pedido" if requested else f"nenhum CRS de {profile.family} serve"
        return f"{why}: " + "; ".join(f"{c.crs} {reasons[c.crs]}" for c in candidates)
    if requested:
        return f"pedido e conferido: {chosen.max_distortion_ppm:.0f} ppm de distorção máxima"
    return (
        f"menor distorção entre os CRS de {profile.family} que cobrem a área: "
        f"{chosen.max_distortion_ppm:.0f} ppm (limite {profile.max_distortion_ppm:.0f})"
    )


def select(
    aoi: Mapping[str, float],
    candidates: Sequence[Candidate],
    profile: SelectionProfile,
    requested: str | None = None,
) -> dict[str, Any]:
    """The selection document (crs-selection 1.0.0): `selected` with the working CRS and the
    reason, or `refused` with each candidate's reason."""
    area = parse_aoi(aoi)
    reasons = {c.crs: why_not(c, profile) for c in candidates}
    side = "south" if area["south"] + area["north"] < 0 else "north"

    def order(c: Candidate) -> tuple[int, bool, int]:
        return round(c.max_distortion_ppm or 0.0), c.hemisphere not in (None, side), _code(c.crs)

    fit = sorted((c for c in candidates if reasons[c.crs] is None), key=order)
    chosen = fit[0] if fit else None
    reason = _explain(chosen, candidates, reasons, profile, requested)
    return {
        "schema_version": SELECTION_SCHEMA_VERSION,
        "profile_id": profile.profile_id,
        "area": area,
        "requested": requested,
        "state": "selected" if chosen else "refused",
        "working": None if chosen is None else {
            "crs": chosen.crs, "name": chosen.name, "axis_order": "easting_northing",
            "unit": "metre", "max_distortion_ppm": round(chosen.max_distortion_ppm or 0.0, 3),
        },
        "target": {"crs": profile.target_crs, "axis_order": "longitude_latitude", "unit": "degree"},
        "reason": reason,
        "candidates": [_row(c, reasons[c.crs], c is chosen) for c in candidates],
    }  # fmt: skip


def parse_selection(document: Any, profile: SelectionProfile) -> dict[str, Any]:
    """A stored selection, recomputed from its measured candidates: it must be exactly what
    they give under the profile."""
    try:
        candidates = [
            Candidate(
                c["crs"],
                c["name"],
                c["projected"],
                c["unit"],
                c["covers_area"],
                c["max_distortion_ppm"],
                c["hemisphere"],
            )
            for c in document["candidates"]
        ]
        again = select(document["area"], candidates, profile, document["requested"])
    except (KeyError, TypeError) as error:
        raise SelectionError(f"seleção de CRS ilegível: {error}") from error
    if document.get("schema_version") != SELECTION_SCHEMA_VERSION or again != document:
        raise SelectionError("seleção de CRS não confere com os candidatos e o perfil")
    return again
