"""What the joint adjustment to the ground answers (EPIC-099, ADR-076 D2-D4, REQ-ANC-002,
REQ-ANC-003, REQ-ANC-004): the profile, the state of each part, and the photos to look for
again. The adjustment is only a start: it never makes, replaces or accepts a photo.

States: a component is `split` when it did not close and was adjusted in parts; a part (or a
component that closed) is `anchored`, with enough photos that hold it; `partial`, with fewer,
or with readings alone; or `unanchored`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import Any

from .profile import MosaicError

ANCHORING_PROFILE_VERSION = "1.0.0"
ANCHORED_VERSION = "1.0.0"
LIMITS = {
    "cells": (2, 10),
    "sigma_accepted_m": (0.1, 1000.0),
    "sigma_reviewable_m": (0.1, 1000.0),
    "sigma_operator_m": (0.1, 1000.0),
    "sigma_overlap_px": (0.1, 100.0),
    "shape_ratio": (0.001, 1.0),
    "tilt_ratio": (0.001, 1.0),
    "max_sigmas": (1.0, 20.0),
    "max_bend_sigmas": (0.5, 20.0),
    "min_anchored_photos": (1, 50),
    "max_uncertainty_m": (1.0, 20_000.0),
}


@dataclass(frozen=True)
class AnchoringProfile:
    profile_id: str
    cells: int
    sigma_accepted_m: float
    sigma_reviewable_m: float
    sigma_operator_m: float
    sigma_overlap_px: float
    shape_ratio: float
    tilt_ratio: float
    max_sigmas: float
    max_bend_sigmas: float
    min_anchored_photos: int
    max_uncertainty_m: float

    def sigma(self, kind: str) -> float:
        return float(getattr(self, f"sigma_{kind}_m"))


def parse_anchoring_profile(document: Any) -> AnchoringProfile:
    where = "perfil da ancoragem"
    keys = {"schema_version", "profile_id", *LIMITS}
    if not keys <= set(document) or set(document) - keys - {"provisional", "note"}:
        raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != ANCHORING_PROFILE_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {ANCHORING_PROFILE_VERSION}")
    whole = {f.name for f in fields(AnchoringProfile) if f.type is int}
    for name, (low, high) in LIMITS.items():
        value = document[name]
        kinds = int if name in whole else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise MosaicError(f"{where}: {name} entre {low} e {high}")
    return AnchoringProfile(str(document["profile_id"]), **{k: document[k] for k in LIMITS})


def state(holding: int, readings: int, needed: int) -> str:
    """The state of a part, by how many of its photos hold it and how many are only read."""
    if holding >= needed:
        return "anchored"
    return "partial" if holding or readings else "unanchored"


def suggestions(
    unsettled: Sequence[str], placed: Mapping[str, Mapping[str, Any]], limit_m: float
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Where to look again for each photo without a file, or that disagrees with its
    neighbours, and why the others get no answer. A photo that is settled is never here."""
    found, left = [], []
    for name in sorted(unsettled):
        row = placed.get(name)
        if row is None:
            left.append({"name": name, "reason": "no_anchor"})
        elif row["uncertainty_m"] > limit_m:
            left.append({"name": name, "reason": "too_uncertain"})
        else:
            found.append({"name": name, **row})
    return found, left
