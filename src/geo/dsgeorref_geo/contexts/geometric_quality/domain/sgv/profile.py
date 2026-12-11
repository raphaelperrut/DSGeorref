"""SGVProfile, the QualityProfile of the SGV (EPIC-024 Lote 1, EPIC-025 Lote 1, ADR-046,
REQ-QUAL-004): immutable, versioned, hashed, with its lineage and calibration inside.

Hard gates are the catalog's constant list; a profile can only state the minimum of
inliers. Every review gate of the catalog needs its two thresholds, and `accept` must be
on the good side of `reject` (direction from the catalog), so the gray zone is never
inverted. Keys are exactly the contract's: an unknown or misplaced key fails closed,
like anything else.

2.1.0 (EPIC-050 Lote 4) adds `measurement.useful_area`: `border_band` (as 2.0.0: the
photo rectangle minus a fixed band of `useful_area_border_ratio`) or `analysis_mask` (the
terrain of the photo's analysis mask, EPIC-045: its bounding box in original pixels).
With `analysis_mask` the band ratio is not used, and a photo without its mask is refused,
never measured on the band instead. A 2.0.0 profile reads as `border_band`.
"""

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .catalog import HARD_GATES, REVIEW_GATES
from .errors import SgvError
from .lineage import VERSION, Calibration, Lineage, parse_calibration, parse_lineage

PROFILE_SCHEMA_VERSION = "2.0.0"
MASK_SCHEMA_VERSION = "2.1.0"  # measurement.useful_area (EPIC-050 Lote 4)
SCHEMA_VERSIONS = (PROFILE_SCHEMA_VERSION, MASK_SCHEMA_VERSION)
USEFUL_AREAS = ("border_band", "analysis_mask")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")


@dataclass(frozen=True)
class SgvProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    input_class: str
    stratum: Mapping[str, Any]
    min_inliers: int
    review: Mapping[str, tuple[float, float]]  # gate -> (accept, reject)
    jacobian_grid: int
    coverage_grid: int
    useful_area_border_ratio: float
    lineage: Lineage
    calibration: Calibration | None
    sha256: str
    useful_area: str = "border_band"  # or analysis_mask (2.1.0)


def digest(document: Mapping[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _get(record: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(record, Mapping) or key not in record:
        raise SgvError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise SgvError(f"{where}: campo {key} com tipo inválido")
    return value


TOP = (
    "schema_version",
    "profile_id",
    "profile_version",
    "provisional",
    "applies_to",
    "hard_gates",
    "hard_limits",
    "review",
    "measurement",
    "lineage",
    "calibration",
)
SECTIONS = {
    "applies_to": ("input_class", "stratum"),
    "hard_limits": ("min_inliers", "context_margin"),
    "measurement": ("jacobian_grid", "coverage_grid", "useful_area_border_ratio"),
}


def _exact_keys(document: Any, where: str, version: str) -> None:
    """An unknown key is refused, never ignored: a misplaced threshold must not pass."""
    if not isinstance(document, Mapping) or set(document) != set(TOP):
        raise SgvError(f"{where}: chaves de topo devem ser exatamente {', '.join(TOP)}")
    sections = dict(SECTIONS)
    if version == MASK_SCHEMA_VERSION:
        sections["measurement"] = (*SECTIONS["measurement"], "useful_area")
    for section, keys in sections.items():
        if not isinstance(document[section], Mapping) or set(document[section]) != set(keys):
            raise SgvError(f"{where}.{section}: chaves devem ser exatamente {', '.join(keys)}")


def _number(record: Any, key: str, where: str) -> float:
    value = float(_get(record, key, (int, float), where))
    if not math.isfinite(value):
        raise SgvError(f"{where}: {key} não finito")
    return value


def _review(record: Any) -> dict[str, tuple[float, float]]:
    w = "perfil SGV.review"
    if not isinstance(record, Mapping) or set(record) != set(REVIEW_GATES):
        raise SgvError(f"{w}: precisa ter exatamente os gates revisáveis do catálogo")
    out = {}
    for name, (metric, _) in REVIEW_GATES.items():
        if not isinstance(record[name], Mapping) or set(record[name]) != {"accept", "reject"}:
            raise SgvError(f"{w}.{name}: chaves devem ser exatamente accept e reject")
        accept, reject = _number(record[name], "accept", w), _number(record[name], "reject", w)
        good = accept <= reject if metric.direction == "lower_is_better" else accept >= reject
        if not good:
            raise SgvError(f"{w}.{name}: accept precisa ficar do lado bom de reject")
        out[name] = (accept, reject)
    return out


def _version(document: Mapping[str, Any], where: str) -> str:
    version: str = _get(document, "profile_version", str, where)
    if not VERSION.match(version):
        raise SgvError(f"{where}: profile_version deve ser MAJOR.MINOR.PATCH")
    return version


def parse_sgv_profile(document: Any) -> SgvProfile:
    w = "perfil SGV"
    schema = _get(document, "schema_version", str, w)
    if schema not in SCHEMA_VERSIONS:
        raise SgvError(f"{w}: schema_version deve ser {' ou '.join(SCHEMA_VERSIONS)}")
    _exact_keys(document, w, schema)
    if _get(document, "hard_gates", list, w) != list(HARD_GATES):
        raise SgvError(f"{w}: os gates duros são fixos e não se removem nem se reordenam")
    limits, applies = (
        _get(document, "hard_limits", Mapping, w),
        _get(document, "applies_to", Mapping, w),
    )
    if _get(limits, "context_margin", str, w) != "half_window":
        raise SgvError(f"{w}: context_margin deve ser half_window")
    measure = _get(document, "measurement", Mapping, w)
    profile_id = _get(document, "profile_id", str, w)
    min_inliers = _get(limits, "min_inliers", int, w)
    grids = _get(measure, "jacobian_grid", int, w), _get(measure, "coverage_grid", int, w)
    border = _number(measure, "useful_area_border_ratio", w)
    area = measure.get("useful_area", "border_band")
    if area not in USEFUL_AREAS:
        raise SgvError(f"{w}: useful_area deve ser {' ou '.join(USEFUL_AREAS)}")
    if (
        not ID.match(profile_id)
        or min_inliers < 4
        or grids[0] < 3
        or grids[1] < 2
        or not 0 <= border <= 0.4
    ):
        raise SgvError(f"{w}: id, mínimo de inliers ou medição fora do permitido")
    provisional = _get(document, "provisional", bool, w)
    return SgvProfile(
        profile_id=profile_id,
        profile_version=_version(document, w),
        provisional=provisional,
        input_class=_get(applies, "input_class", str, w),
        stratum=dict(_get(applies, "stratum", Mapping, w)),
        min_inliers=min_inliers,
        review=_review(_get(document, "review", Mapping, w)),
        jacobian_grid=grids[0],
        coverage_grid=grids[1],
        useful_area_border_ratio=border,
        lineage=parse_lineage(document["lineage"], profile_id),
        calibration=parse_calibration(document["calibration"], provisional),
        sha256=digest(document),
        useful_area=str(area),
    )
