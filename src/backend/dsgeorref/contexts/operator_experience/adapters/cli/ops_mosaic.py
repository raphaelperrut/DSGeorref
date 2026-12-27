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
`ops neighbour-confirm` (EPIC-101, ADR-075 D16): more photos for a delivery that is done, the
ones that agree with it (adapters/confirming_command.py). Exit 0 some, 3 none, 1 unusable.
`ops relative-mosaic-place` (EPIC-112 Lote 3): the position of each photo from the sheet the
triage found (adapters/placing_command.py). Exit 0 written, 3 no clear sheet, 1 unusable.
`ops relative-mosaic-verify`, `relative-mosaic-groups` and `relative-mosaic-locate` (EPIC-101,
ADR-075): the verdict on the mosaics, a large one in groups, and where the lot falls.
`ops relative-mosaic-anchors` and `relative-mosaic-adjust` (EPIC-099, ADR-076): the anchors of
what is delivered, and the mosaic adjusted to them, to say where to look again."""

from importlib import import_module
from pathlib import Path
from typing import Any

MOSAIC = "dsgeorref_geo.contexts.relative_mosaic.adapters.command"
RENDER = "dsgeorref_geo.contexts.relative_mosaic.adapters.render_command"
TRIAGE = "dsgeorref_geo.contexts.reference_discovery.adapters.triage_command"
TRIAGE_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.triaging"
NEIGHBOURS = "dsgeorref_geo.contexts.relative_mosaic.adapters.neighbour_command"
CONFIRM = "dsgeorref_geo.contexts.relative_mosaic.adapters.confirming_command"
PLACE = "dsgeorref_geo.contexts.relative_mosaic.adapters.placing_command"
VERIFY = "dsgeorref_geo.contexts.relative_mosaic.adapters.verifying_command"
GROUPS = "dsgeorref_geo.contexts.relative_mosaic.adapters.grouping_command"
LOCATE = "dsgeorref_geo.contexts.relative_mosaic.adapters.locating_command"
ANCHORS = "dsgeorref_geo.contexts.relative_mosaic.adapters.anchors_command"
ADJUST = "dsgeorref_geo.contexts.relative_mosaic.adapters.anchoring_command"
READ = "dsgeorref_ai.contexts.ai_recovery.adapters.reading.command"
NOTES = "dsgeorref_geo.contexts.relative_mosaic.adapters.noting_command"
NAMES = "dsgeorref_geo.contexts.reference_discovery.adapters.place_names"
EDIT = "dsgeorref_geo.contexts.relative_mosaic.adapters.editing_command"
PLAN = "dsgeorref_geo.contexts.relative_mosaic.adapters.sufficing_command"
MOSAIC_MODULES = {
    "relative-mosaic-anchor-plan": PLAN,
    "relative-mosaic-anchor-edit": EDIT,
    "relative-mosaic-read": READ,
    "relative-mosaic-notes": NOTES,
    "relative-mosaic-names": NAMES,
    "relative-mosaic-anchors": ANCHORS,
    "relative-mosaic-adjust": ADJUST,
    "relative-mosaic-verify": VERIFY,
    "relative-mosaic-groups": GROUPS,
    "relative-mosaic-locate": LOCATE,
    "relative-mosaic-place": PLACE,
    "neighbour-check": NEIGHBOURS,
    "neighbour-confirm": CONFIRM,
    "relative-mosaic": MOSAIC,
    "relative-mosaic-render": RENDER,
    "reference-triage": TRIAGE,
}


def _triage(module: Any, a: Any) -> Any:
    """The classic triage; with --modelpack, BC-009 builds the matchers of the profile."""
    names = ("gsd_m", "coarse", "fine", "profile", "out", "component", "sheets", "cache", "truth")
    options = {name: getattr(a, name) for name in names} | {"features": a.features}
    if not a.modelpack:
        if a.near or a.around:
            return {"ok": False, "problems": ["--near só com os casadores de IA (--modelpack)"]}, 1
        return module.triage_file(Path(a.mosaic), options)
    if a.registry is None or len(a.pack_dir or ()) != len(a.modelpack):
        problem = "cada --modelpack exige um --pack-dir, na mesma ordem, e --registry"
        return {"ok": False, "problems": [problem]}, 1
    options |= {"near": a.near, "near_top": a.near_top, "near_ring": a.near_ring,
                "around": a.around,
                "turn": a.turn}  # fmt: skip
    options |= {"keypoints": a.keypoints, "threads": a.threads}
    packs = [(Path(m), Path(d)) for m, d in zip(a.modelpack, a.pack_dir, strict=True)]
    return import_module(TRIAGE_AI).ai_triage_file(Path(a.mosaic), options, packs, Path(a.registry))


EDIT_OPTIONS = (
    *("previous", "adjusted", "profile", "points", "remove"),
    *("preview", "accept", "out", "adjusted_out"),
)
PLAN_OPTIONS = ("anchors", "profile", "sufficiency", "out", "gsd_m")
READ_OPTIONS = ("adjusted", "modelpack", "pack_dir", "registry", "out", "threads")
NOTES_OPTIONS = ("adjusted", "notes", "profile", "out", "names")
ANCHOR_OPTIONS = ("profile", "out", "delivery", "check", "operator", "previous", "crs")
MOSAIC_CALLS: dict[str, Any] = {
    "relative-mosaic-anchor-edit": lambda mod, a: mod.anchor_edit_file(
        Path(a.mosaic), {name: getattr(a, name) for name in EDIT_OPTIONS}
    ),
    "relative-mosaic-anchor-plan": lambda mod, a: mod.anchor_plan_file(  # EPIC-100
        Path(a.mosaic), {name: getattr(a, name) for name in PLAN_OPTIONS}
    ),
    "relative-mosaic-read": lambda mod, a: mod.read_file(  # EPIC-099 Lote 4
        Path(a.mosaic), {name: getattr(a, name) for name in READ_OPTIONS}
    ),
    "relative-mosaic-notes": lambda mod, a: mod.notes_file(
        Path(a.mosaic), {name: getattr(a, name) for name in NOTES_OPTIONS}
    ),
    "relative-mosaic-names": lambda mod, a: mod.names_file(
        Path(a.positions), {"notes": a.notes, "policy": a.policy, "out": a.out}
    ),
    "relative-mosaic-anchors": lambda mod, a: mod.anchors_file(  # EPIC-099
        Path(a.mosaic), {name: getattr(a, name) for name in ANCHOR_OPTIONS}
    ),
    "relative-mosaic-adjust": lambda mod, a: mod.adjust_file(
        Path(a.mosaic), {"anchors": a.anchors, "profile": a.profile, "out": a.out}
    ),
    "relative-mosaic-verify": lambda mod, a: mod.verify_file(  # EPIC-101
        Path(a.mosaic), {"profile": a.profile, "out": a.out, "gsd_m": a.gsd_m}
    ),
    "relative-mosaic-groups": lambda mod, a: mod.groups_file(
        Path(a.mosaic), {"profile": a.profile, "out": a.out, "quota_gb": a.quota_gb}
    ),
    "relative-mosaic-locate": lambda mod, a: mod.locate_file(
        Path(a.groups),
        {
            "verdict": a.verdict,
            "searches": a.searches,
            "profile": a.profile,
            "out": a.out,
            "candidate": a.candidate,
        },
    ),
    "relative-mosaic-place": lambda mod, a: mod.place_file(  # EPIC-112 Lote 3
        Path(a.triage),
        {"mosaic": a.mosaic, "out": a.out, "candidate": a.candidate, "min_lead": a.min_lead},
    ),
    "neighbour-check": lambda mod, a: mod.neighbour_file(  # EPIC-112 Lote 3
        a.attempt,
        {"profile": a.profile, "out": a.out, "request": a.request, "next": a.next},
    ),
    "neighbour-confirm": lambda mod, a: mod.confirm_file(  # EPIC-101
        a.attempt, {"check": a.check, "final": a.final, "profile": a.profile, "out": a.out}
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
    leaf.add_argument("--near", help=m("arg.triage_near"))
    leaf.add_argument("--around", action="append", help=m("arg.triage_around"))
    leaf.add_argument("--near-top", type=int, default=3, help=m("arg.triage_near_top"))
    leaf.add_argument("--near-ring", type=int, default=3, help=m("arg.triage_near_ring"))
    leaf.add_argument("--turn", type=float, help=m("arg.triage_turn"))


def _group_arguments(leaf: Any, action: str, m: Any) -> None:
    """The three commands of EPIC-101."""
    if action == "relative-mosaic-locate":
        leaf.add_argument("groups", help=m("arg.locate_groups"))
        leaf.add_argument("--verdict", required=True, help=m("arg.locate_verdict"))
        leaf.add_argument("--searches", required=True, help=m("arg.locate_searches"))
        leaf.add_argument("--profile", required=True, help=m("arg.locate_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.locate_out"))
        leaf.add_argument("--candidate", action="append", help=m("arg.locate_candidate"))
        return
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    if action == "relative-mosaic-verify":
        leaf.add_argument("--profile", required=True, help=m("arg.verify_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.verify_out"))
        leaf.add_argument("--gsd-m", type=float, help=m("arg.verify_gsd"))
        return
    leaf.add_argument("--profile", required=True, help=m("arg.mosaic_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.groups_out"))
    leaf.add_argument("--quota-gb", type=float, default=50.0, help=m("arg.mosaic_quota"))


def _neighbour_arguments(leaf: Any, action: str, m: Any) -> None:
    names = ("NOME", "MANIFESTO", "VEREDITOS", "ENTREGA")
    help_ = m("arg.neighbour_attempt")
    leaf.add_argument(
        "--attempt", nargs=4, action="append", required=True, metavar=names, help=help_
    )
    leaf.add_argument("--profile", required=True, help=m("arg.neighbour_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.neighbour_out"))
    if action == "neighbour-confirm":
        leaf.add_argument("--check", required=True, help=m("arg.neighbour_check"))
        leaf.add_argument("--final", required=True, help=m("arg.neighbour_final"))
        return
    leaf.add_argument("--request", help=m("arg.neighbour_request"))
    leaf.add_argument("--next", help=m("arg.neighbour_next"))


def _anchor_arguments(leaf: Any, action: str, m: Any) -> None:
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--profile", required=True, help=m("arg.anchor_profile"))
    if action == "relative-mosaic-adjust":
        leaf.add_argument("--anchors", required=True, help=m("arg.anchor_set"))
        leaf.add_argument("--out", required=True, help=m("arg.adjust_out"))
        return
    leaf.add_argument("--out", required=True, help=m("arg.anchor_out"))
    for name in ("delivery", "check", "operator"):
        leaf.add_argument(f"--{name}", action="append", help=m(f"arg.anchor_{name}"))
    leaf.add_argument("--previous", help=m("arg.anchor_previous"))
    leaf.add_argument("--crs", help=m("arg.anchor_crs"))


def _note_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "relative-mosaic-names":
        leaf.add_argument("positions", help=m("arg.names_positions"))
        leaf.add_argument("--notes", required=True, help=m("arg.notes_folder"))
        leaf.add_argument("--policy", required=True, help=m("arg.names_policy"))
        leaf.add_argument("--out", required=True, help=m("arg.names_out"))
        return
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--adjusted", required=True, help=m("arg.lota_adjusted"))
    if action == "relative-mosaic-read":
        leaf.add_argument("--modelpack", required=True, help=m("arg.read_pack"))
        leaf.add_argument("--pack-dir", required=True, help=m("arg.modelpack_dir"))
        leaf.add_argument("--registry", required=True, help=m("arg.read_registry"))
        leaf.add_argument("--out", required=True, help=m("arg.notes_folder"))
        leaf.add_argument("--threads", type=int, default=1, help=m("arg.runner_threads"))
        return
    leaf.add_argument("--notes", required=True, help=m("arg.notes_folder"))
    leaf.add_argument("--profile", required=True, help=m("arg.notes_profile"))
    leaf.add_argument("--names", help=m("arg.names_file"))
    leaf.add_argument("--out", required=True, help=m("arg.notes_out"))


def _edit_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--previous", required=True, help=m("arg.anchor_set"))
    leaf.add_argument("--adjusted", required=True, help=m("arg.edit_adjusted"))
    leaf.add_argument("--profile", required=True, help=m("arg.anchor_profile"))
    leaf.add_argument("--points", help=m("arg.edit_points"))
    leaf.add_argument("--remove", action="append", help=m("arg.edit_remove"))
    step = leaf.add_mutually_exclusive_group(required=True)
    step.add_argument("--preview", help=m("arg.edit_preview"))
    step.add_argument("--accept", help=m("arg.edit_accept"))
    leaf.add_argument("--out", help=m("arg.anchor_out"))
    leaf.add_argument("--adjusted-out", help=m("arg.adjust_out"))


def _plan_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("mosaic", help=m("arg.mosaic_document"))
    leaf.add_argument("--anchors", required=True, help=m("arg.anchor_set"))
    leaf.add_argument("--profile", required=True, help=m("arg.anchor_profile"))
    leaf.add_argument("--sufficiency", required=True, help=m("arg.plan_sufficiency"))
    leaf.add_argument("--out", required=True, help=m("arg.anchor_plan_out"))
    leaf.add_argument("--gsd-m", type=float, help=m("arg.plan_gsd"))


NOTE_ACTIONS = ("relative-mosaic-read", "relative-mosaic-notes", "relative-mosaic-names")


def mosaic_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "relative-mosaic-anchor-plan":
        _plan_arguments(leaf, m)
        return
    if action == "relative-mosaic-anchor-edit":
        _edit_arguments(leaf, m)
        return
    if action in NOTE_ACTIONS:
        _note_arguments(leaf, action, m)
        return
    if action in ("relative-mosaic-anchors", "relative-mosaic-adjust"):
        _anchor_arguments(leaf, action, m)
        return
    if action == "relative-mosaic-place":
        leaf.add_argument("triage", help=m("arg.place_triage"))
        leaf.add_argument("--mosaic", required=True, help=m("arg.mosaic_document"))
        leaf.add_argument("--out", required=True, help=m("arg.place_out"))
        leaf.add_argument("--candidate", help=m("arg.place_candidate"))
        leaf.add_argument("--min-lead", type=float, default=3.0, help=m("arg.place_min_lead"))
        return
    if action in ("relative-mosaic-verify", "relative-mosaic-groups", "relative-mosaic-locate"):
        _group_arguments(leaf, action, m)
        return
    if action.startswith("neighbour-"):
        _neighbour_arguments(leaf, action, m)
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
