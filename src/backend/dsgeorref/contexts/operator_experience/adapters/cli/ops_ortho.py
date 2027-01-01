"""The orthorectification commands of `dsgeorref ops` (BC-006, EPIC-111): `camera-fit`
(Lote 2) fits the camera of every candidate of a run over a terrain model; `project-setup`
(Lote 3) is the first interaction of a project: which camera, which terrain model and its
data, asked on the terminal when not given as options. Each call takes the geo module and
the parsed arguments and returns (report, exit code)."""

import sys
from pathlib import Path
from typing import Any

from .ops_gcps import GCPS_CALLS, GCPS_MODULES, gcps_arguments
from .ops_graph import GRAPH_CALLS, GRAPH_MODULES, graph_arguments
from .ops_lot import LOT_CALLS, LOT_MODULES, lot_arguments
from .ops_mosaic import MOSAIC_CALLS, MOSAIC_MODULES, mosaic_arguments
from .ops_scenes import SCENE_CALLS, SCENE_MODULES, scene_arguments

CAMERA = "dsgeorref_geo.contexts.georeferencing.adapters.camera.command"
SETUP = "dsgeorref_geo.contexts.georeferencing.adapters.camera.setup"
ANSWERS = (
    "name",
    "kind",
    "focal_min",
    "focal_max",
    "dem",
    "dem_preset",
    "dem_name",
    "dem_license_id",
    "dem_license_url",
    "dem_attribution",
    "dem_factor",
    "dem_nodata",
    "dem_datum",
    "dem_valid_until",
    "dem_commercial",
    "dem_share_alike",
    "ortho",
    "reindex",
)


def _path(value: str | None) -> Path | None:
    return None if value is None else Path(value)


def terminal(question: str, default: str | None) -> str:
    """Asks on the terminal (prompt on stderr: the report stays alone on stdout)."""
    hint = f" [{default}]" if default is not None else ""
    print(f"{question}{hint}: ", end="", file=sys.stderr, flush=True)
    answer = sys.stdin.readline().strip()
    return answer or (default or "")


def _setup(mod: Any, a: Any) -> Any:
    ask = terminal if sys.stdin.isatty() else mod.no_terminal
    given = {key: getattr(a, key) for key in ANSWERS}
    return mod.project_setup_file(Path(a.out), given, ask, Path(a.root))


ORTHO_CALLS: dict[str, Any] = {
    "camera-fit": lambda mod, a: mod.camera_fit_file(
        Path(a.run),
        _path(a.camera),
        _path(a.ortho),
        _path(a.mirror),
        _path(a.out),
        _path(a.project),
    ),
    "project-setup": _setup,
}
ORTHO_FAMILIES = (
    *("camera-", "project-", "reference-", "provisional-", "lot-", "gcps-", "relative-"),
    *("neighbour-", "scene-store-"),
)
ORTHO_MODULES = {"camera-fit": CAMERA, "project-setup": SETUP, **GRAPH_MODULES, **LOT_MODULES}
ORTHO_MODULES |= SCENE_MODULES  # EPIC-059: the reference scene search
ORTHO_CALLS |= GRAPH_CALLS  # EPIC-053: the reference graph shares this family
ORTHO_CALLS |= LOT_CALLS  # EPIC-057: the lot result too
ORTHO_CALLS |= SCENE_CALLS
ORTHO_MODULES |= GCPS_MODULES  # EPIC-063: the typed GCPs, out and back
ORTHO_CALLS |= GCPS_CALLS
ORTHO_MODULES |= MOSAIC_MODULES  # EPIC-098: the relative mosaic
ORTHO_CALLS |= MOSAIC_CALLS


def ortho_arguments(leaf: Any, action: str, m: Any) -> None:
    """camera-fit (EPIC-111 Lote 2), project-setup (Lote 3) and reference-graph (EPIC-053)."""
    if action in SCENE_MODULES:
        scene_arguments(action, leaf, m)
        return
    if action in MOSAIC_MODULES:
        mosaic_arguments(leaf, action, m)
        return
    if action.startswith(("reference-", "provisional-")):
        graph_arguments(leaf, action, m)
        return
    if action.startswith("lot-"):
        lot_arguments(leaf, action, m)
        return
    if action.startswith("gcps-"):
        gcps_arguments(leaf, action, m)
        return
    if action == "camera-fit":
        leaf.add_argument("run", help=m("arg.cam_run"))
        leaf.add_argument("--project", help=m("arg.cam_project"))
        leaf.add_argument("--camera", help=m("arg.cam_profile"))
        leaf.add_argument("--ortho", help=m("arg.cam_ortho"))
        leaf.add_argument("--mirror", help=m("arg.cam_mirror"))
        leaf.add_argument("--out", help=m("arg.cam_out"))
        return
    leaf.add_argument("out", help=m("arg.prj_out"))
    leaf.add_argument("--root", default=".", help=m("arg.prj_root"))
    leaf.add_argument("--reindex", action="store_true", help=m("arg.prj_reindex"))
    for key in ANSWERS[:-1]:
        leaf.add_argument("--" + key.replace("_", "-"), dest=key, help=m("arg.prj_" + key))
