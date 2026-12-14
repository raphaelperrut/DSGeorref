"""`ops reference-graph ... --modelpack FILE --pack-dir DIR --registry FILE [--keypoints N]
[--threads N]` (EPIC-053 Lote 2, ADR-063): the reference graph of a run made with the AI
matcher, whose attempts must match with that same matcher.

BC-009 only builds the external run, as `georef-escalate` and the sweep do; the graph is
geo code (`corpus/bootstrapping.py`). A pack that cannot run here makes the command
unusable (exit 1): attempts with another matcher would not be the run's.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import bootstrapping, running

from ...domain import RunnerSettings
from .commands import UNUSABLE, Pack, try_matcher


def ai_reference_graph_file(
    manifest_path: Path,
    folders: tuple[Path, Path],
    profiles: tuple[Path, Path, Path],
    out: Path,
    pack: Pack,
    options: Mapping[str, Any],  # root, env, masks, keypoints, threads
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
    found = {**options, "external": external}
    return bootstrapping.reference_graph_file(manifest_path, folders, profiles, out, found)
