"""Writes the lines of the country and of the states that the search map of the screens draws.

From `estados.json` (Natural Earth, public domain), in half degrees with the north up, the unit of
that map. A line two states share is written once. Run it again only if `estados.json` changes:
python tools/make_state_lines.py
"""

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STATES = ROOT / "src/geo/dsgeorref_geo/contexts/reference_discovery/data/estados.json"
OUT = ROOT / "src/frontend/src/contexts/job_orchestration/features/lotes/state-lines.ts"
TOLERANCE = 4.0  # hundredths of a degree: a third of a pixel on a large screen
SMALLEST = 12  # a ring of fewer points is an islet
Point = tuple[int, int]


def _links(rings: list[list[Point]]) -> dict[frozenset[Point], int]:
    """How many states have each stretch between two points."""
    found: dict[frozenset[Point], int] = defaultdict(int)
    for ring in rings:
        for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
            if a != b:
                found[frozenset((a, b))] += 1
    return found


def _chains(links: list[frozenset[Point]]) -> list[list[Point]]:
    """The stretches joined into lines, each from a corner of three states or more to the next."""
    beside: dict[Point, list[Point]] = defaultdict(list)
    for a, b in map(tuple, links):
        beside[a].append(b)
        beside[b].append(a)
    left, chains = set(links), []
    corners = [p for p, near in beside.items() if len(near) != 2]
    for start in [*corners, *beside]:
        for step in beside[start]:
            chain, here = [start], step
            while frozenset((chain[-1], here)) in left:
                left.discard(frozenset((chain[-1], here)))
                chain.append(here)
                if len(beside[here]) != 2:
                    break
                here = next((p for p in beside[here] if p != chain[-2]), chain[-2])
            if len(chain) > 1:
                chains.append(chain)
    return chains


def _path(chains: list[list[Point]]) -> str:
    said = []
    for chain in chains:
        points = np.array(chain, np.int32).reshape(-1, 1, 2)
        kept = cv2.approxPolyDP(points, TOLERANCE, False).reshape(-1, 2)
        drawn = [f"{x / 50:g} {-y / 50:g}" for x, y in kept.tolist()]
        said.append("M" + "L".join(drawn))
    return "".join(said)


def lines(states: list[dict[str, Any]]) -> tuple[str, str]:
    """(the country, the borders between states) as paths of SVG."""
    rings = [[(x, y) for x, y in r] for s in states for r in s["aneis"] if len(r) >= SMALLEST]
    links = _links(rings)
    return (
        _path(_chains([k for k, n in links.items() if n == 1])),
        _path(_chains([k for k, n in links.items() if n > 1])),
    )


def text() -> str:
    country, states = lines(json.loads(STATES.read_text(encoding="utf-8")))
    return (
        "/** Made by tools/make_state_lines.py from Natural Earth (public domain). */\n"
        f'export const COUNTRY = "{country}";\nexport const STATES = "{states}";\n'
    )


if __name__ == "__main__":
    OUT.write_text(text(), encoding="utf-8")
