"""The runner manifest of the classic pipeline (EPIC-026 Lote 3, REQ-AI-005).

Same shape as the provenance contract's runner manifest (BC-013): what ran (the classic
pipeline and its version), where (CPU), at which precision (features and descriptors in
float32), after which preparation steps with their effective parameters (from the
matching profile), with which seed and libraries. Detection, matching and estimation
parameters stay in the matching profile, which the provenance names by SHA-256.
`CLASSIC_RUNNER_VERSION` changes whenever the pipeline's behaviour changes. With analysis
masks (EPIC-045 Lote 2) the target's features come from the terrain of each photo's mask
instead of the fixed border band, and the step says so. With a pyramid in the profile
(EPIC-047), the `pyramid` step names its parameters; each candidate keeps the levels it
went through.
"""

from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from .profile import MatchingProfile

CLASSIC_RUNNER_ID = "dsgeorref-classico"
CLASSIC_RUNNER_VERSION = "1.0.0"


def classic_runner(
    profile: MatchingProfile,
    seed: int | None,
    libraries: Mapping[str, str],
    masked: bool = False,
) -> dict[str, Any]:
    p = profile.preparation
    steps: list[dict[str, Any]] = [
        {"step": "grayscale", "params": {"bands": "visible_without_nir"}},
        {"step": "resample", "params": {"working_gsd_m": p.working_gsd_m}},
    ]
    if p.clahe is not None:
        steps.append(
            {"step": "clahe", "params": {"clip_limit": p.clahe[0], "tile_grid": p.clahe[1]}}
        )
    target: dict[str, Any] = {"step": "target_border", "params": {"ratio": p.target_border_ratio}}
    if masked:
        target = {"step": "target_analysis_mask", "params": {"class": "terrain"}}
    steps += [
        target,
        {"step": "reference_nodata_erode", "params": {"px": p.reference_nodata_erode_px}},
    ]
    if profile.pyramid is not None:  # EPIC-047: coarse to fine, every parameter named
        steps.append({"step": "pyramid", "params": asdict(profile.pyramid)})
    return {
        "runner_id": CLASSIC_RUNNER_ID,
        "runner_version": CLASSIC_RUNNER_VERSION,
        "kind": "classic",
        "model": None,
        "device": {"kind": "cpu", "name": None},
        "precision": "fp32",
        "preprocessing": steps,
        "seed": seed,
        "libraries": dict(libraries),
    }
