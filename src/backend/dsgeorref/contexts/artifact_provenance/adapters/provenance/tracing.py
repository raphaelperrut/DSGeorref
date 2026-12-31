"""From a GeoTIFF back to the matching that placed it (EPIC-049, ADR-090 D1).

The provenance of a render names the matching by the id of its set and the SHA-256 of the
candidate. The same id is written once for each matcher that tried the pair, so it is the SHA-256
that says which one it was. Nothing here is written.
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

WRITTEN = "*/proveniencia*/provenance/*.json"  # in each round of a cascade
RENDER, MATCHING = "_georref.provenance.json", "_georref.matching.provenance.json"


def read(path: Path) -> dict[str, Any] | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


class Matchings:
    """The provenance of every matching of a lot, found by name and read when asked for."""

    def __init__(self, cascades: Iterable[Path]) -> None:
        self.paths: dict[str, list[Path]] = {}
        for cascade in cascades:
            for path in sorted(cascade.glob(WRITTEN)):
                self.paths.setdefault(path.stem, []).append(path)

    def of(self, render: Mapping[str, Any]) -> Path | None:
        """The file that describes the matching of this render; None when nobody wrote it."""
        try:
            candidate = next(i for i in render["inputs"] if i["role"] == "candidate")
            for path in self.paths.get(candidate["origin"]["id"], ()):
                items = (read(path) or {}).get("artifact_set", {}).get("items", [])
                if any(i["sha256"] == candidate["sha256"] for i in items):
                    return path
        except (KeyError, TypeError, StopIteration):
            pass
        return None


def beside(final: Path, cascade: Path) -> list[tuple[str, Path]]:
    """The matching of each GeoTIFF of a delivery, called as it goes in the output folder."""
    written, found = Matchings({cascade, *cascade.parent.glob("cascata*")}), []
    for path in sorted(final.glob(f"*{RENDER}")):
        if source := written.of(read(path) or {}):
            found.append((path.name.removesuffix(RENDER) + MATCHING, source))
    return found
