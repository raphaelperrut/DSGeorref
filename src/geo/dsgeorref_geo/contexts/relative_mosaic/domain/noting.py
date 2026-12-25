"""Where a photo falls by the numbers written on it and around it (EPIC-099 Lote 4, ADR-076
D5). The crews printed each photo's number in a corner and wrote, on the edges, the number of
each photo around it, on the straight line to that photo's centre: how far along is the same
for the whole lot, and is learnt from the photos whose place is known.

So a number read on a placed photo says where the photo with that number is; and one read on a
photo without a place says where that photo itself is, and how it lies, once two of them are
known. A photo with only its own number goes between the ones before and after it.

One reading alone never places a photo: a digit misread is another photo, 12 km away. Two that
agree do, if the photo then lies like one already placed; three or more need nothing else, and one
that disagrees with the others leaves.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from math import atan2, cos, hypot, sin
from statistics import median
from typing import Any

Point = tuple[float, float]
CORNER = 0.16  # of the side: the number of the photo itself is this near a corner
TWICE = 2  # passes that must have read it
HALFWAY = 2.0  # the centre is this many times as far as the number, when the lot does not say
STRETCH = (1.2, 4.0)
REACH = 3  # numbers before and after
ROUNDS = 5
SURE = 3  # matches that need nothing else
ALIKE = 0.9  # cosine of the turn between photos that lie alike


@dataclass(frozen=True)
class Notes:
    """What a photo says: its own number and the corner it is in, and the numbers on its edges,
    as fractions of its sides from its centre."""

    own: str | None = None
    corner: tuple[int, int] = (0, 0)
    around: dict[str, Point] = field(default_factory=dict)


@dataclass(frozen=True)
class Placed:
    centre: Point  # east, north
    turn: float  # radians, from the photo's right to the east, counterclockwise
    side: Point  # the photo's width and height on the ground
    uncertainty_m: float
    by: str = "known"

    def ground(self, at: Point) -> Point:
        """The ground of a point of the photo, given from its centre in fractions, down."""
        x, y = at[0] * self.side[0], -at[1] * self.side[1]
        c, s = cos(self.turn), sin(self.turn)
        return self.centre[0] + c * x - s * y, self.centre[1] + s * x + c * y


def _groups(found: Iterable[tuple[str, Point]]) -> list[tuple[str, Point, int]]:
    """One number per place: the one most passes read there."""
    places: list[list[tuple[str, Point]]] = []
    for number, at in found:
        near = [p for p in places if hypot(p[0][1][0] - at[0], p[0][1][1] - at[1]) < 0.05]
        if near:
            near[0].append((number, at))
        else:
            places.append([(number, at)])
    out = []
    for place in places:
        (number, times), *others = Counter(n for n, _ in place).most_common(2)
        if times >= TWICE and (not others or others[0][1] < times):
            mine = [at for n, at in place if n == number]
            middle = median(p[0] for p in mine), median(p[1] for p in mine)
            out.append((number, middle, times))
    return out


def notes_of(document: Mapping[str, Any], digits: int) -> Notes:
    """The numbers of `digits` figures in the readings of a photo."""
    width, height = document["photo"]["width"], document["photo"]["height"]
    pattern = re.compile(rf"(?<!\d)\d{{{digits}}}(?!\d)")
    found = [
        (number, (r["at"][0] / width - 0.5, r["at"][1] / height - 0.5))
        for r in document["readings"]
        for number in pattern.findall(r["text"].replace(" ", ""))
    ]
    own, corner = None, (0, 0)
    around: dict[str, Point] = {}
    for number, (u, v), _ in sorted(_groups(found), key=lambda g: -g[2]):
        if hypot(0.5 - abs(u), 0.5 - abs(v)) < CORNER:
            if own is None:
                own, corner = number, (1 if u > 0 else -1, 1 if v > 0 else -1)
        else:
            around.setdefault(number, (u, v))
    around.pop(own or "", None)
    return Notes(own, corner, around)


def figures(documents: Iterable[Mapping[str, Any]]) -> int:
    """How many figures the numbers of this lot have: the commonest count in the corners."""
    seen: Counter[int] = Counter()
    for document in documents:
        for digits in (4, 5, 6):
            seen[digits] += notes_of(document, digits).own is not None
    return max(seen, key=lambda k: seen[k]) if any(seen.values()) else 5


def stretch(notes: Mapping[str, Notes], known: Mapping[str, Placed]) -> float:
    """How many times farther than its number a photo's centre is, by the placed photos that
    name each other."""
    by_number = {n.own: known[p] for p, n in notes.items() if n.own and p in known}
    ratios = []
    for photo, note in notes.items():
        for number, at in note.around.items():
            if photo in known and number in by_number:
                here, there = known[photo].centre, by_number[number].centre
                x, y = known[photo].ground(at)
                near = hypot(x - here[0], y - here[1])
                ratios.append(hypot(there[0] - here[0], there[1] - here[1]) / near)
    good = [r for r in ratios if STRETCH[0] <= r <= STRETCH[1]]
    return median(good) if len(good) >= 3 else HALFWAY


Match = tuple[Point, Point]  # from the photo's centre, in metres with it upright; on the ground


def _fit(matches: list[Match]) -> tuple[Point, float, list[float]]:
    """The turn and the place that best lay the photo, and how far off each match is."""
    count = len(matches)
    sx, sy, tx, ty = (sum(m[i][j] for m in matches) / count for i in (0, 1) for j in (0, 1))
    dot = cross = 0.0
    for (ax, ay), (bx, by) in matches:
        ax, ay, bx, by = ax - sx, ay - sy, bx - tx, by - ty
        dot += ax * bx + ay * by
        cross += ax * by - ay * bx
    turn = atan2(cross, dot)
    c, s = cos(turn), sin(turn)
    centre = tx - c * sx + s * sy, ty - s * sx - c * sy
    off = [hypot(centre[0] + c * ax - s * ay - bx, centre[1] + s * ax + c * ay - by)
           for (ax, ay), (bx, by) in matches]  # fmt: skip
    return centre, turn, off


def agreed(matches: list[Match], limit: float) -> tuple[Point, float, int] | None:
    """The place two or more matches agree on, the ones far from it left out; None when they
    do not, or when all of them are the photo's own centre, which says nothing of its turn."""
    kept = list(matches)
    while len(kept) >= 2 and max(hypot(*a) for a, _ in kept) > 1.0:
        centre, turn, off = _fit(kept)
        if max(off) <= limit:
            return centre, turn, len(kept)
        if len(kept) == 2:
            return None
        kept.pop(off.index(max(off)))
    return None


class Solver:
    """The photos without a place, solved from the ones that have it, nearest first."""

    def __init__(
        self,
        notes: Mapping[str, Notes],
        known: Mapping[str, Placed],
        error_m: float,
        limit_m: float,
    ) -> None:
        self.notes, self.placed = notes, dict(known)
        self.error, self.limit = error_m, limit_m
        self.stretch = stretch(notes, known)
        sides = [p.side for p in known.values()]
        self.side = median(s[0] for s in sides), median(s[1] for s in sides)
        self.of: dict[str, list[str]] = {}
        for photo, note in notes.items():
            if note.own:
                self.of.setdefault(note.own, []).append(photo)

    def _at(self, number: str) -> Placed | None:
        return next((self.placed[p] for p in self.of.get(number, ()) if p in self.placed), None)

    def _matches(self, photo: str) -> tuple[list[Match], float]:
        """Its centre as the placed ones see it, and the placed ones as it sees them; and how
        far off the worst of them may already be."""
        note, matches, unsure = self.notes[photo], [], 0.0
        far = self.stretch
        for other, theirs in self.notes.items():
            if note.own in theirs.around and other in self.placed and other != photo:
                u, v = theirs.around[note.own or ""]
                matches.append(((0.0, 0.0), self.placed[other].ground((u * far, v * far))))
                unsure = max(unsure, self.placed[other].uncertainty_m)
        for number, (u, v) in note.around.items():
            seen = self._at(number)
            if seen is not None:
                matches.append(((u * far * self.side[0], -v * far * self.side[1]), seen.centre))
                unsure = max(unsure, seen.uncertainty_m)
        return matches, unsure

    def _usual(self, photo: str, turn: float) -> bool:
        """Whether a placed photo with its number in the same corner lies like this. Two matches
        only have the distance between them to deny them: a misread one can still fit, turned."""
        corner = self.notes[photo].corner
        alike = [at.turn for p, at in self.placed.items() if p != photo and p in self.notes
                 and self.notes[p].corner == corner != (0, 0)]  # fmt: skip
        return any(cos(turn - other) > ALIKE for other in alike)

    def _by_numbers(self, photo: str) -> Placed | None:
        matches, unsure = self._matches(photo)
        found = agreed(matches, self.limit)
        if found is None:
            return None
        centre, turn, count = found
        if count < SURE and not self._usual(photo, turn):
            return None
        # more notes do not make it surer: the same hand wrote them, off to the same side
        return Placed(centre, turn, self.side, hypot(self.error, unsure), "numbers")

    def _next(self, number: int, step: int) -> tuple[int, str] | None:
        for k in range(1, REACH + 1):
            for photo in self.of.get(str(number + step * k).zfill(len(str(number))), ()):
                if photo in self.placed:
                    return k, photo
        return None

    def _between(self, photo: str) -> Placed | None:
        """Between the placed photos before and after it in the strip, which lie alike."""
        note = self.notes[photo]
        if note.own is None:
            return None
        before, after = self._next(int(note.own), -1), self._next(int(note.own), 1)
        if before is None or after is None:
            return None
        (i, a), (j, b) = before, after
        first, last = self.placed[a], self.placed[b]
        apart = hypot(first.centre[0] - last.centre[0], first.centre[1] - last.centre[1])
        same = self.notes[a].corner == self.notes[b].corner == note.corner
        if (
            not same
            or apart > (i + j) * 0.6 * max(self.side)
            or cos(first.turn - last.turn) < ALIKE
        ):
            return None  # another strip, or scanned another way
        part = i / (i + j)
        centre = (first.centre[0] + part * (last.centre[0] - first.centre[0]),
                  first.centre[1] + part * (last.centre[1] - first.centre[1]))  # fmt: skip
        turn = atan2(sin(first.turn) + sin(last.turn), cos(first.turn) + cos(last.turn))
        unsure = hypot(self.error, max(first.uncertainty_m, last.uncertainty_m))
        return Placed(centre, turn, self.side, unsure, "between")

    def solve(self, missing: Iterable[str]) -> dict[str, Placed]:
        """Every photo that can be placed; one just placed helps the next, never itself. Once
        all are in, each is fitted again with the others, so no order counts."""
        left = sorted(m for m in missing if m in self.notes)
        found: dict[str, Placed] = {}
        for way in (self._by_numbers, self._between):
            while True:
                now = {p: way(p) for p in left}
                new = {p: at for p, at in now.items() if at is not None}
                if not new:
                    break
                found |= new
                self.placed |= new
                left = [p for p in left if p not in new]
            if way == self._by_numbers:
                self._settle(found)
        return found

    def _settle(self, found: dict[str, Placed]) -> None:
        for _ in range(ROUNDS):
            again = {p: self._by_numbers(p) for p in found}
            for photo, at in again.items():
                if at is not None:
                    # now they lean on each other, but are no farther from a known photo
                    unsure = found[photo].uncertainty_m
                    found[photo] = Placed(at.centre, at.turn, at.side, unsure, at.by)
            self.placed |= found
