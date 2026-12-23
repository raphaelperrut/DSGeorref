"""`dsgeorref ops camera-fit RUN (--project FILE | --camera FILE --ortho FILE --mirror FILE)
[--out DIR]` (EPIC-111 Lotes 2 and 3, ADR-062, D2, D4, D5, D6, REQ-ORT-002). With
`--project`, the camera, the rule and the terrain model come from `ops project-setup`.

For every estimated homography candidate of a run folder (what `ops georef-run` or
`ops georef-escalate` wrote), it:
1. maps a grid over the photo to the ground with the homography (the probable area) and
   reads the terrain model of the local mirror there (EPIC-058): the relief between the
   profile's percentiles and the coverage of the area;
2. takes the points the ortho profile names: `putatives`, every correspondence of
   `<pair>.gcps.json` (EPIC-052), or `inliers`, the candidate's; and their heights;
3. fits the pose (PnP with USAC_MAGSAC, focal from the camera profile) and checks it
   against the profile's gates (altitude, tilt, reprojection, points);
4. writes `<pair>.camera.json` (camera-pose 1.0.0, naming the candidate file by SHA-256)
   and, at the end, `camera.json` with one row per pair.
The candidate and the SGV are never touched. A pair that cannot be fitted (no gcps.json for
putatives, no terrain model, too few points) gets a failed pose with the reason; the run
goes on.
Exit 0 every pair has a pose document; 3 some pair could not be read; 1 unusable inputs.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import (
    ElevationReader,
    ElevationWindow,
    MirrorRefused,
)
from dsgeorref_geo.contexts.reference_discovery.domain.sources import SourceError

from ...domain import camera as cam
from ...domain.homography.errors import GeoreferencingError
from .fitting import fit_pose

OK, PROBLEMS, UNUSABLE = 0, 3, 1
GRID = 41
MARGIN_M = 1000.0
MAX_FOOTPRINT_M = 200_000.0  # side of a footprint box no aerial photo reaches
SKIP = (".gcps.json", ".camera.json")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _candidates(run: Path) -> list[Path]:
    names = sorted(p for p in run.glob("*.json") if not p.name.endswith(SKIP))
    return [p for p in names if p.name not in ("run.json", "camera.json")]


def _to_map(homography: NDArray[np.float64], column: Any, row: Any) -> tuple[Any, Any]:
    points = homography @ np.vstack([column, row, np.ones_like(column)])
    return points[0] / points[2], points[1] / points[2]


def _area(candidate: dict[str, Any]) -> tuple[Any, Any, tuple[float, float, float, float]]:
    width, height = candidate["target"]["width"], candidate["target"]["height"]
    column, row = np.meshgrid(np.linspace(0, width, GRID), np.linspace(0, height, GRID))
    east, north = _to_map(np.asarray(candidate["homography"], float), column.ravel(), row.ravel())
    box = (
        east.min() - MARGIN_M,
        north.min() - MARGIN_M,
        east.max() + MARGIN_M,
        north.max() + MARGIN_M,
    )
    _plausible(box)
    return east, north, box


def _plausible(box: tuple[float, float, float, float]) -> None:
    """A footprint of hundreds of kilometres is a broken homography (a few inliers in a
    corner): refused before the DEM is read, which would ask for a window of half the country
    (lote de Piracanjuba, 21/12/2026: 53 GiB). An aerial photo covers a few tens of km."""
    if box[2] - box[0] > MAX_FOOTPRINT_M or box[3] - box[1] > MAX_FOOTPRINT_M:
        raise GeoreferencingError("pegada implausível: centenas de km (homografia quebrada)")


def _points(candidate: dict[str, Any], path: Path, which: str) -> tuple[Any, Any]:
    if which == "inliers":
        found = candidate["inliers"]
        return np.asarray(found["target_px"], float), np.asarray(found["reference_xy"], float)
    gcps = path.with_name(path.name[: -len(".json")] + ".gcps.json")
    if not gcps.is_file():
        raise GeoreferencingError(
            "sem gcps.json: rode o georef-run com gcp_selection ou use inliers"
        )
    document = json.loads(gcps.read_text(encoding="utf-8"))
    used, discarded = document["used"], document["discarded"]
    photo = np.asarray(used["target_px"] + discarded["target_px"], float).reshape(-1, 2)
    ground = np.asarray(used["reference_xy"] + discarded["reference_xy"], float).reshape(-1, 2)
    return photo, ground


def _relief(
    window: ElevationWindow, east: Any, north: Any, percentiles: tuple[float, float]
) -> tuple[float | None, float]:
    heights = window.sample(east, north)
    finite = heights[np.isfinite(heights)]
    coverage = float(finite.size / heights.size)
    if finite.size == 0:
        return None, coverage
    low, high = np.percentile(finite, percentiles)
    return float(high - low), coverage


DEM_KEYS = ("provider_id", "class_id", "mirror_sha256", "license", "attribution", "tiles")
METHODS = {False: "pnp-usac-magsac", True: "pnp-usac-magsac+affine-refine"}


class CameraRun:
    def __init__(
        self, profile: cam.CameraProfile, profile_sha: str, ortho: cam.OrthoProfile, mirror: Path
    ) -> None:
        self.profile, self.profile_sha, self.ortho = profile, profile_sha, ortho
        self.reader: ElevationReader | None = None
        self.dem_problem: str | None = None
        try:
            self.reader = ElevationReader(mirror)
        except MirrorRefused as refused:
            self.dem_problem = f"MDT indisponível: {refused.code}"

    def record(self, path: Path) -> cam.PoseRecord | None:
        candidate = json.loads(path.read_text("utf-8"))
        if candidate.get("status") != "estimated":
            return None
        size = (int(candidate["target"]["width"]), int(candidate["target"]["height"]))
        principal = self.profile.principal_point(*size)
        base = {
            "pair_id": candidate["candidate_id"],
            "candidate_sha256": _sha(path),
            "profile": (self.profile.profile_id, self.profile_sha),
            "crs": candidate["reference"]["crs"],
            "size": size,
            "principal": principal,
        }
        focal = self.profile.focal_px or self.profile.min_px
        try:
            return self._fitted(candidate, path, base, principal)
        except (GeoreferencingError, MirrorRefused, SourceError) as error:
            return cam.PoseRecord(
                **base,
                focal_px=focal,
                pose=None,
                failure=str(error),
                fit=None,
                dem=None,
                relief_m=None,
                gates=(),
            )

    def _fitted(
        self,
        candidate: dict[str, Any],
        path: Path,
        base: dict[str, Any],
        principal: tuple[float, float],
    ) -> cam.PoseRecord:
        if self.reader is None:
            raise GeoreferencingError(self.dem_problem or "MDT indisponível")
        east, north, box = _area(candidate)
        window = self.reader.window(box, base["crs"])
        relief, coverage = _relief(window, east, north, self.ortho.percentiles)
        photo, ground = _points(candidate, path, self.ortho.fit.points)
        heights = window.sample(ground[:, 0], ground[:, 1])
        found = fit_pose(photo, np.c_[ground, heights], principal, self.profile, self.ortho.fit)
        dem = {
            **{k: window.provenance[k] for k in DEM_KEYS},
            "coverage": round(coverage, 4),
        }
        if found.pose is None:
            return cam.PoseRecord(
                **base,
                focal_px=found.focal_px,
                pose=None,
                failure=found.failure,
                fit=None,
                dem=dem,
                relief_m=relief,
                gates=(),
            )
        fit = {
            "method": METHODS[self.ortho.fit.refine is not None],
            "points": self.ortho.fit.points,
            "used": found.used,
            "total": found.total,
            "reprojection_px": {"median": round(found.median_px, 3), "p90": round(found.p90_px, 3)},
        }
        gates = cam.camera_gates(
            self.ortho,
            found.pose.altitude_m,
            found.pose.tilt_deg,
            found.median_px,
            found.used,
            (found.pose.aspect, found.pose.shear),
        )
        return cam.PoseRecord(
            **base,
            focal_px=found.focal_px,
            pose=found.pose,
            failure=None,
            fit=fit,
            dem=dem,
            relief_m=relief,
            gates=tuple(gates),
        )


def _row(record: cam.PoseRecord) -> dict[str, Any]:
    document = cam.pose_document(record)
    pose = record.pose
    return {
        "pair_id": record.pair_id,
        "status": document["status"],
        "failure": record.failure,
        "plausible": record.plausible,
        "relief_m": document["relief_m"],
        "coverage": None if record.dem is None else record.dem["coverage"],
        "used": None if record.fit is None else record.fit["used"],
        "median_px": None if record.fit is None else record.fit["reprojection_px"]["median"],
        "altitude_m": None if pose is None else round(pose.altitude_m, 1),
        "tilt_deg": None if pose is None else round(pose.tilt_deg, 3),
        "aspect": None if pose is None else round(pose.aspect, 5),
        "shear": None if pose is None else round(pose.shear, 5),
        "focal_px": document["focal_px"],
    }


def session_of(
    project: Path | None, camera: Path | None, ortho: Path | None, mirror: Path | None
) -> CameraRun:
    """From a project (EPIC-111 Lote 3: its mirror must still be the one it indexed) or
    from the three files given one by one."""
    if project is not None:
        found = cam.parse_georef_project(json.loads(project.read_text("utf-8")))
        if not found.mirror.is_file() or _sha(found.mirror) != found.mirror_sha256:
            raise GeoreferencingError("o índice do MDT mudou desde o project-setup: rode-o de novo")
        return CameraRun(found.camera, found.camera_sha256, found.ortho, found.mirror)
    if camera is None or ortho is None or mirror is None:
        raise GeoreferencingError("informe --project ou --camera, --ortho e --mirror")
    profile = cam.parse_camera_profile(json.loads(camera.read_text("utf-8")))
    rule = cam.parse_ortho_profile(json.loads(ortho.read_text("utf-8")))
    return CameraRun(profile, _sha(camera), rule, mirror)


def camera_fit_file(
    run: Path,
    camera: Path | None,
    ortho: Path | None,
    mirror: Path | None,
    out: Path | None = None,
    project: Path | None = None,
) -> tuple[dict[str, Any], int]:
    target = out or run
    try:
        if not run.is_dir():
            raise GeoreferencingError(f"pasta da execução inexistente: {run}")
        session = session_of(project, camera, ortho, mirror)
        target.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    rows, problems = [], []
    for path in _candidates(run):
        try:
            record = session.record(path)
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{path.name}: {error}")
            continue
        if record is None:
            continue
        (target / f"{record.pair_id}.camera.json").write_text(
            json.dumps(cam.pose_document(record), indent=1, ensure_ascii=False) + "\n", "utf-8"
        )
        rows.append(_row(record))
    summary = {
        "ok": not problems,
        "camera_profile": {"profile_id": session.profile.profile_id, "sha256": session.profile_sha},
        "ortho_profile": session.ortho.profile_id,
        "points": session.ortho.fit.points,
        "pairs": rows,
        "plausible": sum(r["plausible"] for r in rows),
        "failed": sum(r["status"] == "failed" for r in rows),
        "problems": problems,
    }
    (target / "camera.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", "utf-8"
    )
    return summary, PROBLEMS if problems else OK
