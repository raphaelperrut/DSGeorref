"""How far the search for the place of a lot is, sheet by sheet (EPIC-113 Lote 6, ADR-084).

The search writes a line for each MI 1:100,000 sheet it finishes. This reads those lines, while
it runs or after, and says which sheets were seen and how many points agreed in each. What it
shows is not a result: only the verifier of the mosaic says where a lot falls.
"""

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

SEARCHES = "onde/buscas"
WIDE, LAST = "*-brasil/cache/*.jsonl", "*/cache/*.jsonl"
RING = 2  # how far from the sheet a person named the search goes first (lote-nacional.ps1)
UNSEEN = -1
Grid = Mapping[str, tuple[int, int]]  # by sheet, in half degrees


@lru_cache(maxsize=8)
def _points(path: Path, _changed: int, _size: int) -> dict[str, int]:
    """By sheet, the points that agreed; the line still being written is left for later."""
    found: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").split("\n")[:-1]:
        row = json.loads(line)
        found[str(row["mi"])] = int(row["inliers"])
    return found


def _read(path: Path) -> dict[str, int]:
    try:
        info = path.stat()
        return _points(path, info.st_mtime_ns, info.st_size)
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _wanted(grid: Grid, region: Sequence[str]) -> set[str]:
    """The sheets of the search: all, or the ones around where a person said the photos are."""
    seeds = [grid[mi] for mi in region if mi in grid]
    if not seeds:
        return set(grid)
    return {
        mi
        for mi, (x, y) in grid.items()
        if any(max(abs(x - a), abs(y - b)) <= RING for a, b in seeds)
    }


def search(output: Path, grid: Grid, region: Sequence[str]) -> dict[str, Any] | None:
    """None before the search begins. The first matcher sees every sheet, the second only the
    best ones: the one that saw more is what the picture shows."""
    folder = output / SEARCHES
    files = [*folder.glob(WIDE)] or [*folder.glob(LAST)]
    seen = max((_read(path) for path in files), key=len, default={})
    if not files:
        return None
    # the place a person named was not the one: the whole country was searched after it
    around = region if not (output / "onde/buscas-na-regiao").exists() else ()
    wanted = sorted(_wanted(grid, around) | (set(seen) & set(grid)))
    best = max(seen, key=lambda mi: seen[mi], default=None)
    return {
        "cells": [[*grid[mi], seen.get(mi, UNSEEN)] for mi in wanted],
        "sheets": wanted,
        "seen": len(seen),
        "total": len(wanted),
        "best": {"sheet": best, "points": seen[best]} if best and seen[best] else None,
    }
