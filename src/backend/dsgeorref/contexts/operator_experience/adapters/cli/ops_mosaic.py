"""`dsgeorref ops relative-mosaic` (EPIC-098 Lote 1, ADR-073, REQ-MOS-001/003/006): the
relative mosaic of a set of photos, without georeference, with seams and provenance per tile
(geo relative_mosaic adapters/command.py). Exit 0 at least one mosaic, 3 none, 1 unusable.
`ops relative-mosaic-render` (Lote 2, REQ-MOS-004/005, RMQ-003, RMR-004): a materialization of
the canonical mosaic, on demand, out of core, resumable, or the leave-one-out reference of a
photo (adapters/render_command.py). Exit 0 complete, 3 partial, 1 unusable."""

from pathlib import Path
from typing import Any

MOSAIC = "dsgeorref_geo.contexts.relative_mosaic.adapters.command"
RENDER = "dsgeorref_geo.contexts.relative_mosaic.adapters.render_command"
MOSAIC_MODULES = {"relative-mosaic": MOSAIC, "relative-mosaic-render": RENDER}
MOSAIC_CALLS: dict[str, Any] = {
    "relative-mosaic": lambda mod, a: mod.relative_mosaic_file(
        [Path(p) for p in a.photos],
        {"profile": a.profile, "out": a.out, "dense": a.dense, "quota_gb": a.quota_gb},
    ),
    "relative-mosaic-render": lambda mod, a: mod.render_file(  # EPIC-098 Lote 2
        Path(a.mosaic),
        {
            "out": a.out,
            "component": a.component,
            "tiles": a.tiles,
            "without": a.without,
            "resume": a.resume,
            "dense": a.dense,
            "quota_gb": a.quota_gb,
        },
    ),
}


def mosaic_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "relative-mosaic":
        leaf.add_argument("photos", nargs="+", help=m("arg.mosaic_photos"))
        leaf.add_argument("--profile", required=True, help=m("arg.mosaic_profile"))
    else:
        leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
        leaf.add_argument("--component", help=m("arg.mosaic_component"))
        leaf.add_argument("--tiles", nargs="+", help=m("arg.mosaic_tiles"))
        leaf.add_argument("--without", help=m("arg.mosaic_without"))
        leaf.add_argument("--resume", action="store_true", help=m("arg.mosaic_resume"))
    leaf.add_argument("--out", required=True, help=m("arg.mosaic_out"))
    leaf.add_argument("--dense", action="store_true", help=m("arg.mosaic_dense"))
    leaf.add_argument("--quota-gb", type=float, default=50.0, help=m("arg.mosaic_quota"))
