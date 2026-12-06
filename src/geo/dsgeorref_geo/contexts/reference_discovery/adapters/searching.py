"""Search request -> ReferenceCandidateSet from the prior alone (EPIC-022 Lote 1).

Every target gets a result: `unknown` is refused (national screening needs the relative
mosaic, BC-008), a sheet missing from the table is refused with `sheet_not_found`, and a
prior that touches no matching reference is refused with `no_reference_overlap`. Lote 2
adds the coarse localization in front of these windows.
"""

from ..domain.search import (
    CandidateSet,
    SearchError,
    SearchProfile,
    SearchRequest,
    SheetIndex,
    Target,
    TargetResult,
    from_prior,
    refused,
)
from .regions import region


def _target(
    target: Target, request: SearchRequest, profile: SearchProfile, sheets: SheetIndex
) -> TargetResult:
    if target.prior.kind == "unknown":
        detail = "triagem nacional ainda indisponível (depende do mosaico relativo, BC-008)"
        return refused(target, profile, "unknown_prior_unsupported", detail)
    try:
        regions = {r.asset_id: region(target.prior, r, sheets) for r in request.references}
    except SearchError as error:
        code = "sheet_not_found" if target.prior.kind == "sheet" else "invalid_prior"
        return refused(target, profile, code, str(error))
    return from_prior(target, request.references, regions, profile)


def search(request: SearchRequest, profile: SearchProfile, sheets: SheetIndex) -> CandidateSet:
    return CandidateSet(
        request_id=request.request_id,
        profile=(profile.profile_id, profile.profile_version, profile.sha256),
        targets=tuple(_target(t, request, profile, sheets) for t in request.targets),
    )
