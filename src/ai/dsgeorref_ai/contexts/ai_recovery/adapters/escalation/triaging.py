"""`ops reference-triage ... --modelpack FILE --pack-dir DIR [--modelpack ... --pack-dir ...]
--registry FILE [--threads N]` (EPIC-112 Lote 2, ADR-074 D3): the national triage with the AI
matchers.

BC-009 only builds the matchers, with the same pack checks as `georef-escalate`; the triage is
BC-005 code (geo `reference_discovery/adapters/triage_matchers.py`), which runs them in the
order of its profile. The packs are paired with their folders by position. A pack that cannot
run here makes the triage unusable (exit 1): the profile declares every matcher it needs."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.triage_matchers import (
    matcher_triage_file,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_queries import Given

from ...domain import RunnerSettings
from .commands import UNUSABLE, try_matcher


def _refused(problem: str) -> tuple[dict[str, Any], int]:
    return {"ok": False, "problems": [problem]}, UNUSABLE


def ai_triage_file(
    path: Path, options: Mapping[str, Any], packs: Sequence[tuple[Path, Path]], registry: Path
) -> tuple[dict[str, Any], int]:
    """`options`: the ones of the triage, with keypoints and threads."""
    try:
        settings = RunnerSettings(options["keypoints"], options["threads"])
    except (ValueError, KeyError, TypeError) as error:
        return _refused(f"entrada inutilizável: {error}")
    matchers: dict[str, Given] = {}
    for manifest, folder in packs:
        loaded, why = try_matcher((manifest, folder, registry), settings)
        if loaded is None:
            return _refused(f"o casador de {manifest.name} não roda aqui: {why}")
        use = loaded.use
        if use.matcher_id in matchers:
            return _refused(f"dois packs do casador {use.matcher_id}")
        pack = {"pack_id": use.pack_id, "pack_version": use.pack_version,
                "pack_sha256": use.pack_sha256}  # fmt: skip
        matchers[use.matcher_id] = Given(loaded.runner, pack)
    return matcher_triage_file(path, options, matchers)
