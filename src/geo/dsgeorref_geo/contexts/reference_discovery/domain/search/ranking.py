"""Windows from the prior alone (EPIC-022 Lote 1); Lote 2 puts coarse matches first.

The prior arrives already as a `Region` in each reference's CRS (the adapter converts
sheets, boxes and points with pyproj). Prior windows carry score 0: no image evidence
backs them yet, and the explanation says where in the prior they sit.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from .candidates import Candidate, TargetResult
from .profile import SearchProfile
from .request import Reference, Target
from .windows import Box, Window, around, capped, grid, side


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


def from_prior(
    target: Target,
    references: tuple[Reference, ...],
    regions: Mapping[str, Region],
    profile: SearchProfile,
) -> TargetResult:
    size = side(target, profile)
    found: list[tuple[float, int, Reference, Window, str]] = []
    cut = False
    for order, ref in enumerate(r for r in references if "matching" in r.uses):
        region = regions[ref.asset_id]
        if region.center is not None:
            windows = [around(region.center, size, region.radius_m)]
        elif region.box is not None:
            windows = grid(region.box, size, profile.overlap_ratio)
        else:
            windows = []
        kept, truncated = capped(windows, ref.bounds, profile.max_windows)
        cut |= truncated
        found += [
            (w.distance_m, order, ref, w, _explain(w, region, i + 1, len(kept)))
            for i, w in enumerate(kept)
        ]
    if not found:
        return refused(
            target,
            profile,
            "no_reference_overlap",
            "nenhuma referência de matching toca a área prévia",
        )
    found.sort(key=lambda item: (round(item[0], 6), item[1]))
    cut |= len(found) > profile.max_windows
    chosen = found[: profile.max_windows]
    candidates = tuple(
        Candidate(rank, ref.asset_id, ref.crs, w.bounds, 0.0, "prior_grid", why)
        for rank, (_, _, ref, w, why) in enumerate(chosen, start=1)
    )
    budget = (profile.max_windows, len(candidates), profile.max_seconds, 0.0)
    return TargetResult(target.target_id, "ranked", None, cut, budget, None, candidates)
