"""Doing a delivered photo again and saying how alike it is (EPIC-049 Lote 2, ADR-090 D4 to D6,
REQ-PROV-001, REQ-SDR-004).

Two levels. `image`: the GeoTIFF again, from the matching that was kept; nothing in it is left to
chance, so the file has to be the same. `matching`: the points again, by the AI, which says of
itself that it may vary; what counts is how far, in metres, it takes the photo.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .records import CorpusError

PACKAGE_VERSION, REPORT_VERSION, PROFILE_VERSION = "1.0.0", "1.0.0", "1.0.0"
IMAGE, MATCHING = "image", "matching"
IDENTICAL, SAME_PIXELS, CLOSE = "identical", "same_pixels", "close"
DIFFERENT, NOT_DONE = "different", "not_done"
CLASSES = {
    IMAGE: (IDENTICAL, SAME_PIXELS, DIFFERENT, NOT_DONE),
    MATCHING: (IDENTICAL, CLOSE, DIFFERENT, NOT_DONE),
}
SAMPLES = 21  # along each side of the photo
NAME = re.compile(r"(?!.*\.\.)[A-Za-z0-9][^\\:*?\"<>|\x00-\x1f]*")
HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ReproductionProfile:
    profile_id: str
    close_max_m: float
    accepted: Mapping[str, tuple[str, ...]]

    def holds(self, level: str, found: str) -> bool:
        return found in self.accepted[level]


def parse_reproduction_profile(document: Any) -> ReproductionProfile:
    where = "perfil da reprodução"
    keys = {"schema_version", "profile_id", "provisional", "note", "close_max_m", "accepted"}
    if not isinstance(document, dict) or set(document) != keys:
        raise CorpusError(f"{where}: chaves {', '.join(sorted(keys))}")
    limit, accepted = document["close_max_m"], document["accepted"]
    if document["schema_version"] != PROFILE_VERSION:
        raise CorpusError(f"{where}: schema_version deve ser {PROFILE_VERSION}")
    if isinstance(limit, bool) or not isinstance(limit, int | float) or not 0 < limit <= 1000:
        raise CorpusError(f"{where}: close_max_m entre 0 e 1000")
    if not isinstance(accepted, dict) or set(accepted) != set(CLASSES):
        raise CorpusError(f"{where}: accepted diz o que serve em {' e '.join(CLASSES)}")
    for level, classes in accepted.items():
        if not classes or not set(classes) <= set(CLASSES[level]) - {DIFFERENT, NOT_DONE}:
            raise CorpusError(f"{where}: accepted.{level} fora das classes que servem")
    told = {level: tuple(classes) for level, classes in accepted.items()}
    return ReproductionProfile(str(document["profile_id"]), float(limit), told)


def parse_package(document: Any) -> dict[str, Any]:
    """The `reproducao.json` of a package; its names never lead out of it."""
    where = "pacote de reprodução"
    if not isinstance(document, dict) or document.get("schema_version") != PACKAGE_VERSION:
        raise CorpusError(f"{where}: schema_version deve ser {PACKAGE_VERSION}")
    try:
        for file in document["files"]:
            if not NAME.fullmatch(file["name"]) or not HEX64.fullmatch(file["sha256"]):
                raise CorpusError(f"{where}: nome ou SHA-256 fora do formato: {file['name']}")
        attempts = {a["id"] for a in document["attempts"]}
        names = [p["name"] for p in document["photos"]]
        if any(p["attempt"] not in attempts for p in document["photos"]):
            raise CorpusError(f"{where}: foto de uma tentativa que não está nele")
    except (KeyError, TypeError) as error:
        raise CorpusError(f"{where}: {error!r}") from error
    if len(set(names)) != len(names) or not names:
        raise CorpusError(f"{where}: sem fotos, ou com uma foto repetida")
    return document


def _places(homography: Sequence[Sequence[float]], size: tuple[int, int]) -> NDArray[np.float64]:
    xs, ys = (np.linspace(0, side, SAMPLES) for side in size)
    grid = np.stack(np.meshgrid(xs, ys), axis=-1).reshape(-1, 2)
    points = np.column_stack([grid, np.ones(len(grid))]) @ np.asarray(homography, dtype=float).T
    return np.asarray(points[:, :2] / points[:, 2:], dtype=float)


def compared(
    before: Mapping[str, Any], after: Mapping[str, Any], profile: ReproductionProfile
) -> dict[str, Any]:
    """Two candidates of the same photo over the same scene: how far apart they put it."""
    if after["status"] != "estimated" or before["status"] != "estimated":
        failure = after["failure"] or before["failure"] or {}
        return {"class": DIFFERENT, "why": failure.get("code"), "median_m": None, "p95_m": None}
    if before["reference"]["crs"] != after["reference"]["crs"]:
        return {"class": DIFFERENT, "why": "other_crs", "median_m": None, "p95_m": None}
    size = (int(before["target"]["width"]), int(before["target"]["height"]))
    one, other = (_places(c["homography"], size) for c in (before, after))
    far = np.hypot(*(one - other).T)
    median, most = float(np.median(far)), float(np.percentile(far, 95))
    same = before["homography"] == after["homography"]
    found = IDENTICAL if same else CLOSE if most <= profile.close_max_m else DIFFERENT
    return {"class": found, "why": None, "median_m": round(median, 3), "p95_m": round(most, 3)}


def environment(recorded: Mapping[str, str], now: Mapping[str, str]) -> dict[str, Any]:
    """The libraries and the program that made it, and what is another here."""
    changed = {
        name: {"then": recorded.get(name), "now": now.get(name)}
        for name in sorted({*recorded, *now})
        if recorded.get(name) != now.get(name)
    }
    return {"recorded": dict(recorded), "changed": changed}
