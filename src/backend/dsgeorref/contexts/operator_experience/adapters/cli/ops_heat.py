"""`ops lot-heat`: the heat map of each photo of a lot (EPIC-038 Lote 1, ADR-094)."""

from pathlib import Path
from typing import Any

HEAT = "dsgeorref_geo.contexts.geometric_quality.adapters.corpus.deforming"


def heat(mod: Any, a: Any) -> tuple[dict[str, Any], int]:
    target, profile = (Path(v) if v else None for v in (a.out, a.profile))
    found: tuple[dict[str, Any], int] = mod.heat_file(Path(a.lot), Path(a.reports), target, profile)
    return found


def heat_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("lot", help=m("arg.heat_lot"))
    leaf.add_argument("--reports", required=True, help=m("arg.heat_reports"))
    leaf.add_argument("--out", help=m("arg.heat_out"))
    leaf.add_argument("--profile", help=m("arg.heat_profile"))
