"""An audited custom clone only tightens its parent (EPIC-025 Lote 1, REQ-QUAL-004, D2).

`clone_violations(child, parent)` lists every way a clone departs from that rule, so the
registry and the clone command refuse it with the reasons. A clone must name this very
parent (id, version, SHA-256), keep its calibration, provisional mark, input class,
stratum and measurement (changing how a metric is measured changes what it means), keep
at least its minimum of inliers, and move each review threshold only toward the strict
side. Loosening anything needs a new official, calibrated version. Hard gates are the
catalog's constant list in every profile, so no clone can switch one off.
"""

from .catalog import REVIEW_GATES
from .profile import SgvProfile


def _stricter(name: str, child: float, parent: float) -> bool:
    metric, _ = REVIEW_GATES[name]
    return child <= parent if metric.direction == "lower_is_better" else child >= parent


def _measurement(profile: SgvProfile) -> tuple[int, int, float, str]:
    return (
        profile.jacobian_grid,
        profile.coverage_grid,
        profile.useful_area_border_ratio,
        profile.useful_area,
    )


def clone_violations(child: SgvProfile, parent: SgvProfile) -> list[str]:
    out = []
    if child.lineage.origin != "custom":
        out.append("o clone deve ter origin custom")
    if child.lineage.parent != (parent.profile_id, parent.profile_version, parent.sha256):
        out.append("o clone deve apontar para este pai (id, versão e SHA-256)")
    kept = {
        "calibração": (child.calibration, parent.calibration),
        "provisional": (child.provisional, parent.provisional),
        "classe de entrada": (child.input_class, parent.input_class),
        "estrato": (dict(child.stratum), dict(parent.stratum)),
        "medição": (
            _measurement(child),
            _measurement(parent),
        ),
    }
    out += [f"o clone não pode mudar {what}" for what, (a, b) in kept.items() if a != b]
    if child.min_inliers < parent.min_inliers:
        out.append(f"min_inliers afrouxado: {child.min_inliers} < {parent.min_inliers}")
    for name, (accept, reject) in child.review.items():
        base_accept, base_reject = parent.review[name]
        if not _stricter(name, accept, base_accept) or not _stricter(name, reject, base_reject):
            out.append(
                f"{name} afrouxado: ({accept}, {reject}) contra ({base_accept}, {base_reject})"
            )
    return out
