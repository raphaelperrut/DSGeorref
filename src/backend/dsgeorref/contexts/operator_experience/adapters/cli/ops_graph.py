"""The reference graph commands of `dsgeorref ops` (BC-005, EPIC-053, ADR-063):
`reference-graph` (Lote 2) builds the verified reference graph of a run already verified,
trying the photos the SGV did not accept against the accepted ones that overlap them. With
--modelpack the attempts use the AI matcher (built by BC-009), as the run did."""

from importlib import import_module
from pathlib import Path
from typing import Any

BOOTSTRAP = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.bootstrapping"
BOOTSTRAP_AI = "dsgeorref_ai.contexts.ai_recovery.adapters.escalation.graphing"


def _path(value: str | None) -> Path | None:
    return None if value is None else Path(value)


def _graph(mod: Any, a: Any) -> Any:
    folders = (Path(a.candidates), Path(a.verdicts))
    profiles = (Path(a.profile), Path(a.sgv_profile), Path(a.output_profile))
    options = {"root": _path(a.root), "env": a.env, "masks": _path(a.masks)}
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


GRAPH_CALLS: dict[str, Any] = {"reference-graph": _graph}
GRAPH_MODULES = {"reference-graph": BOOTSTRAP}


def graph_arguments(leaf: Any, action: str, m: Any) -> None:
    """reference-graph (EPIC-053 Lote 2)."""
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
