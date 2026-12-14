"""The source commands of `dsgeorref ops` (BC-005): `source-fetch` (EPIC-027 Lote 3),
`source-index` and `source-elevation` (EPIC-058 Lote 2) and `source-stac` (Lote 3). Each
call takes the geo module and the parsed arguments and returns (report, exit code)."""

from pathlib import Path
from typing import Any

from .ops_ortho import ortho_arguments

SOURCES = "dsgeorref_geo.contexts.reference_discovery.adapters.sources.commands"
MIRRORS = "dsgeorref_geo.contexts.reference_discovery.adapters.sources.mirror_commands"
STAC = "dsgeorref_geo.contexts.reference_discovery.adapters.sources.stac_commands"

SOURCE_CALLS: dict[str, Any] = {
    "source-fetch": lambda mod, a: mod.source_fetch_file(
        Path(a.catalog),
        Path(a.policy),
        {
            "asset": a.asset,
            "quarantine": a.quarantine,
            "max_downloads": a.max_downloads,
            "max_bytes": a.max_bytes,
            "audit": a.audit,
        },
    ),
    "source-index": lambda mod, a: mod.source_index_file(
        Path(a.folder), Path(a.capabilities), a.class_id, None if a.out is None else Path(a.out)
    ),
    "source-elevation": lambda mod, a: mod.source_elevation_file(
        Path(a.mirror), list(a.bbox), a.crs
    ),
    "source-stac": lambda mod, a: mod.source_stac_file(
        Path(a.config),
        Path(a.policy),
        {
            "bbox": list(a.bbox),
            "datetime": a.datetime,
            "asset": a.asset,
            "quarantine": a.quarantine,
            "max_downloads": a.max_downloads,
            "max_bytes": a.max_bytes,
            "audit": a.audit,
        },
    ),
}
SOURCE_MODULES = {"source-fetch": SOURCES, "source-index": MIRRORS, "source-elevation": MIRRORS}
SOURCE_MODULES["source-stac"] = STAC


def source_arguments(leaf: Any, action: str, m: Any) -> None:
    if action.startswith(("camera-", "project-", "reference-", "provisional-")):  # 111, 053, 054
        ortho_arguments(leaf, action, m)
        return
    if action in ("source-fetch", "source-stac"):  # EPIC-027 Lote 3, EPIC-058 Lote 3
        if action == "source-fetch":
            leaf.add_argument("catalog", help=m("arg.src_catalog"))
        else:
            leaf.add_argument("config", help=m("arg.src_stac_config"))
            leaf.add_argument(
                "--bbox", type=float, nargs=4, required=True, help=m("arg.src_degrees")
            )
            leaf.add_argument("--datetime", required=True, help=m("arg.src_datetime"))
        leaf.add_argument("--policy", required=True, help=m("arg.src_policy"))
        leaf.add_argument("--asset", help=m("arg.src_asset"))
        leaf.add_argument("--quarantine", help=m("arg.src_quarantine"))
        leaf.add_argument("--max-downloads", type=int, help=m("arg.src_max_downloads"))
        leaf.add_argument("--max-bytes", type=int, help=m("arg.src_max_bytes"))
        leaf.add_argument("--audit", help=m("arg.src_audit"))
    elif action == "source-index":  # EPIC-058 Lote 2
        leaf.add_argument("folder", help=m("arg.src_mirror_folder"))
        leaf.add_argument("--capabilities", required=True, help=m("arg.src_capabilities"))
        leaf.add_argument("--class", dest="class_id", required=True, help=m("arg.src_class"))
        leaf.add_argument("--out", help=m("arg.src_mirror_out"))
    else:  # source-elevation, EPIC-058 Lote 2
        leaf.add_argument("mirror", help=m("arg.src_mirror"))
        leaf.add_argument("--bbox", type=float, nargs=4, required=True, help=m("arg.src_bbox"))
        leaf.add_argument("--crs", required=True, help=m("arg.src_crs"))
