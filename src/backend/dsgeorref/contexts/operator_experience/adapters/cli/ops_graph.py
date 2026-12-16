"""The reference graph commands of `dsgeorref ops` (BC-005, EPIC-053, ADR-063):
`reference-graph` (Lote 2) builds the verified reference graph of a run already verified,
trying the photos the SGV did not accept against the accepted ones that overlap them; with
--approve, reviewable photos a person approves are references too, and --previous with
--component tries one component again (Lote 3); --components, --max-depth and the attempt
budgets drive its neighbour search (EPIC-055 Lote 2), --mosaic and --widen too (Lote 3),
--project the references' product and the attempts' camera (Lote 4).
`reference-graph-check` (Lote 3) says what changed since a graph and what that invalidates.
`provisional-components` (EPIC-054 Lote 2) groups the photos that are probably neighbours,
from clues, never proof. With --modelpack the attempts use the AI matcher (built by BC-009),
as the run did."""

from importlib import import_module
from pathlib import Path
from typing import Any

BOOTSTRAP = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.bootstrapping"
MAINTENANCE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_maintenance"
SENSITIVITY = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.graph_sensitivity"
PROVISIONAL = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.provisioning"
PREVIEW = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.provisional_preview"
EVALUATE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.provisional_evaluating"
BOOTSTRAP_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.graphing"


def _path(value: str | None) -> Path | None:
    return None if value is None else Path(value)


def _graph(mod: Any, a: Any) -> Any:
    folders = (Path(a.candidates), Path(a.verdicts))
    profiles = (Path(a.profile), Path(a.sgv_profile), Path(a.output_profile))
    options = {"root": _path(a.root), "env": a.env, "masks": _path(a.masks)}
    options |= {"approve": a.approve or (), "by": a.by, "reason": a.reason}
    options |= {"previous": _path(a.previous), "component": a.component}
    options |= {"components": _path(a.components), "max_depth": a.max_depth}
    options |= {"attempts_per_photo": a.attempts_per_photo, "attempts_total": a.attempts_total}
    options |= {"mosaic": a.mosaic, "widen": a.widen}  # EPIC-055 Lote 3
    options |= {"photos": a.photos or ()}  # EPIC-057 Lote 3
    options |= {"project": _path(a.project)}  # EPIC-055 Lote 4
    if a.modelpack is None:
        return mod.reference_graph_file(Path(a.manifest), folders, profiles, Path(a.out), options)
    if a.pack_dir is None or a.registry is None:
        return {"ok": False, "problems": ["--modelpack exige --pack-dir e --registry"]}, 1
    options |= {"keypoints": a.keypoints, "threads": a.threads}
    pack = (Path(a.modelpack), Path(a.pack_dir), Path(a.registry))
    ai = import_module(BOOTSTRAP_AI)
    return ai.ai_reference_graph_file(
        Path(a.manifest), folders, profiles, Path(a.out), pack, options
    )


def _provisional(mod: Any, a: Any) -> Any:
    options = {"run": _path(a.run), "metadata": _path(a.metadata), "root": _path(a.root)}
    return mod.provisional_components_file(
        Path(a.manifest), Path(a.profile), Path(a.out), options | {"env": a.env}
    )


GRAPH_CALLS: dict[str, Any] = {
    "reference-graph": _graph,
    "reference-graph-check": lambda mod, a: mod.check_file(
        Path(a.graph), (Path(a.candidates), Path(a.verdicts)), _path(a.out)
    ),
    "reference-graph-sensitivity": lambda mod, a: mod.sensitivity_file(  # EPIC-056 Lote 3
        Path(a.graph), (Path(a.candidates), Path(a.verdicts)), Path(a.profile), _path(a.out)
    ),
    "provisional-components": _provisional,
    "provisional-components-preview": lambda mod, a: mod.preview_file(
        Path(a.components),
        Path(a.manifest),
        Path(a.out),
        {"run": _path(a.run), "root": _path(a.root), "env": a.env},
    ),
    "provisional-components-evaluate": lambda mod, a: mod.evaluate_file(
        Path(a.components),
        Path(a.manifest),
        {"root": _path(a.root), "env": a.env, "min_overlap": a.min_overlap},
    ),
    "provisional-components-correct": lambda mod, a: mod.correct_file(
        Path(a.components), Path(a.correct), Path(a.out)
    ),
}
GRAPH_MODULES = {"reference-graph": BOOTSTRAP, "reference-graph-check": MAINTENANCE}
GRAPH_MODULES["reference-graph-sensitivity"] = SENSITIVITY
GRAPH_MODULES["provisional-components"] = PROVISIONAL  # EPIC-054
GRAPH_MODULES["provisional-components-preview"] = PREVIEW
GRAPH_MODULES["provisional-components-correct"] = PREVIEW
GRAPH_MODULES["provisional-components-evaluate"] = EVALUATE


def _graph_reading(leaf: Any, action: str, m: Any) -> None:
    """reference-graph-check (EPIC-053 Lote 3) and reference-graph-sensitivity (EPIC-056
    Lote 3): a graph read with the candidates and verdicts as they are now."""
    leaf.add_argument("graph", help=m("arg.graph_dir"))
    leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
    leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
    if action.endswith("-sensitivity"):
        leaf.add_argument("--profile", required=True, help=m("arg.graph_sensitivity_profile"))
        leaf.add_argument("--out", help=m("arg.graph_sensitivity_out"))
        return
    leaf.add_argument("--out", help=m("arg.graph_check_out"))


def graph_arguments(leaf: Any, action: str, m: Any) -> None:
    """reference-graph (EPIC-053 Lote 2; approvals and retries, Lote 3) and
    reference-graph-check (Lote 3); provisional-components (EPIC-054 Lote 2), its preview
    and correction (Lote 3)."""
    if action == "provisional-components-evaluate":  # EPIC-054 Lote 4
        leaf.add_argument("components", help=m("arg.pc_components"))
        leaf.add_argument("--manifest", required=True, help=m("arg.corpus_manifest"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        leaf.add_argument("--min-overlap", type=float, default=0.2, help=m("arg.pc_overlap"))
        return
    if action in ("provisional-components-preview", "provisional-components-correct"):
        leaf.add_argument("components", help=m("arg.pc_components"))
        leaf.add_argument("--out", required=True, help=m("arg.pc_new_out"))
        if action.endswith("-correct"):
            leaf.add_argument("--correct", required=True, help=m("arg.pc_correct"))
            return
        leaf.add_argument("--manifest", required=True, help=m("arg.corpus_manifest"))
        leaf.add_argument("--run", help=m("arg.pc_run"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        return
    if action == "provisional-components":
        leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
        leaf.add_argument("--profile", required=True, help=m("arg.pc_profile"))
        leaf.add_argument("--out", required=True, help=m("arg.pc_out"))
        leaf.add_argument("--run", help=m("arg.pc_run"))
        leaf.add_argument("--metadata", help=m("arg.pc_metadata"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        return
    if action in ("reference-graph-check", "reference-graph-sensitivity"):
        _graph_reading(leaf, action, m)
        return
    leaf.add_argument("manifest", help=m("arg.corpus_manifest"))
    leaf.add_argument("--candidates", required=True, help=m("arg.georef_candidates"))
    leaf.add_argument("--verdicts", required=True, help=m("arg.sgv_verdicts"))
    leaf.add_argument("--profile", required=True, help=m("arg.graph_profile"))
    leaf.add_argument("--sgv-profile", required=True, help=m("arg.sgv_profile"))
    leaf.add_argument("--output-profile", required=True, help=m("arg.out_profile"))
    leaf.add_argument("--out", required=True, help=m("arg.graph_out"))
    leaf.add_argument("--root", help=m("arg.corpus_root"))
    leaf.add_argument("--masks", help=m("arg.graph_masks"))
    leaf.add_argument("--modelpack", help=m("arg.modelpack_manifest"))
    leaf.add_argument("--pack-dir", help=m("arg.modelpack_dir"))
    leaf.add_argument("--registry", help=m("arg.matcher_registry"))
    leaf.add_argument("--keypoints", type=int, default=4096, help=m("arg.max_keypoints"))
    leaf.add_argument("--threads", type=int, default=1, help=m("arg.runner_threads"))
    leaf.add_argument("--approve", action="append", help=m("arg.graph_approve"))
    leaf.add_argument("--by", help=m("arg.graph_by"))
    leaf.add_argument("--reason", help=m("arg.graph_reason"))
    leaf.add_argument("--previous", help=m("arg.graph_previous"))
    leaf.add_argument("--component", help=m("arg.graph_component"))
    leaf.add_argument("--photos", nargs="+", help=m("arg.graph_photos"))  # EPIC-057 Lote 3
    leaf.add_argument("--components", help=m("arg.graph_components"))  # EPIC-055 Lote 2
    leaf.add_argument("--max-depth", type=int, choices=(1, 2), help=m("arg.graph_max_depth"))
    leaf.add_argument("--attempts-per-photo", type=int, help=m("arg.graph_attempts_photo"))
    leaf.add_argument("--attempts-total", type=int, help=m("arg.graph_attempts_total"))
    leaf.add_argument("--mosaic", action="store_true", default=None, help=m("arg.graph_mosaic"))
    leaf.add_argument("--widen", action="store_true", help=m("arg.graph_widen"))
    leaf.add_argument("--project", help=m("arg.graph_project"))
