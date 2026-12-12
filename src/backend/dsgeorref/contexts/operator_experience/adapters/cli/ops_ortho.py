"""The orthorectification commands of `dsgeorref ops` (BC-006, EPIC-111): `camera-fit`
(Lote 2) fits the camera of every candidate of a run over a terrain model. Each call takes
the geo module and the parsed arguments and returns (report, exit code)."""

from pathlib import Path
from typing import Any

CAMERA = "dsgeorref_geo.contexts.georeferencing.adapters.camera.command"

ORTHO_CALLS: dict[str, Any] = {
    "camera-fit": lambda mod, a: mod.camera_fit_file(
        Path(a.run),
        Path(a.camera),
        Path(a.ortho),
        Path(a.mirror),
        None if a.out is None else Path(a.out),
    ),
}
ORTHO_MODULES = {"camera-fit": CAMERA}


def ortho_arguments(leaf: Any, action: str, m: Any) -> None:
    """camera-fit (EPIC-111 Lote 2)."""
    leaf.add_argument("run", help=m("arg.cam_run"))
    leaf.add_argument("--camera", required=True, help=m("arg.cam_profile"))
    leaf.add_argument("--ortho", required=True, help=m("arg.cam_ortho"))
    leaf.add_argument("--mirror", required=True, help=m("arg.cam_mirror"))
    leaf.add_argument("--out", help=m("arg.cam_out"))
