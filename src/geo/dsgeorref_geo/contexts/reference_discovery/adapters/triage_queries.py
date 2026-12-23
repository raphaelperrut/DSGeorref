"""The mosaic and the sheet as an AI matcher of the triage takes them (EPIC-112 Lotes 2 and 3):
the mosaic in any turn and, when it is long, in pieces; the sheet as an image or as what the
matcher already said of it (triage_features.py)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from .triage_features import Arrays, Describer
from .triage_images import Image, pieces, turned_image


class Matcher(Protocol):
    """The external matcher of georeferencing: points in pixels, pixel 0 centred at 0.0."""

    def match(
        self, target: Any, target_mask: Any, reference: Any, reference_mask: Any
    ) -> tuple[NDArray[np.float64], NDArray[np.float64], int, int]: ...


@dataclass(frozen=True)
class Given:
    """A matcher and what identifies its weights (pack id, version and digest)."""

    matcher: Matcher
    pack: Mapping[str, str]


class Query:
    """The mosaic in any turn, in the pieces the matcher takes; with a describer, what it
    says of each piece, once."""

    def __init__(self, image: Image, longest: int, describer: Describer | None) -> None:
        self.image, self.longest, self.describer = image, longest, describer
        self.turned: dict[float, tuple[Any, NDArray[np.float64]]] = {}

    def at(self, turn: float) -> tuple[Any, NDArray[np.float64]]:
        if turn not in self.turned:
            image, back = turned_image(self.image, turn)
            parts: Any = pieces(image, self.longest)
            if self.describer is not None:
                parts = [(self.describer.describe(*part), start) for part, start in parts]
            elif len(self.turned) > 8:  # the turn of each sheet: only a few come back
                self.turned.clear()
            self.turned[turn] = (parts, back)
        return self.turned[turn]


@dataclass(frozen=True)
class Seen:
    """A sheet: its image, or what the describer said of it."""

    shape: tuple[int, int]
    image: Image | None = None
    arrays: Arrays | None = None


def pairs(given: Given, query: Query, sheet: Seen, turn: float) -> tuple[Any, Any, Any]:
    """The matches of every piece, in the pixels of the turned mosaic and of the sheet; one
    pixel of the mosaic counts once, though two pieces show it."""
    parts, back = query.at(turn)
    a, b = [np.zeros((0, 2))], [np.zeros((0, 2))]
    for part, start in parts:
        if query.describer is not None and sheet.arrays is not None:
            p, q = query.describer.match_described(part, sheet.arrays)
        else:
            if sheet.image is None:
                raise ValueError("a folha não tem imagem para este casador")
            p, q, _, _ = given.matcher.match(part[0], part[1], *sheet.image)
        a.append(np.asarray(p, np.float64).reshape(-1, 2) + start)
        b.append(np.asarray(q, np.float64).reshape(-1, 2))
    first, second = np.concatenate(a), np.concatenate(b)
    if len(parts) > 1:
        _, kept = np.unique(np.round(first), axis=0, return_index=True)
        first, second = first[np.sort(kept)], second[np.sort(kept)]
    return first, second, back
