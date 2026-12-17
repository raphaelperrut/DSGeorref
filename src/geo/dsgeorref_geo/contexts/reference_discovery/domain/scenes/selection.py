"""The guided, bounded search of reference scenes (EPIC-059 Lote 1, ADR-068 D5, REQ-SRC-004).

Step by step of the profile, for the photos still to cover (a photo of `unknown` location
is refused, until EPIC-098):
1. each photo's area grows by its uncertainty times the step's `aoi_growth` and is sampled
   on the profile's grid; a scene of a source the photo excludes never covers its points;
2. each source the step admits is queried once (`fetch`, the catalogue adapter's, with the
   union of the areas, the epoch window and the step's maximum cloud), while the query
   budget lasts, but a source every pending photo excludes (EPIC-059 Lote 2);
3. the scenes are ranked (ranking.py) and chosen greedily: the one that covers most of the
   points still uncovered, ties broken by score and id, until nothing more is covered, the
   scene budget is reached or nothing is left; a scene that would exceed the byte budget is
   skipped (`budget_bytes`), one already chosen is not chosen again (`already_chosen`);
4. a photo with `min_coverage` of its points under the scenes chosen so far is covered at
   that step; the others go on to the next step, with the scenes chosen kept.
It stops when every photo is covered, the steps run out or a budget is spent, and says
which. Nothing here touches the network: `fetch` is given, so the same answers always give
the same result.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from .geometry import Box, Point, grid, grow, inside, union
from .profile import Source, SourceSearchProfile, Step
from .ranking import Ranked, rank
from .request import Scene, SceneRequest

Fetch = Callable[[Source, Box, tuple[int, int] | None, float], Sequence[Scene]]


def _window(epoch: tuple[int, int] | None, step: Step) -> tuple[int, int] | None:
    margin = step.epoch_margin_years
    return None if epoch is None or margin is None else (epoch[0] - margin, epoch[1] + margin)


def _best(ranked: Sequence[Ranked], covered: set[int], picked: Sequence[Scene]) -> Ranked | None:
    """The open scene that covers most of what is still uncovered (None: nothing more)."""
    best, gain = None, 0
    for found in ranked:  # best score first, so the first of equal gains wins
        mine = len(found.covers - covered)
        if found.reason is None and found.scene not in picked and mine > gain:
            best, gain = found, mine
    return best


def _greedy(
    ranked: list[Ranked],
    covered: set[int],
    chosen: Sequence[Scene],
    used: dict[str, int],
    profile: SourceSearchProfile,
) -> tuple[list[Ranked], list[Scene], str | None]:
    """The scenes chosen in a step, the ranking with the reasons the choice added, and the
    budget that stopped it, if any."""
    ids = {s.scene_id for s in chosen}
    ranked = [_mark(r, "already_chosen", r.scene.scene_id in ids) for r in ranked]
    picked: list[Scene] = []
    while (best := _best(ranked, covered, picked)) is not None:
        if used["scenes"] >= profile.budget.scenes:
            return ranked, picked, "budget_scenes"
        size = best.scene.size_bytes or 0
        if used["bytes"] + size > profile.budget.bytes:
            ranked = [_mark(r, "budget_bytes", r is best) for r in ranked]
            continue
        picked.append(best.scene)
        covered |= best.covers
        used["scenes"] += 1
        used["bytes"] += size
    return ranked, picked, None


def _mark(found: Ranked, reason: str, when: bool) -> Ranked:
    return replace(found, reason=reason) if when and found.reason is None else found


def _query(
    step: Step,
    areas: Mapping[str, Box],
    epoch: tuple[int, int] | None,
    fetch: Fetch,
    profile: SourceSearchProfile,
    used: dict[str, int],
    useless: frozenset[str],
) -> tuple[list[dict[str, Any]], list[Scene], str | None]:
    """Each source of the step once, but one every pending photo excludes (EPIC-059 Lote 2:
    its scenes could count for none of them, and the query would only spend budget)."""
    queries: list[dict[str, Any]] = []
    scenes: list[Scene] = []
    box, window = union(list(areas.values())), _window(epoch, step)
    for source_id in (s for s in step.sources if s not in useless):
        if used["queries"] >= profile.budget.queries:
            return queries, scenes, "budget_queries"
        found = list(fetch(profile.source(source_id), box, window, step.max_cloud))
        used["queries"] += 1
        queries.append(
            {
                "source_id": source_id,
                "bbox": [round(v, 6) for v in box],
                "years": None if window is None else list(window),
                "max_cloud": step.max_cloud,
                "scenes": [s.scene_id for s in found],
            }
        )
        scenes.extend(found)
    return queries, scenes, None


def _counts(scene: Scene, point: Point, excluded: frozenset[str]) -> bool:
    return scene.source_id not in excluded and inside(point, scene.footprint)


def _coverage(points: Sequence[Point], scenes: Sequence[Scene]) -> tuple[float, list[str]]:
    by = [s.scene_id for s in scenes if any(inside(p, s.footprint) for p in points)]
    inside_any = sum(any(inside(p, s.footprint) for s in scenes) for p in points)
    return round(inside_any / len(points), 6), by


def _step_doc(
    index: int, step: Step, queries: list[Any], ranked: list[Ranked], picked: list[Scene]
) -> dict[str, Any]:
    return {
        "step": index,
        "sources": list(step.sources),
        "max_cloud": step.max_cloud,
        "epoch_margin_years": step.epoch_margin_years,
        "aoi_growth": step.aoi_growth,
        "queries": queries,
        "ranked": [
            {
                "scene_id": r.scene.scene_id,
                "score": r.score,
                "contributions": r.contributions,
                "covers": len(r.covers),
                "reason": r.reason,
            }
            for r in ranked
        ],
        "chosen": [s.scene_id for s in picked],
    }


def _photo(coverage: float, by: list[str], index: int, done: bool) -> dict[str, Any]:
    status = "covered" if done else "partial" if coverage else "uncovered"
    return {
        "status": status,
        "coverage": coverage,
        "covered_by": by,
        "step": index if done else None,
        "reason": None,
    }


def _start(request: SceneRequest) -> dict[str, dict[str, Any]]:
    """Every photo before the first step; one of unknown location is refused (EPIC-098)."""
    return {
        p.photo_id: {
            **_photo(0.0, [], 0, False),
            "status": "uncovered" if p.area else "refused",
            "reason": None if p.area else "unknown_location",
        }
        for p in request.photos
    }


def _step(
    index: int,
    request: SceneRequest,
    profile: SourceSearchProfile,
    fetch: Fetch,
    state: dict[str, Any],
) -> str | None:
    """One step for the photos still pending; the budget that stopped it, if any."""
    step, pending, chosen = profile.steps[index], state["pending"], state["chosen"]
    # pending photos always have an area: the unknown ones are refused before any step
    areas = {p.photo_id: grow(p.area, p.uncertainty_m * step.aoi_growth) for p in pending}
    mine = {k: grid(box, profile.grid) for k, box in areas.items()}
    points = [pt for k in sorted(mine) for pt in mine[k]]
    skip = {p.photo_id: p.exclude_sources for p in pending}
    excluded = [skip[k] for k in sorted(mine) for _ in mine[k]]
    useless = frozenset.intersection(*skip.values())
    queries, scenes, spent = _query(
        step, areas, request.epoch, fetch, profile, state["used"], useless
    )
    state["seen"].update({s.scene_id: s for s in scenes})
    ranked = rank(scenes, points, profile, step, request.epoch, excluded)
    covered = {i for i, p in enumerate(points) if any(_counts(s, p, excluded[i]) for s in chosen)}
    ranked, picked, budget = _greedy(ranked, covered, chosen, state["used"], profile)
    chosen += picked
    state["steps"].append(_step_doc(index, step, queries, ranked, picked))
    _update(index, mine, profile.min_coverage, state)
    return spent or budget


def _update(
    index: int, mine: dict[str, tuple[Point, ...]], minimum: float, state: dict[str, Any]
) -> None:
    """Each pending photo's coverage by the scenes chosen so far; the covered ones leave."""
    for photo in list(state["pending"]):
        usable = [s for s in state["chosen"] if s.source_id not in photo.exclude_sources]
        coverage, by = _coverage(mine[photo.photo_id], usable)
        done = coverage >= minimum
        state["photos"][photo.photo_id] = _photo(coverage, by, index, done)
        if done:
            state["pending"].remove(photo)


def search(request: SceneRequest, profile: SourceSearchProfile, fetch: Fetch) -> dict[str, Any]:
    """The steps, the scenes seen and chosen, each photo's coverage, the budget used and why
    it stopped (the body of a `reference-search` document)."""
    state: dict[str, Any] = {
        "pending": [p for p in request.photos if p.area is not None],
        "photos": _start(request),
        "used": {"queries": 0, "scenes": 0, "bytes": 0},
        "chosen": [],
        "seen": {},
        "steps": [],
    }
    stop = None
    for index in range(len(profile.steps)):
        if not state["pending"] or (stop := _step(index, request, profile, fetch, state)):
            break
    stop = "covered" if not state["pending"] else stop or "steps_exhausted"
    return {
        "steps": state["steps"],
        "scenes": [state["seen"][k].document() for k in sorted(state["seen"])],
        "chosen": [s.scene_id for s in state["chosen"]],
        "photos": [{"photo_id": k, **state["photos"][k]} for k in sorted(state["photos"])],
        "used": state["used"],
        "stop": stop,
    }
