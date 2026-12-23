"""`dsgeorref ops relative-mosaic` (EPIC-098 Lote 1, ADR-073, REQ-MOS-001/003/006): the
relative mosaic of a set of photos, without georeference, with seams and provenance per tile
(geo relative_mosaic adapters/command.py). Exit 0 at least one mosaic, 3 none, 1 unusable.
`ops relative-mosaic-render` (Lote 2, REQ-MOS-004/005, RMQ-003, RMR-004): a materialization of
the canonical mosaic, on demand, out of core, resumable, or the leave-one-out reference of a
photo (adapters/render_command.py). Exit 0 complete, 3 partial, 1 unusable.
`ops reference-triage` (Lote 3, ADR-073 D5): where a relative mosaic probably
falls in Brazil, by MI 1:100,000 sheet, coarse then fine national mosaic (geo
reference_discovery adapters/triage_command.py); with --modelpack, by the AI matchers of the
profile (EPIC-112 Lote 2). Exit 0 candidates, 3 none or incomplete, 1 unusable.
`ops neighbour-check` (EPIC-112 Lote 3, ADR-074): do the delivered photos agree where they
overlap, and which attempt counts when one does not (geo relative_mosaic
adapters/neighbour_command.py). Exit 0 all agree, 3 some do not, 1 unusable.
`ops relative-mosaic-place` (EPIC-112 Lote 3): the position of each photo from the sheet the
triage found (adapters/placing_command.py). Exit 0 written, 3 no clear sheet, 1 unusable."""

from importlib import import_module
from pathlib import Path
from typing import Any

MOSAIC = "dsgeorref_geo.contexts.relative_mosaic.adapters.command"
RENDER = "dsgeorref_geo.contexts.relative_mosaic.adapters.render_command"
TRIAGE = "dsgeorref_geo.contexts.reference_discovery.adapters.triage_command"
TRIAGE_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.triaging"
NEIGHBOURS = "dsgeorref_geo.contexts.relative_mosaic.adapters.neighbour_command"
PLACE = "dsgeorref_geo.contexts.relative_mosaic.adapters.placing_command"
MOSAIC_MODULES = {
    "relative-mosaic-place": PLACE,
    "neighbour-check": NEIGHBOURS,
    "relative-mosaic": MOSAIC,
    "relative-mosaic-render": RENDER,
    "reference-triage": TRIAGE,
}


def _triage(module: Any, a: Any) -> Any:
    """The classic triage; with --modelpack, BC-009 builds the matchers of the profile."""
    names = ("gsd_m", "coarse", "fine", "profile", "out", "component", "sheets", "cache", "truth")
    options = {name: getattr(a, name) for name in names} | {"features": a.features}
    if not a.modelpack:
        return module.triage_file(Path(a.mosaic), options)
    if a.registry is None or len(a.pack_dir or ()) != len(a.modelpack):
        problem = "cada --modelpack exige um --pack-dir, na mesma ordem, e --registry"
        return {"ok": False, "problems": [problem]}, 1
    options |= {"keypoints": a.keypoints, "threads": a.threads}
    packs = [(Path(m), Path(d)) for m, d in zip(a.modelpack, a.pack_dir, strict=True)]
    return import_module(TRIAGE_AI).ai_triage_file(Path(a.mosaic), options, packs, Path(a.registry))


MOSAIC_CALLS: dict[str, Any] = {
    "relative-mosaic-place": lambda mod, a: mod.place_file(  # EPIC-112 Lote 3
        Path(a.triage),
        {"mosaic": a.mosaic, "out": a.out, "candidate": a.candidate, "min_lead": a.min_lead},
    ),
    "neighbour-check": lambda mod, a: mod.neighbour_file(  # EPIC-112 Lote 3
        a.attempt,
        {"profile": a.profile, "out": a.out, "request": a.request, "next": a.next},
    ),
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
    "reference-triage": lambda mod, a: _triage(mod, a),  # EPIC-098 Lote 3, EPIC-112 Lote 2
}


def _triage_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--component", help=m("arg.mosaic_component"))
    leaf.add_argument("--gsd-m", type=float, required=True, help=m("arg.triage_gsd"))
    leaf.add_argument("--coarse", required=True, help=m("arg.triage_coarse"))
    leaf.add_argument("--fine", help=m("arg.triage_fine"))
    leaf.add_argument("--profile", required=True, help=m("arg.triage_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.triage_out"))
    leaf.add_argument("--sheets", help=m("arg.triage_sheets"))
    leaf.add_argument("--cache", help=m("arg.triage_cache"))
    leaf.add_argument("--features", help=m("arg.triage_features"))
    leaf.add_argument("--truth", nargs="+", help=m("arg.triage_truth"))
    leaf.add_argument("--modelpack", action="append", help=m("arg.triage_modelpack"))
    leaf.add_argument("--pack-dir", action="append", help=m("arg.triage_pack_dir"))
    leaf.add_argument("--registry", help=m("arg.matcher_registry"))
    leaf.add_argument("--keypoints", type=int, default=4096, help=m("arg.max_keypoints"))
    leaf.add_argument("--threads", type=int, default=1, help=m("arg.runner_threads"))


def _neighbour_arguments(leaf: Any, m: Any) -> None:
    names = ("NOME", "MANIFESTO", "VEREDITOS", "ENTREGA")
    help_ = m("arg.neighbour_attempt")
    leaf.add_argument(
        "--attempt", nargs=4, action="append", required=True, metavar=names, help=help_
    )
    leaf.add_argument("--profile", required=True, help=m("arg.neighbour_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.neighbour_out"))
    leaf.add_argument("--request", help=m("arg.neighbour_request"))
    leaf.add_argument("--next", help=m("arg.neighbour_next"))


def mosaic_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "relative-mosaic-place":
        leaf.add_argument("triage", help=m("arg.place_triage"))
        leaf.add_argument("--mosaic", required=True, help=m("arg.mosaic_document"))
        leaf.add_argument("--out", required=True, help=m("arg.place_out"))
        leaf.add_argument("--candidate", help=m("arg.place_candidate"))
        leaf.add_argument("--min-lead", type=float, default=3.0, help=m("arg.place_min_lead"))
        return
    if action == "neighbour-check":
        _neighbour_arguments(leaf, m)
        return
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
