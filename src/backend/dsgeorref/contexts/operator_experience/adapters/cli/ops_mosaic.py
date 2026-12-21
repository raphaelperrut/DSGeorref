"""`dsgeorref ops relative-mosaic` (EPIC-098 Lote 1, ADR-073, REQ-MOS-001/003/006): the
relative mosaic of a set of photos, without georeference, with seams and provenance per tile
(geo relative_mosaic adapters/command.py). Exit 0 at least one mosaic, 3 none, 1 unusable."""

from pathlib import Path
from typing import Any

MOSAIC = "dsgeorref_geo.contexts.relative_mosaic.adapters.command"
MOSAIC_MODULES = {"relative-mosaic": MOSAIC}
MOSAIC_CALLS: dict[str, Any] = {
    "relative-mosaic": lambda mod, a: mod.relative_mosaic_file(
        [Path(p) for p in a.photos], {"profile": a.profile, "out": a.out, "dense": a.dense}
    ),
}


def mosaic_arguments(leaf: Any, action: str, m: Any) -> None:
    leaf.add_argument("photos", nargs="+", help=m("arg.mosaic_photos"))
    leaf.add_argument("--profile", required=True, help=m("arg.mosaic_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.mosaic_out"))
    leaf.add_argument("--dense", action="store_true", help=m("arg.mosaic_dense"))
