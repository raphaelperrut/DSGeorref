"""Which product a photo gets: orthophoto or homography (EPIC-111 Lote 4, ADR-062, REQ-ORT-003).

`ProductChooser(project)` opens the georeferencing project of `ops project-setup` (its
mirror's index must still have the SHA-256 it recorded) and, for each photo the SGV
accepted, reads the `<pair>.camera.json` that `ops camera-fit` left next to the candidate
and walks the rule of the project's ortho profile (`rule.choose`): coverage of the terrain
model, relief, camera gates. No pose document is a pose that failed: the homography, with
the reason. A pose document of another candidate, another camera profile or another
terrain model is refused (the photo is set apart): run `ops camera-fit --project` again.
Only the chosen product is rendered; the decision and its reason go in `render.json`.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import (
    ElevationReader,
    MirrorRefused,
)

from ...domain import camera as cam
from ...domain.homography.errors import GeoreferencingError
from ..output.ortho import Product


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ProductChooser:
    def __init__(self, project_path: Path) -> None:
        try:
            self.project = cam.parse_georef_project(
                json.loads(project_path.read_text(encoding="utf-8"))
            )
            if _sha(self.project.mirror) != self.project.mirror_sha256:
                raise GeoreferencingError(
                    "o índice do MDT mudou desde o project-setup: rode-o de novo"
                )
            self.reader = ElevationReader(self.project.mirror)
        except MirrorRefused as refused:
            raise GeoreferencingError(f"MDT indisponível: {refused.code}") from refused
        except (OSError, ValueError) as error:
            raise GeoreferencingError(f"projeto ilegível: {error}") from error

    def _checked(self, document: dict[str, object], candidate: Path) -> None:
        profile, dem = document["camera_profile"], document["dem"]
        if document["candidate_sha256"] != _sha(candidate):
            raise GeoreferencingError("pose de outro candidato: rode o camera-fit de novo")
        if not isinstance(profile, dict) or profile["sha256"] != self.project.camera_sha256:
            raise GeoreferencingError("pose de outra câmera que a do projeto")
        if isinstance(dem, dict) and dem.get("mirror_sha256") != self.project.mirror_sha256:
            raise GeoreferencingError("pose ajustada sobre outro MDT que o do projeto")

    def pose(
        self, candidates: Path, pair_id: str, poses: Path | None = None
    ) -> tuple[dict[str, Any], cam.Pose | None, str] | None:
        """The checked pose document of a pair (None when there is none), its pose and the
        SHA-256 of its file; `poses`: where `camera-fit --out` wrote it (default: next to
        the candidate)."""
        path = (poses or candidates) / f"{pair_id}.camera.json"
        if not path.is_file():
            return None
        document, pose = cam.parse_camera_pose(json.loads(path.read_text(encoding="utf-8")))
        self._checked(dict(document), candidates / f"{pair_id}.json")
        return dict(document), pose, _sha(path)

    def plausible(self, candidates: Path, pair_id: str) -> bool:
        """Whether the pair has a camera, and it passes every gate."""
        found = self.pose(candidates, pair_id)
        return found is not None and all(g["passed"] for g in found[0]["gates"])

    def choose(
        self,
        candidates: Path,
        pair_id: str,
        poses: Path | None = None,
        accepted: bool = True,
        reviewable: bool = False,
    ) -> Product:
        """`accepted`, `reviewable`: the SGV's verdict (a reviewable photo may become an
        orthophoto when the project's ortho profile lets it through, D22)."""
        found = self.pose(candidates, pair_id, poses)
        if found is None:
            if not accepted and not (reviewable and self.project.ortho.accept_reviewable):
                return Product("homography", "homography_not_accepted")
            return Product("homography", "camera_implausible")
        document, pose, sha = found
        dem = document["dem"]
        gates = [cam.Gate(g["gate"], g["value"], g["passed"]) for g in document["gates"]]
        decision = cam.choose(
            self.project.ortho,
            accepted,
            None if dem is None else float(dem["coverage"]),
            document["relief_m"],
            gates if pose is not None else None,
            reviewable,
        )
        if decision.product != "orthophoto":
            return Product(decision.product, decision.reason, pose_sha256=sha)
        return Product(decision.product, decision.reason, pose, sha, self.reader.window)
