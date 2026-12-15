"""`ops reference-graph --project FILE` (EPIC-055 Lote 4, ADR-065 D5, ADR-062): the graph
with the georeferencing project of `ops project-setup`.

- Every reference (a seed, or a photo recovered at hop 1 that supports hop 2) is rendered
  as the product the project's rule chooses for it (ProductChooser, EPIC-111 Lote 4): the
  orthophoto where the relief and its camera allow it, the homography otherwise. A seed's
  pose is the `<pair>.camera.json` that `ops camera-fit --project` left next to its
  candidate; a support's, the one of the attempt that recovered it.
- Every estimated attempt gets its own camera pose, fitted on its own correspondences
  (`tentativas/<attempt>.camera.json`, camera-pose 1.0.0), so the render may choose the
  orthophoto for the dependent too, its error no longer the homography's.
The candidates and the SGV are never touched; the graph records the project in
`run.project` (reference-graph 1.2.0).

No recovery worse than the photo's own (decision of the Owner, 15/12/2026, after the
EPIC-055 benchmark): a reference rendered as a homography carries its ~100 m into the
dependent, and the SGV of the edge cannot see it. So the graph always needs the project;
only a reference the rule renders as an orthophoto serves (`refuses`), and a dependent
counts as recovered only when its own attempt's pose gives it the orthophoto (`judge`).
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.georeferencing.adapters.camera.command import CameraRun, session_of
from dsgeorref_geo.contexts.georeferencing.adapters.output.ortho import Product
from dsgeorref_geo.contexts.georeferencing.domain import camera as cam


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Projected:
    chooser: ProductChooser
    camera: CameraRun
    record: dict[str, str]  # what the graph's run.project says

    def product(self, pose: tuple[Path, str] | None) -> Product | None:
        """The product a reference is rendered as: by the rule, from the pose next to its
        candidate (folder, name); none known, the homography."""
        return None if pose is None else self.chooser.choose(*pose)

    def refuses(self, pose: tuple[Path, str] | None) -> str | None:
        """Why a photo may not be a reference: the rule does not render it as an
        orthophoto (`not_orthophoto:<the rule's reason>`); None when it may."""
        return self._not_orthophoto(pose)

    def judge(self, candidate: Path) -> str | None:
        """Why an attempt the SGV accepted still recovers nothing: its own pose does not give
        the dependent an orthophoto (refused, `not_orthophoto:<reason>`); None when it does."""
        return self._not_orthophoto((candidate.parent, candidate.name[: -len(".json")]))

    def _not_orthophoto(self, pose: tuple[Path, str] | None) -> str | None:
        product = self.product(pose)
        if product is None:
            return "not_orthophoto:no_pose"
        return None if product.product == "orthophoto" else f"not_orthophoto:{product.reason}"

    def fit(self, candidate: Path) -> None:
        """The camera pose of an attempt, next to it (an attempt that estimated nothing
        gets none)."""
        record = self.camera.record(candidate)
        if record is None:
            return
        path = candidate.with_name(candidate.name[: -len(".json")] + ".camera.json")
        document = cam.pose_document(record)
        path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", "utf-8")


def projected(path: Path | None) -> Projected | None:
    """The project (its terrain model's index must still be the one it recorded)."""
    if path is None:
        return None
    chooser = ProductChooser(path)
    project = chooser.project
    record = {
        "sha256": _sha(path),
        "camera_profile_sha256": project.camera_sha256,
        "ortho_profile": project.ortho.profile_id,
        "mirror_sha256": project.mirror_sha256,
    }
    return Projected(chooser, session_of(path, None, None, None), record)


def same_project(previous: Any, found: Projected | None) -> bool:
    """A retry renders its references as the earlier graph did: the same project, or
    none on both."""
    if previous is None:
        return True
    earlier = previous[0].project
    return (earlier is None and found is None) or (
        earlier is not None and found is not None and earlier["sha256"] == found.record["sha256"]
    )
