"""`dsgeorref ops plan-*` (BC-004): plan-eligibility CONTEXT, plan-create REQUEST and
plan-show PLAN [--parent PLAN] (EPIC-029 Lotes 2 and 3; the lineage of a variant since
EPIC-065), all with --catalog DIR, and plan-variant (EPIC-065 Lote 2, ADR-071): a new
versioned algorithmic attempt of a plan. The failure taxonomy (BC-012's Published Language)
is read here and given to BC-004 as the reason of the variant."""

import json
from pathlib import Path
from typing import IO, Any

from dsgeorref.contexts.processing_plan.domain.plan.variants import Reason
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import (
    load_taxonomy,
    official_taxonomy,
)
from dsgeorref.contexts.result_reporting.domain.taxonomy import TaxonomyError


def _reason(code: str, taxonomy: str | None) -> Reason | None:
    try:
        loaded = official_taxonomy() if taxonomy is None else load_taxonomy(Path(taxonomy))
    except TaxonomyError:
        return None
    entry = loaded.entry(code)
    return Reason(code, entry.retryability if entry else None, loaded.version)


def _variant(args: Any) -> tuple[dict[str, Any], int]:
    from dsgeorref.contexts.processing_plan.adapters.plan.variants import variant_file

    reason = _reason(args.reason, args.taxonomy)
    if reason is None:
        return {"ok": False, "problems": [f"taxonomia ilegível: {args.taxonomy}"]}, 1
    options = {
        "out": args.out,
        "set": args.set,
        "unset": args.unset,
        "capability": args.capability,
        "image": args.image,
        "max_variants": args.max_variants,
    }
    return variant_file(Path(args.document), Path(args.catalog), reason, options)


def planning(action: str, args: Any, out: IO[str] | None) -> int:
    from dsgeorref.contexts.processing_plan.adapters.plan.commands import (
        plan_create_file,
        plan_show_file,
    )
    from dsgeorref.contexts.processing_plan.adapters.planner.eligibility_file import (
        eligibility_file,
    )

    document, catalog = Path(args.document), Path(args.catalog)
    if action == "plan-variant":
        report, code = _variant(args)
    elif action == "plan-show":
        report, code = plan_show_file(document, catalog, args.parent and Path(args.parent))
    else:
        run_file = {"plan-eligibility": eligibility_file, "plan-create": plan_create_file}
        report, code = run_file[action](document, catalog)
    print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
    return code


def plan_arguments(leaf: Any, action: str, m: Any) -> None:
    leaf.add_argument("document", help=m(f"arg.{action.replace('-', '_')}"))
    leaf.add_argument("--catalog", required=True, help=m("arg.plan_catalog"))
    if action == "plan-show":
        leaf.add_argument("--parent", help=m("arg.variant_parent"))
    if action != "plan-variant":
        return
    leaf.add_argument("--reason", required=True, help=m("arg.variant_reason"))
    leaf.add_argument("--out", required=True, help=m("arg.variant_out"))
    leaf.add_argument("--set", action="append", help=m("arg.variant_set"))
    leaf.add_argument("--unset", action="append", help=m("arg.variant_unset"))
    leaf.add_argument("--capability", action="append", help=m("arg.variant_capability"))
    leaf.add_argument("--image", action="append", help=m("arg.variant_image"))
    leaf.add_argument("--max-variants", type=int, help=m("arg.variant_max_variants"))
    leaf.add_argument("--taxonomy", help=m("arg.variant_taxonomy"))
