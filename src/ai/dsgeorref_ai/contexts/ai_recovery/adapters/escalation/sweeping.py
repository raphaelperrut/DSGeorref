"""`ops georef-estimation-sweep ... --modelpack FILE --pack-dir DIR --registry FILE
[--keypoints N] [--threads N]` (EPIC-051 Lote 3, decision D4 of the Owner): the sweep of
the estimator over the AI matcher's correspondences.

BC-009 only builds the external run, exactly as `georef-escalate` does (the same pack
checks and runner settings); the sweep itself is BC-006/BC-007 code (geo
`corpus/sweeping.py`). Without `--modelpack` the CLI calls the geo sweep directly, with the
classic matcher. A pack that cannot run here makes the whole sweep unusable (exit 1): a
sweep with no AI is not what was asked for.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import running, sweeping

from ...domain import RunnerSettings
from .commands import UNUSABLE, Pack, try_matcher


def ai_sweep_file(
    manifest_path: Path,
    where: tuple[Path, Path],  # base matching profile, out
    pack: Pack,
    root: Path | None,
    env: Mapping[str, str],
    options: Mapping[str, Any],  # grid, pairs, search, masks, keypoints, threads
) -> tuple[dict[str, Any], int]:
    try:
        settings = RunnerSettings(options["keypoints"], options["threads"])
    except (ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    loaded, why = try_matcher(pack, settings)
    if loaded is None:
        return {"ok": False, "problems": [f"o casador de IA não roda aqui: {why}"]}, UNUSABLE
    external = running.ExternalRun(
        loaded.runner,
        loaded.use,
        loaded.license,
        {"max_keypoints": settings.max_keypoints, "threads": settings.threads},
    )
    profile, out = where
    return sweeping.sweep_file(manifest_path, profile, out, root, env, options, external)
