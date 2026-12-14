"""The sources of `ops provisional-components` that read files (EPIC-054 Lote 2): the
marginal metadata of a folder and the visual similarity of thumbnails. A file or a photo
that cannot be read is set aside with its reason; the rest goes on."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import cv2
from rasterio.errors import RasterioError

from dsgeorref_geo.contexts.georeferencing.domain.homography.errors import GeoreferencingError
from dsgeorref_geo.contexts.georeferencing.domain.marginal import document as marginal
from dsgeorref_geo.contexts.reference_discovery.adapters.thumbnails import Thumbnails
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from ...domain import sgv
from .checking import load


def _versions(folder: Path, problems: list[str]) -> dict[str, list[tuple[str, Any]]]:
    """Every marginal-metadata document of the folder, by photo: (its SHA-256, parsed)."""
    found: dict[str, list[tuple[str, Any]]] = {}
    for path in sorted(folder.glob("*.json")):
        try:
            raw = load(path, "metadados")
            parsed = marginal.parse_metadata(raw)
        except (ValueError, GeoreferencingError) as error:
            problems.append(f"metadados ignorados: {path.name}: {error}")
            continue
        found.setdefault(parsed.photo_sha256, []).append((sgv.digest(raw), parsed))
    return found


def readings_of(
    folder: Path | None,
    by_sha: Mapping[str, list[str]],
    profile: pc.ComponentsProfile,
    problems: list[str],
) -> dict[str, dict[str, pc.Reading]]:
    """The newest version of each photo's metadata (the one no other version names as its
    parent), its fields not rejected, with a value and the profile's confidence; `by_sha`:
    the asset ids of each photo SHA-256."""
    if folder is None:
        return {}
    readings: dict[str, dict[str, pc.Reading]] = {}
    for photo, versions in _versions(folder, problems).items():
        parents = {v.parent_sha256 for _, v in versions}
        newest = [v for sha, v in versions if sha not in parents]
        if photo not in by_sha or len(newest) != 1:
            why = "foto fora do corpus" if photo not in by_sha else "versões sem uma só ponta"
            problems.append(f"metadados ignorados da foto {photo[:12]}: {why}")
            continue
        usable = {
            e.name: pc.Reading(pc.comparable(e.name, e.value), e.confidence)
            for e in newest[0].entries
            if e.name != "free_text" and e.status != "rejected" and e.value is not None
            and e.confidence >= profile.min_metadata_confidence
        }  # fmt: skip
        for asset in by_sha[photo]:  # the same photo may be more than one asset
            readings[asset] = usable
    return readings


def visual_source(
    files: dict[str, Path], size: int, problems: list[str]
) -> Callable[[str, str], float]:
    thumbnails, failed = Thumbnails(files, size), set[str]()

    def similarity(a: str, b: str) -> float:
        try:
            return thumbnails.similarity(a, b)
        except (OSError, ValueError, RasterioError, cv2.error) as error:  # never stops the lot
            for node in (a, b):
                if node not in failed and node not in thumbnails.cache:
                    failed.add(node)
                    problems.append(f"miniatura ilegível: {node}: {type(error).__name__}")
            return 0.0

    return similarity
