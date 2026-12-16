"""The explainable score of a scene (EPIC-059 Lote 1, ADR-068 D4).

Every scene gets each criterion's value in 0..1 and the score, their mean weighted by the
profile; the contributions are kept so the ranking can be read back:
- coverage: the fraction of the step's points (the photos still to cover) inside its
  footprint, a photo's points not counting for a source it excludes;
- cloud: 1 - cloud / 100 (the profile's `unknown_cloud` when the scene does not say);
- epoch: 1 / (1 + years away / `epoch_scale_years`), the distance being to the lot's epoch
  (0 inside it) or, without one, to `default_epoch_year`;
- resolution: the finest ground sample distance among the profile's sources over this one's;
- source: 1 for the first source of the profile, down by its position.
A scene that cannot be chosen keeps its score and says why, in this order: its availability
(anything but `available`, as the EPIC-058 gateway decides it), `cloud` (above the step's
maximum), `epoch` (outside the step's margin) or `no_overlap` (covers none of the points).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .geometry import Point, inside
from .profile import SourceSearchProfile, Step
from .request import Scene


@dataclass(frozen=True)
class Ranked:
    scene: Scene
    score: float
    contributions: dict[str, float]
    covers: frozenset[int]  # indices of the step's points inside the footprint
    reason: str | None


def years_away(year: int, epoch: tuple[int, int] | None, default: int) -> int:
    if epoch is None:
        return abs(year - default)
    return 0 if epoch[0] <= year <= epoch[1] else min(abs(year - epoch[0]), abs(year - epoch[1]))


def _values(
    scene: Scene,
    covers: int,
    points: int,
    profile: SourceSearchProfile,
    epoch: tuple[int, int] | None,
) -> dict[str, float]:
    finest = min(s.gsd_m for s in profile.sources)
    order = [s.source_id for s in profile.sources]
    cloud = profile.unknown_cloud if scene.cloud is None else scene.cloud
    away = years_away(scene.year, epoch, profile.default_epoch_year)
    return {
        "coverage": covers / points if points else 0.0,
        "cloud": 1 - cloud / 100,
        "epoch": 1 / (1 + away / profile.epoch_scale_years),
        "resolution": finest / profile.source(scene.source_id).gsd_m,
        "source": 1 - order.index(scene.source_id) / len(order),
    }


def _reason(
    scene: Scene, step: Step, covers: frozenset[int], epoch: tuple[int, int] | None
) -> str | None:
    cloud = scene.cloud
    margin = step.epoch_margin_years
    if scene.availability != "available":
        return scene.availability
    if cloud is not None and cloud > step.max_cloud:
        return "cloud"
    if epoch is not None and margin is not None and years_away(scene.year, epoch, 0) > margin:
        return "epoch"
    return None if covers else "no_overlap"


def rank(
    scenes: Sequence[Scene],
    points: Sequence[Point],
    profile: SourceSearchProfile,
    step: Step,
    epoch: tuple[int, int] | None,
    excluded: Sequence[frozenset[str]] = (),
) -> list[Ranked]:
    """The scenes of a step, best first (score, then id); each with its contributions.
    `excluded[i]`: the sources point i's photo excludes."""
    weights = profile.weights
    total = sum(weights.values())
    found = []
    for scene in scenes:
        covers = frozenset(
            i
            for i, p in enumerate(points)
            if not (excluded and scene.source_id in excluded[i]) and inside(p, scene.footprint)
        )
        values = _values(scene, len(covers), len(points), profile, epoch)
        score = round(sum(weights[k] * v for k, v in values.items()) / total, 6)
        found.append(
            Ranked(
                scene,
                score,
                {k: round(v, 6) for k, v in values.items()},
                covers,
                _reason(scene, step, covers, epoch),
            )
        )
    return sorted(found, key=lambda r: (-r.score, r.scene.scene_id))
