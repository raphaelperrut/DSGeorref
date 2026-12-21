"""`dsgeorref ops relative-mosaic` (EPIC-098 Lote 1, ADR-073, REQ-MOS-001/003/006): the
relative mosaic of a set of photos, without georeference, with seams and provenance per tile
(geo relative_mosaic adapters/command.py). Exit 0 at least one mosaic, 3 none, 1 unusable.
`ops relative-mosaic-render` (Lote 2, REQ-MOS-004/005, RMQ-003, RMR-004): a materialization of
the canonical mosaic, on demand, out of core, resumable, or the leave-one-out reference of a
photo (adapters/render_command.py). Exit 0 complete, 3 partial, 1 unusable.
`ops reference-triage` (Lote 3, ADR-073 D5): where a relative mosaic probably
falls in Brazil, by MI 1:100,000 sheet, coarse then fine national mosaic (geo
reference_discovery adapters/triage_command.py). Exit 0 candidates, 3 none, 1 unusable."""

from pathlib import Path
from typing import Any

MOSAIC = "dsgeorref_geo.contexts.relative_mosaic.adapters.command"
RENDER = "dsgeorref_geo.contexts.relative_mosaic.adapters.render_command"
TRIAGE = "dsgeorref_geo.contexts.reference_discovery.adapters.triage_command"
MOSAIC_MODULES = {
    "relative-mosaic": MOSAIC,
    "relative-mosaic-render": RENDER,
    "reference-triage": TRIAGE,
}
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
    "reference-triage": lambda mod, a: mod.triage_file(  # EPIC-098 Lote 3
        Path(a.mosaic),
        {
            "gsd_m": a.gsd_m,
            "coarse": a.coarse,
            "fine": a.fine,
            "profile": a.profile,
            "out": a.out,
            "component": a.component,
            "sheets": a.sheets,
            "cache": a.cache,
            "truth": a.truth,
        },
    ),
}


def _triage_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--component", help=m("arg.mosaic_component"))
    leaf.add_argument("--gsd-m", type=float, required=True, help=m("arg.triage_gsd"))
    leaf.add_argument("--coarse", required=True, help=m("arg.triage_coarse"))
    leaf.add_argument("--fine", required=True, help=m("arg.triage_fine"))
    leaf.add_argument("--profile", required=True, help=m("arg.triage_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.triage_out"))
    leaf.add_argument("--sheets", help=m("arg.triage_sheets"))
    leaf.add_argument("--cache", help=m("arg.triage_cache"))
    leaf.add_argument("--truth", nargs="+", help=m("arg.triage_truth"))


def mosaic_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "reference-triage":
        _triage_arguments(leaf, m)
        return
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
