"""`dsgeorref ops gcps-export` and `ops gcps-import` (EPIC-063 Lote 2, ADR-070, REQ-GCP-002):
the typed, versioned GCPs of a run go out as GeoPackage, GeoJSON, CSV and QGIS .points with a
manifest, and an edited file comes back as the next version (geo georeferencing
adapters/control_points_command.py). Exit 0 written, 3 nothing to write, 1 unusable input."""

from pathlib import Path
from typing import Any

GCPS = "dsgeorref_geo.contexts.georeferencing.adapters.control_points_command"
GCPS_MODULES = {"gcps-export": GCPS, "gcps-import": GCPS}
GCPS_CALLS: dict[str, Any] = {
    "gcps-export": lambda mod, a: mod.export_file(
        Path(a.run),
        {
            "out": a.out,
            "pairs": a.pair or [],
            "target_crs": a.target_crs,
            "by": a.by,
            "gcps": a.gcps,
        },
    ),
    "gcps-import": lambda mod, a: mod.import_file(
        Path(a.edited), {"gcps": a.gcps, "out": a.out, "by": a.by, "reason": a.reason}
    ),
}


def gcps_arguments(leaf: Any, action: str, m: Any) -> None:
    if action == "gcps-export":
        leaf.add_argument("run", help=m("arg.gcps_run"))
        leaf.add_argument("--out", required=True, help=m("arg.gcps_out"))
        leaf.add_argument("--pair", action="append", help=m("arg.gcps_pair"))
        leaf.add_argument("--target-crs", help=m("arg.gcps_target_crs"))
        leaf.add_argument("--gcps", help=m("arg.gcps_version"))
        leaf.add_argument("--by", help=m("arg.gcps_by"))
        return
    leaf.add_argument("edited", help=m("arg.gcps_edited"))
    leaf.add_argument("--gcps", required=True, help=m("arg.gcps_version"))
    leaf.add_argument("--out", required=True, help=m("arg.gcps_out"))
    leaf.add_argument("--by", required=True, help=m("arg.gcps_by"))
    leaf.add_argument("--reason", help=m("arg.gcps_reason"))
