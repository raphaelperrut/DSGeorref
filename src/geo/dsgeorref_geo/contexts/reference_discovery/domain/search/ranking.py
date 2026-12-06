"""Ranked windows: the coarse localization first (Lote 2), then the prior grid (Lote 1).

The prior arrives already as a `Region` in each reference's CRS (the adapter converts
sheets, boxes and points with pyproj), and so does the coarse centre. A coarse window is
centred on the estimated centre and grows twice its uncertainty; its score is
inliers / (inliers + minimum inliers), in (0, 1), and its explanation names the evidence.
Prior windows carry score 0: no image evidence backs them, and the explanation says
where in the prior they sit. The grid covers the prior area grown by half a window, the
same margin the coarse localization reads: a photo on a sheet edge has its centre outside
the sheet (on AST-10, 3 of 15 development photos). All windows share one budget.
"""

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass

from .candidates import Candidate, Localization, TargetResult
from .profile import SearchProfile
from .request import Reference, Target
from .windows import Box, Window, around, capped, grid, grown, side, touches


@dataclass(frozen=True)
class Region:
    """The prior in one reference's CRS: an area, or a centre with a radius."""

    box: Box | None = None
    center: tuple[float, float] | None = None
    radius_m: float = 0.0
    label: str = ""


def _explain(window: Window, region: Region, index: int, total: int) -> str:
    if region.center is not None:
        radius = f"{region.radius_m:.0f} m"
        return f"janela em volta do ponto prévio ({region.label}), raio de incerteza {radius}"
    km = window.distance_m / 1000
    return f"grade sobre {region.label}: janela {index} de {total}, a {km:.1f} km do centro da área"


def refused(target: Target, profile: SearchProfile, code: str, detail: str) -> TargetResult:
    budget = (profile.max_windows, 0, profile.max_seconds, 0.0)
    return TargetResult(target.target_id, "refused", (code, detail), False, budget, None, ())


def _coarse(
    located: Localization,
    centers: Mapping[str, tuple[float, float]],
    refs: list[Reference],
    size: float,
    profile: SearchProfile,
) -> list[Candidate]:
    score = round(located.inliers / (located.inliers + profile.min_inliers), 4)
    why = (
        f"casamento grosso com {located.reference_asset_id}: {located.inliers} inliers, "
        f"incerteza de {located.uncertainty_m:.0f} m"
    )
    out = []
    for ref in refs:
        if ref.asset_id in centers:
            window = around(centers[ref.asset_id], size, located.uncertainty_m)
            if touches(window.bounds, ref.bounds):
                out.append(
                    Candidate(0, ref.asset_id, ref.crs, window.bounds, score, "coarse_match", why)
                )
    return out


def from_prior(
    target: Target,
    references: tuple[Reference, ...],
    regions: Mapping[str, Region],
    profile: SearchProfile,
    located: Localization | None = None,
    centers: Mapping[str, tuple[float, float]] | None = None,
    seconds: float = 0.0,
) -> TargetResult:
    size = side(target, profile)
    matching = [r for r in references if "matching" in r.uses]
    first = [] if located is None else _coarse(located, centers or {}, matching, size, profile)
    found: list[tuple[float, int, Reference, Window, str]] = []
    cut = False
    for order, ref in enumerate(matching):
        region = regions[ref.asset_id]
        if region.center is not None:
            windows = [around(region.center, size, region.radius_m)]
        elif region.box is not None:
            windows = grid(grown(region.box, size / 2), size, profile.overlap_ratio)
        else:
            windows = []
        kept, truncated = capped(windows, ref.bounds, profile.max_windows)
        cut |= truncated
        found += [
            (w.distance_m, order, ref, w, _explain(w, region, i + 1, len(kept)))
            for i, w in enumerate(kept)
        ]
    if not found and not first:
        detail = "nenhuma referência de matching toca a área prévia"
        return refused(target, profile, "no_reference_overlap", detail)
    found.sort(key=lambda item: (round(item[0], 6), item[1]))
    ordered = first + [
        Candidate(0, ref.asset_id, ref.crs, w.bounds, 0.0, "prior_grid", why)
        for _, _, ref, w, why in found
    ]
    cut |= len(ordered) > profile.max_windows or seconds > profile.max_seconds
    candidates = tuple(
        dataclasses.replace(c, rank=rank)
        for rank, c in enumerate(ordered[: profile.max_windows], start=1)
    )
    budget = (profile.max_windows, len(candidates), profile.max_seconds, round(seconds, 1))
    return TargetResult(target.target_id, "ranked", None, cut, budget, located, candidates)
