"""`dsgeorref ops reference-search` (EPIC-059 Lote 2, ADR-068, REQ-SRC-004): the reference
scenes of a lot, searched on their catalogues with a profile, under an egress policy;
`ops reference-prepare` (Lote 3, D7): the alternative scenes chosen made references by
their recipes, with the corpus manifest that matches the photos against them.

REQUEST --profile FILE --catalogues FILE --policy FILE --out DIR [--folder SOURCE=DIR ...]
[--search-id ID] [--audit FILE]. The search is geo code (reference_discovery
adapters/scene_search/command.py); exit 0 every photo with an area covered, 3 some not, 1
unusable input."""

from pathlib import Path
from typing import Any

SEARCH = "dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.command"
PREPARE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.alternative_references"
SCENE_MODULES = {"reference-search": SEARCH, "reference-prepare": PREPARE}
SCENE_CALLS: dict[str, Any] = {
    "reference-search": lambda mod, a: mod.reference_search_file(
        Path(a.request),
        {
            "profile": a.profile,
            "catalogues": a.catalogues,
            "policy": a.policy,
            "out": a.out,
            "folders": a.folder or [],
            "search_id": a.search_id,
            "audit": a.audit,
        },
    ),
    "reference-prepare": lambda mod, a: mod.prepare_file(
        Path(a.search),
        {
            "request": a.request,
            "profile": a.profile,
            "manifest": a.manifest,
            "recipes": a.recipes,
            "out": a.out,
            "root": None if a.root is None else Path(a.root),
            "scenes": a.scenes,
            "env": a.env,
        },
    ),
}


def scene_arguments(action: str, leaf: Any, m: Any) -> None:
    if action == "reference-prepare":
        leaf.add_argument("search", help=m("arg.scene_search_folder"))
        leaf.add_argument("--request", required=True, help=m("arg.scene_request"))
        leaf.add_argument("--profile", required=True, help=m("arg.scene_profile"))
        leaf.add_argument("--manifest", required=True, help=m("arg.corpus_manifest"))
        leaf.add_argument("--recipes", required=True, help=m("arg.scene_recipes"))
        leaf.add_argument("--out", required=True, help=m("arg.scene_prepare_out"))
        leaf.add_argument("--root", help=m("arg.corpus_root"))
        leaf.add_argument("--scenes", help=m("arg.scene_files"))
        return
    leaf.add_argument("request", help=m("arg.scene_request"))
    leaf.add_argument("--profile", required=True, help=m("arg.scene_profile"))
    leaf.add_argument("--catalogues", required=True, help=m("arg.scene_catalogues"))
    leaf.add_argument("--policy", required=True, help=m("arg.scene_policy"))
    leaf.add_argument("--out", required=True, help=m("arg.scene_out"))
    leaf.add_argument("--folder", action="append", help=m("arg.scene_folder"))
    leaf.add_argument("--search-id", help=m("arg.scene_search_id"))
    leaf.add_argument("--audit", help=m("arg.scene_audit"))
