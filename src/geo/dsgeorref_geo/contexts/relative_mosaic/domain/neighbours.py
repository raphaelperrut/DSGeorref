"""Do the delivered photos agree with their neighbours? (EPIC-112 Lote 3, ADR-074.)

Two overlapping photos show the same ground, so the same point must have the same coordinates
in both products. That needs no ground truth and no reference: it catches the photo the SGV
accepted in the wrong place, or whose product is bent. It says nothing about a shift every
photo shares.

`resolve` starts from the attempt the cascade chose for each photo. A photo's mismatch is the
median, over its neighbours, of the distance that 95% of the points shared with each one
stay within. The 95%, not the middle: a bent photo is right in one part and wrong in the
other, and its median hides that. The median over the neighbours, because a good photo beside
a bad one keeps a small number while most of its neighbours are good. Worst first, a photo beyond
`max_mismatch_m` changes to another of its attempts, never one with a worse SGV verdict, when
that lowers its mismatch by `min_gain_ratio` or more. What still disagrees is named.
"""

import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .profile import MosaicError

PROFILE_VERSION = "1.0.0"
CHECK_VERSION = "1.0.0"
AGREES, DISAGREES, ALONE = "agrees", "disagrees", "no_neighbour"
NUMBERS = {
    "gsd_m": (0.5, 100.0),
    "frame_margin_ratio": (0.0, 0.2),
    "features": (100, 100_000),
    "ratio": (0.5, 0.95),
    "ransac_px": (0.5, 100.0),
    "min_points": (8, 10_000),
    "search_margin_m": (0.0, 1e6),
    "max_mismatch_m": (0.1, 1e5),
    "min_gain_ratio": (0.0, 0.99),
}
INTEGERS = ("features", "min_points")


@dataclass(frozen=True)
class NeighbourProfile:
    profile_id: str
    gsd_m: float
    frame_margin_ratio: float
    features: int
    ratio: float
    ransac_px: float
    min_points: int
    search_margin_m: float
    max_mismatch_m: float
    min_gain_ratio: float


def parse_neighbour_profile(document: Any) -> NeighbourProfile:
    where = "perfil da conferência entre vizinhas"
    keys = {"schema_version", "profile_id", *NUMBERS}
    extra = {"provisional", "note"}
    if not isinstance(document, Mapping) or not keys <= set(document) <= keys | extra:
        raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != PROFILE_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {PROFILE_VERSION}")
    values: dict[str, Any] = {}
    for name, (low, high) in NUMBERS.items():
        value = document[name]
        kinds = int if name in INTEGERS else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise MosaicError(f"{where}: {name} deve estar entre {low} e {high}")
        values[name] = value
    return NeighbourProfile(profile_id=str(document["profile_id"]), **values)


@dataclass(frozen=True)
class Delivered:
    """An attempt of a photo that has a georeferenced file."""

    photo_id: str
    attempt: str  # the name of the delivery it came from
    source_id: str
    pair_id: str
    verdict: str
    rank: int  # of the SGV's verdict: the smaller, the better


@dataclass(frozen=True)
class Mismatch:
    points: int
    median_m: float
    p95_m: float


Compare = Callable[[Delivered, Delivered], Mismatch | None]


def _score(item: Delivered, chosen: Mapping[str, Delivered], compare: Compare) -> float | None:
    others = (o for photo, o in sorted(chosen.items()) if photo != item.photo_id)
    found = [m.p95_m for o in others if (m := compare(item, o)) is not None]
    return statistics.median(found) if found else None


def _better(
    item: Delivered,
    score: float,
    options: Sequence[Delivered],
    chosen: Mapping[str, Delivered],
    compare: Compare,
    gain: float,
) -> Delivered | None:
    best, limit = None, score * (1 - gain)
    for option in options:
        if option == item or option.rank > item.rank:
            continue
        found = _score(option, chosen, compare)
        if found is not None and found <= limit:
            best, limit = option, found
    return best


def resolve(
    options: Mapping[str, Sequence[Delivered]],
    start: Mapping[str, Delivered],
    compare: Compare,
    profile: NeighbourProfile,
) -> dict[str, Delivered]:
    """The attempt of each photo once no change improves the agreement."""
    chosen = dict(start)
    for _ in range(sum(len(o) for o in options.values())):
        scores = {p: _score(i, chosen, compare) for p, i in chosen.items()}
        bent = [(s, p) for p, s in scores.items() if s is not None and s > profile.max_mismatch_m]
        for score, photo in sorted(bent, reverse=True):
            item = chosen[photo]
            better = _better(item, score, options[photo], chosen, compare, profile.min_gain_ratio)
            if better is not None:
                chosen[photo] = better
                break
        else:
            break
    return chosen


def confirm(
    settled: Mapping[str, Delivered],
    new: Mapping[str, Sequence[Delivered]],
    compare: Compare,
    limit_m: float,
) -> tuple[dict[str, Delivered], dict[str, float | None]]:
    """The settled photos and each new one that agrees with the photos it overlaps, the best
    first, since each one that enters is a neighbour for the others; and the mismatch of every
    new photo (None: it overlaps nothing settled)."""
    chosen, scores = dict(settled), dict[str, float | None](dict.fromkeys(new))
    while True:
        found = [
            (score, photo, k)
            for photo in sorted(set(new) - set(chosen))
            for k, item in enumerate(new[photo])
            if (score := _score(item, chosen, compare)) is not None
        ]
        for photo in {p for _, p, _ in found}:
            scores[photo] = round(min(s for s, p, _ in found if p == photo), 1)
        if not found or min(found)[0] > limit_m:
            return chosen, scores
        _, photo, k = min(found)
        chosen[photo] = new[photo][k]


def _photo(
    item: Delivered, first: Delivered, score: float | None, neighbours: int, limit: float
) -> dict[str, Any]:
    status = ALONE if score is None else DISAGREES if score > limit else AGREES
    return {
        "photo_id": item.photo_id,
        "attempt": item.attempt,
        "pair_id": item.pair_id,
        "source_id": item.source_id,
        "verdict": item.verdict,
        "changed_from": None if first == item else first.attempt,
        "neighbours": neighbours,
        "mismatch_m": None if score is None else round(score, 1),
        "status": status,
    }


def check_document(
    profile: Mapping[str, str],
    start: Mapping[str, Delivered],
    chosen: Mapping[str, Delivered],
    compare: Compare,
    limit_m: float,
) -> dict[str, Any]:
    names = sorted(chosen)
    pairs = []
    for k, a in enumerate(names):
        for b in names[k + 1 :]:
            if (m := compare(chosen[a], chosen[b])) is not None:
                pairs.append(
                    {"a": a, "b": b, "points": m.points, "median_m": round(m.median_m, 1),
                     "p95_m": round(m.p95_m, 1)}
                )  # fmt: skip
    photos = []
    for name in names:
        beside = sum(1 for p in pairs if name in (p["a"], p["b"]))
        score = _score(chosen[name], chosen, compare)
        photos.append(_photo(chosen[name], start[name], score, beside, limit_m))
    medians = [float(str(p["median_m"])) for p in pairs]
    return {
        "schema_version": CHECK_VERSION,
        "profile": dict(profile),
        "photos": photos,
        "pairs": pairs,
        "summary": {
            "photos": len(photos),
            "changed": sum(1 for p in photos if p["changed_from"] is not None),
            **{s: sum(1 for p in photos if p["status"] == s) for s in (AGREES, DISAGREES, ALONE)},
            "median_m": round(statistics.median(medians), 1) if medians else None,
            "worst_pair_m": max(medians) if medians else None,
        },
    }
