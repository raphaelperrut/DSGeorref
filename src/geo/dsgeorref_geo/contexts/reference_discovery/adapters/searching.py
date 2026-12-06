"""Search request -> ReferenceCandidateSet (EPIC-022 Lotes 1 and 2).

Every target gets a result: `unknown` is refused (national screening needs the relative
mosaic, BC-008), a sheet missing from the table is refused with `sheet_not_found`, and a
prior that touches no matching reference is refused with `no_reference_overlap`.

With the files at hand (`files`: target and reference ids -> paths), each target is
first located coarsely on every `localization` reference (the best by inliers wins) and
that window leads the ranking, ahead of the prior grid; `localization_note` says why the
coarse localization was used or discarded. Without files the ranking is the prior grid.
"""

import dataclasses
import time
from collections.abc import Mapping
from pathlib import Path

from dsgeorref_geo.contexts.georeferencing.domain.homography import MatchingProfile, parse_profile

from ..domain.search import (
    CandidateSet,
    Localization,
    Region,
    SearchError,
    SearchProfile,
    SearchRequest,
    SheetIndex,
    Target,
    TargetResult,
    around,
    from_prior,
    refused,
    side,
)
from ..domain.search.windows import Box
from .localization import locate
from .regions import region, reproject


def _area(found: Region, size: float) -> Box | None:
    if found.box is not None:
        return found.box
    if found.center is not None:
        return around(found.center, size, found.radius_m).bounds
    return None


def _locate(
    target: Target,
    request: SearchRequest,
    regions: Mapping[str, Region],
    profile: SearchProfile,
    matching: MatchingProfile,
    files: Mapping[str, Path],
) -> tuple[Localization | None, str | None]:
    size = side(target, profile)
    best: Localization | None = None
    notes = []
    for ref in (r for r in request.references if "localization" in r.uses):
        area = _area(regions[ref.asset_id], size)
        if area is None or target.target_id not in files or ref.asset_id not in files:
            continue
        found, why = locate(
            target,
            files[target.target_id],
            ref,
            files[ref.asset_id],
            area,
            size / 2,
            profile,
            matching,
        )
        notes.append(f"{ref.asset_id}: {why}")
        if found is not None and (best is None or found.inliers > best.inliers):
            best = found
    return best, ("; ".join(notes) or None)


def _target(
    target: Target,
    request: SearchRequest,
    profile: SearchProfile,
    sheets: SheetIndex,
    matching: MatchingProfile,
    files: Mapping[str, Path] | None,
) -> TargetResult:
    if target.prior.kind == "unknown":
        detail = "triagem nacional ainda indisponível (depende do mosaico relativo, BC-008)"
        return refused(target, profile, "unknown_prior_unsupported", detail)
    try:
        regions = {r.asset_id: region(target.prior, r, sheets) for r in request.references}
    except SearchError as error:
        code = "sheet_not_found" if target.prior.kind == "sheet" else "invalid_prior"
        return refused(target, profile, code, str(error))
    start = time.monotonic()
    located, note = (
        (None, None)
        if files is None
        else _locate(target, request, regions, profile, matching, files)
    )
    centers = {}
    if located is not None:
        for ref in request.references:
            centers[ref.asset_id] = reproject(located.center, located.crs, ref.crs)
    result = from_prior(
        target, request.references, regions, profile, located, centers, time.monotonic() - start
    )
    return dataclasses.replace(result, localization_note=note)


def search(
    request: SearchRequest,
    profile: SearchProfile,
    sheets: SheetIndex,
    files: Mapping[str, Path] | None = None,
) -> CandidateSet:
    matching = parse_profile(profile.matching_profile)
    return CandidateSet(
        request_id=request.request_id,
        profile=(profile.profile_id, profile.profile_version, profile.sha256),
        targets=tuple(
            _target(t, request, profile, sheets, matching, files) for t in request.targets
        ),
    )
