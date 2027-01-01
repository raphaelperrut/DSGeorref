"""`dsgeorref ops reference-search` (EPIC-059 Lote 2, ADR-068, REQ-SRC-004): the reference
scenes of a lot, searched on their catalogues with a profile, under an egress policy;
`ops reference-prepare` (Lote 3, D7): the alternative scenes chosen made references by
their recipes, with the corpus manifest that matches the photos against them (Lote 5a: with
`--download`, the missing files through the gateway); `ops reference-request` (Lote 5a):
the search request of the photos a lot left without a usable result; `ops reference-next`
and `ops reference-cascade` (Lote 6c, D16, D17): the cascade of sources, round by round;
`ops reference-plan` (Lote 6e, D18): what a round needs to download, how long, and asks;
under the acquisition policy, with the operator's consent (EPIC-060 Lote 2, ADR-069).

REQUEST --profile FILE --catalogues FILE --policy FILE --out DIR [--folder SOURCE=DIR ...]
[--search-id ID] [--audit FILE]. The search is geo code (reference_discovery
adapters/scene_search/command.py); exit 0 every photo with an area covered, 3 some not, 1
unusable input."""

import sys
from pathlib import Path
from typing import Any

SEARCH = "dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.command"
PREPARE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.alternative_references"
REQUEST = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.scene_request"
CASCADE = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.cascade"
PLAN = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.reference_plan"
ADOPT = "dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.adopting"
STOCK = "dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.stock"
SCENE_MODULES = {
    "reference-search": SEARCH,
    "reference-prepare": PREPARE,
    "reference-request": REQUEST,
    "reference-next": CASCADE,
    "reference-cascade": CASCADE,
    "reference-plan": PLAN,
    "scene-store-adopt": ADOPT,
    "scene-store-free": STOCK,
}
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
            "download": a.download,
            "catalogues": a.catalogues,
            "policy": a.policy,
            "audit": a.audit,
            "no_bridge": a.no_bridge,
            "bridge_profile": a.bridge_profile,
            "sgv_profile": a.sgv_profile,
            "plan": a.plan,
            "acquisition_policy": a.acquisition_policy,
        },
    ),
    "reference-request": lambda mod, a: mod.request_file(
        Path(a.lot),
        {
            "manifest": a.manifest,
            "out": a.out,
            "candidates": a.candidates,
            "epoch": a.epoch,
            "exclude_tried": a.exclude_tried or [],
            "uncertainty_m": a.uncertainty_m,
            "verdicts": a.verdicts or [],
        },
    ),
    "reference-next": lambda mod, a: mod.next_file(
        Path(a.request),
        {"search": a.search, "out": a.out, "manifest": a.manifest, "verdicts": a.verdicts},
    ),
    "reference-plan": lambda mod, a: mod.plan_file(
        Path(a.search),
        {
            "request": a.request,
            "recipes": a.recipes,
            "catalogues": a.catalogues,
            "profile": a.profile,
            "out": a.out,
            "scenes": a.scenes,
            "speed_mb_s": a.speed_mb_s,
            "acquisition_policy": a.acquisition_policy,
            "by": a.by,
        },
        _ask if sys.stdin.isatty() and not a.no_ask else mod.no_terminal,
    ),
    "scene-store-adopt": lambda mod, a: mod.adopt_file(  # EPIC-061
        Path(a.store), [Path(p) for p in a.lots], Path(a.catalogues)
    ),
    "scene-store-free": lambda mod, a: mod.free_file(
        Path(a.store), a.bytes, None if a.disk is None else Path(a.disk)
    ),
    "reference-cascade": lambda mod, a: mod.cascade_file(
        Path(a.request), a.round or [], {"out": a.out}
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
        leaf.add_argument("--download", action="store_true", help=m("arg.scene_download"))
        leaf.add_argument("--catalogues", help=m("arg.scene_catalogues"))
        leaf.add_argument("--policy", help=m("arg.scene_policy"))
        leaf.add_argument("--audit", help=m("arg.scene_audit"))
        leaf.add_argument("--bridge-profile", help=m("arg.scene_bridge_profile"))
        leaf.add_argument("--sgv-profile", help=m("arg.scene_bridge_sgv"))
        leaf.add_argument("--no-bridge", action="store_true", help=m("arg.scene_no_bridge"))
        leaf.add_argument("--plan", help=m("arg.scene_plan"))
        leaf.add_argument("--acquisition-policy", help=m("arg.acquisition_policy"))
        return
    if action == "reference-request":
        leaf.add_argument("lot", help=m("arg.scene_lot"))
        leaf.add_argument("--manifest", required=True, help=m("arg.corpus_manifest"))
        leaf.add_argument("--out", required=True, help=m("arg.scene_request_out"))
        leaf.add_argument("--candidates", help=m("arg.scene_candidates"))
        leaf.add_argument("--epoch", nargs=2, type=int, help=m("arg.scene_epoch"))
        leaf.add_argument("--exclude-tried", action="append", help=m("arg.scene_tried"))
        leaf.add_argument("--uncertainty-m", type=float, help=m("arg.scene_uncertainty"))
        leaf.add_argument("--verdicts", action="append", help=m("arg.scene_verdicts"))
        return
    if action == "scene-store-free":
        leaf.add_argument("store", help=m("arg.store_folder"))
        leaf.add_argument("--bytes", type=int, required=True, help=m("arg.store_bytes"))
        leaf.add_argument("--disk", help=m("arg.store_disk"))
        return
    if action == "scene-store-adopt":
        leaf.add_argument("store", help=m("arg.store_folder"))
        leaf.add_argument("--lots", nargs="+", required=True, help=m("arg.store_lots"))
        leaf.add_argument("--catalogues", required=True, help=m("arg.scene_catalogues"))
        return
    if action == "reference-plan":
        _plan_arguments(leaf, m)
        return
    if action in ("reference-next", "reference-cascade"):
        _cascade_arguments(action, leaf, m)
        return
    leaf.add_argument("request", help=m("arg.scene_request"))
    leaf.add_argument("--profile", required=True, help=m("arg.scene_profile"))
    leaf.add_argument("--catalogues", required=True, help=m("arg.scene_catalogues"))
    leaf.add_argument("--policy", required=True, help=m("arg.scene_policy"))
    leaf.add_argument("--out", required=True, help=m("arg.scene_out"))
    leaf.add_argument("--folder", action="append", help=m("arg.scene_folder"))
    leaf.add_argument("--search-id", help=m("arg.scene_search_id"))
    leaf.add_argument("--audit", help=m("arg.scene_audit"))


def _cascade_arguments(action: str, leaf: Any, m: Any) -> None:
    leaf.add_argument("request", help=m("arg.cascade_request"))
    leaf.add_argument("--out", required=True, help=m("arg.cascade_out"))
    if action == "reference-cascade":
        names = ("MANIFESTO", "VEREDITOS")
        help_ = m("arg.cascade_round")
        leaf.add_argument(
            "--round", nargs=2, action="append", required=True, metavar=names, help=help_
        )
        return
    leaf.add_argument("--search", required=True, help=m("arg.cascade_search"))
    leaf.add_argument("--manifest", help=m("arg.cascade_manifest"))
    leaf.add_argument("--verdicts", action="append", help=m("arg.cascade_verdicts"))


def _ask(question: str, default: str | None) -> str:
    """Asks on the terminal (prompt on stderr: the report stays alone on stdout)."""
    hint = f" [{default}]" if default is not None else ""
    print(f"{question}{hint}: ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip() or (default or "")


def _plan_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("search", help=m("arg.plan_search"))
    for flag in ("--request", "--recipes", "--catalogues", "--profile", "--out"):
        leaf.add_argument(flag, required=True, help=m(f"arg.plan_{flag[2:]}"))
    leaf.add_argument("--scenes", help=m("arg.plan_scenes"))
    leaf.add_argument("--speed-mb-s", type=float, help=m("arg.plan_speed"))
    leaf.add_argument("--no-ask", action="store_true", help=m("arg.plan_no_ask"))
    leaf.add_argument("--acquisition-policy", required=True, help=m("arg.acquisition_policy"))
    leaf.add_argument("--by", help=m("arg.plan_by"))
