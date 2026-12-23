"""Orthophoto or homography: the rule of the product (EPIC-111 Lote 1, ADR-062, D2, D5).

`ortho-profile` 1.1.0 holds every threshold of the rule, provisional and versioned, none in
code (1.1.0 adds `fit`, how the pose is fitted, EPIC-111 Lote 2):
- `fit`: the points (`putatives`, every correspondence of the gcps.json, or `inliers`, the
  homography's), the reprojection threshold, confidence and iterations of the PnP with
  USAC_MAGSAC, and how many focal lengths to try for an estimated camera profile;
- `relief`: the amplitude of the terrain model inside the photo's probable area, between two
  percentiles (2 and 98), must reach `min_m`;
- `camera`: the pose must be plausible, with the altitude of the centre of projection in
  `altitude_m`, the tilt at most `max_tilt_deg`, the median reprojection error at most
  `max_median_reprojection_px` and at least `min_points` points;
- `dem`: the terrain model must cover at least `min_coverage` of the area.

Since 1.2.0 (EPIC-059 Lote 7, ADR-062 D22, the Owner's decision of 19/12/2026)
`accept_reviewable`: a homography the SGV sent to review may still become an orthophoto when
everything else of the rule passes (terrain model, relief, camera within the tolerance); a
rejected one never does. 1.1.0 is read as `accept_reviewable: false`.

Since 1.3.0 (EPIC-112 Lote 3) `fit.refine`: after the PnP, the pose and the affinity of the
image (aspect and shear) are refined together over the points, each one weighted by its
error (`robust_px`: where a point's weight halves), and the affinity must stay within
`max_aspect_ratio` and `max_shear_ratio`. Older profiles have none: square pixels, as before.

`choose` walks the rule in order and stops at the first answer:
1. the SGV did not accept the homography (and it is not a reviewable one the profile lets
   through): `homography` (`homography_not_accepted`), since the orthophoto only comes from
   an accepted homography, or a reviewable one under `accept_reviewable`;
2. no terrain model, or not enough coverage: `homography` (`dem_missing`);
3. relief below the threshold: `homography` (`relief_below_threshold`);
4. a camera gate failed, or no pose at all: `homography` (`camera_implausible`);
5. otherwise: `orthophoto` (`orthophoto`, or `orthophoto_reviewable` for a reviewable one).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, field, integer, number, section

ORTHO_PROFILE_VERSION = "1.3.0"
READ = ("1.1.0", "1.2.0", ORTHO_PROFILE_VERSION)
KEYS = {"schema_version", "profile_id", "provisional", "fit", "relief", "camera", "dem"}
FIT_KEYS = {"points", "threshold_px", "confidence", "max_iterations", "focal_steps"}
REFINE_KEYS = {"robust_px", "max_aspect_ratio", "max_shear_ratio"}
CAMERA_KEYS = {"altitude_m", "max_tilt_deg", "max_median_reprojection_px", "min_points"}
REASONS = (
    "homography_not_accepted",
    "dem_missing",
    "relief_below_threshold",
    "camera_implausible",
    "orthophoto",
    "orthophoto_reviewable",
)


@dataclass(frozen=True)
class Refine:
    robust_px: float  # the error at which a point weighs half
    max_aspect_ratio: float
    max_shear_ratio: float


@dataclass(frozen=True)
class Fit:
    points: str  # putatives | inliers
    threshold_px: float
    confidence: float
    max_iterations: int
    focal_steps: int
    refine: Refine | None = None  # 1.3.0


@dataclass(frozen=True)
class OrthoProfile:
    profile_id: str
    provisional: bool
    fit: Fit
    percentiles: tuple[float, float]
    min_relief_m: float
    altitude_m: tuple[float, float]
    max_tilt_deg: float
    max_median_reprojection_px: float
    min_points: int
    min_coverage: float
    accept_reviewable: bool = False  # 1.2.0, D22


@dataclass(frozen=True)
class Gate:
    gate: str
    value: float | None
    passed: bool


@dataclass(frozen=True)
class Decision:
    product: str  # orthophoto | homography
    reason: str


def _pair(record: Mapping[str, Any], key: str, where: str, high: float) -> tuple[float, float]:
    value = field(record, key, list, where)
    numbers = [v for v in value if isinstance(v, int | float) and not isinstance(v, bool)]
    if len(value) != 2 or len(numbers) != 2 or not 0 <= numbers[0] < numbers[1] <= high:
        raise GeoreferencingError(f"{where}: {key} deve ser [mínimo, máximo] crescente")
    return float(numbers[0]), float(numbers[1])


def _refine(record: Mapping[str, Any], where: str) -> Refine:
    if set(record) != REFINE_KEYS:
        raise GeoreferencingError(f"{where}: chaves devem ser {', '.join(sorted(REFINE_KEYS))}")
    return Refine(
        number(record, "robust_px", where, 0.0, 1e4, open_low=True),
        number(record, "max_aspect_ratio", where, 0.0, 0.2),
        number(record, "max_shear_ratio", where, 0.0, 0.2),
    )


def _fit(record: Mapping[str, Any], where: str, refined: bool) -> Fit:
    keys = FIT_KEYS | ({"refine"} if refined else set())
    if set(record) != keys:
        raise GeoreferencingError(f"{where}: chaves devem ser {', '.join(sorted(keys))}")
    return Fit(
        choice(record, "points", where, ("putatives", "inliers")),
        number(record, "threshold_px", where, 0.0, 1e4, open_low=True),
        number(record, "confidence", where, 0.0, 1.0, open_low=True),
        integer(record, "max_iterations", where, 1),
        integer(record, "focal_steps", where, 2),
        _refine(section(record, "refine", where), f"{where}.refine") if refined else None,
    )


def parse_ortho_profile(document: Any) -> OrthoProfile:
    w = "perfil de ortofoto"
    version = document.get("schema_version") if isinstance(document, Mapping) else None
    keys = KEYS | (set() if version == "1.1.0" else {"accept_reviewable"})
    if not isinstance(document, Mapping) or set(document) != keys:
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(sorted(keys))}")
    if version not in READ:
        raise GeoreferencingError(f"{w}: schema_version deve ser um de {', '.join(READ)}")
    reviewable = document.get("accept_reviewable", False)
    if not isinstance(reviewable, bool):
        raise GeoreferencingError(f"{w}: accept_reviewable deve ser booleano")
    relief = section(document, "relief", w)
    camera = section(document, "camera", w)
    dem = section(document, "dem", w)
    if (
        set(relief) != {"percentiles", "min_m"}
        or set(camera) != CAMERA_KEYS
        or set(dem) != {"min_coverage"}
    ):
        raise GeoreferencingError(f"{w}: relief, camera ou dem com chaves inválidas")
    return OrthoProfile(
        field(document, "profile_id", str, w),
        field(document, "provisional", bool, w),
        _fit(section(document, "fit", w), f"{w}.fit", version == ORTHO_PROFILE_VERSION),
        _pair(relief, "percentiles", f"{w}.relief", 100.0),
        number(relief, "min_m", f"{w}.relief", 0.0, 1e4),
        _pair(camera, "altitude_m", f"{w}.camera", 1e5),
        number(camera, "max_tilt_deg", f"{w}.camera", 0.0, 90.0, open_low=True),
        number(camera, "max_median_reprojection_px", f"{w}.camera", 0.0, 1e4, open_low=True),
        integer(camera, "min_points", f"{w}.camera", 4),
        number(dem, "min_coverage", f"{w}.dem", 0.0, 1.0, open_low=True),
        reviewable,
    )


def camera_gates(
    profile: OrthoProfile,
    altitude_m: float,
    tilt_deg: float,
    median_px: float,
    points: int,
    affinity: tuple[float, float] = (0.0, 0.0),
) -> list[Gate]:
    low, high = profile.altitude_m
    gates = [
        Gate("altitude", altitude_m, math.isfinite(altitude_m) and low <= altitude_m <= high),
        Gate("tilt", tilt_deg, math.isfinite(tilt_deg) and tilt_deg <= profile.max_tilt_deg),
        Gate(
            "reprojection",
            median_px,
            math.isfinite(median_px) and median_px <= profile.max_median_reprojection_px,
        ),
        Gate("points", float(points), points >= profile.min_points),
    ]
    if (refine := profile.fit.refine) is not None:
        aspect, shear = (abs(v) for v in affinity)
        inside = aspect <= refine.max_aspect_ratio and shear <= refine.max_shear_ratio
        gates.append(Gate("affinity", max(aspect, shear), inside))
    return gates


def choose(
    profile: OrthoProfile,
    homography_accepted: bool,
    coverage: float | None,
    relief_m: float | None,
    gates: list[Gate] | None,
    reviewable: bool = False,
) -> Decision:
    """`reviewable`: the SGV sent the homography to review (not accepted, not rejected)."""
    through = not homography_accepted and reviewable and profile.accept_reviewable
    if not homography_accepted and not through:
        return Decision("homography", "homography_not_accepted")
    if coverage is None or not coverage >= profile.min_coverage:
        return Decision("homography", "dem_missing")
    if relief_m is None or not relief_m >= profile.min_relief_m:
        return Decision("homography", "relief_below_threshold")
    if not gates or not all(g.passed for g in gates):
        return Decision("homography", "camera_implausible")
    return Decision("orthophoto", "orthophoto_reviewable" if through else "orthophoto")
