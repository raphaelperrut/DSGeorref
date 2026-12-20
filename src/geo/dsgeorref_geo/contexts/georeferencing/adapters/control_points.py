"""The coordinate spaces of the typed GCPs, by pyproj (EPIC-063, ADR-070 D4, ADR-041, REQ-CRS-001).

The domain declares the spaces and keeps the chain of transformations; this adapter says what
a CRS's axes and unit are, carries reference coordinates to the derived spaces (`always_xy`,
double precision) and checks a document again: its derived coordinates against a fresh
transformation, the way back from each derived space to the reference, and pixel -> reference
-> pixel through the candidate's homography.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import numpy as np
from pyproj import CRS, Transformer

from ..domain.control_points import (
    DERIVED,
    FIXED,
    ControlPointError,
    Project,
    Space,
    from_selection,
    parse_control_points,
)
from ..domain.control_points.spaces import XY

DEFAULT_TARGET = "EPSG:4674"  # SIRGAS 2000: the CRS of the delivered product


def space(name: str, crs: str) -> Space:
    """A CRS's declared axis order and unit, as `always_xy` reads it."""
    parsed = CRS.from_user_input(crs)
    if parsed.is_geographic:
        return Space(name, crs, "longitude_latitude", "degree")
    units = {axis.unit_name for axis in parsed.axis_info}
    if units != {"metre"}:
        raise ControlPointError(f"{crs}: eixos em {sorted(units)}, não em metros")
    return Space(name, crs, "easting_northing", "metre")


def spaces(reference_crs: str, target_crs: str) -> dict[str, Space]:
    return {
        "pixel": Space("pixel", None, "column_row", "pixel"),
        "reference": space("reference", reference_crs),
        "target": space("target", target_crs),
        **{name: Space(name, *FIXED[name]) for name in FIXED},
    }


def _transformers(found: Mapping[str, Space]) -> dict[str, Transformer]:
    source = str(found["reference"].crs)
    return {name: Transformer.from_crs(source, str(found[name].crs), always_xy=True)
            for name in DERIVED}  # fmt: skip


def projector(found: Mapping[str, Space]) -> tuple[Project, list[dict[str, Any]]]:
    """The reference -> derived carrier and the recorded steps of the chain."""
    carriers = _transformers(found)

    def project(name: str, points: Sequence[XY]) -> list[XY]:
        if not points:
            return []
        xs, ys = carriers[name].transform([p[0] for p in points], [p[1] for p in points])
        return [(float(x), float(y)) for x, y in zip(xs, ys, strict=True)]

    steps = [{"from": "reference", "to": name, "method": "pyproj",
              "operation": carriers[name].definition} for name in DERIVED]  # fmt: skip
    return project, steps


def build(selection: Mapping[str, Any], candidate: Mapping[str, Any], shas: Mapping[str, str],
          target_crs: str, by: str) -> dict[str, Any]:  # fmt: skip
    """Version 1 from a pair's selection and candidate. `shas`: candidate and selection."""
    if candidate["target"]["pixel_space"] != "target_pixel_corner_origin":
        raise ControlPointError("candidato com outro espaço de pixel")
    found = spaces(str(candidate["reference"]["crs"]), target_crs)
    project, steps = projector(found)
    head = {"created_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
            "created_by": by,
            "provenance": {"origin": "automatic_selection",
                           "candidate_sha256": shas["candidate"],
                           "selection_sha256": shas["selection"],
                           "profile": candidate.get("profile"),
                           "photo_sha256": candidate["target"]["sha256"],
                           "reference_sha256": candidate["reference"]["sha256"]}}  # fmt: skip
    first = {"from": "pixel", "to": "reference", "method": "homography",
             "candidate_sha256": shas["candidate"]}  # fmt: skip
    return from_selection(selection, head, found, [first, *steps], project)


def _homography(points: Sequence[XY], matrix: Any) -> list[XY]:
    h = np.asarray(matrix, dtype=np.float64)
    ones = np.column_stack([np.asarray(points, dtype=np.float64), np.ones(len(points))])
    out = ones @ h.T
    return [(float(x / w), float(y / w)) for x, y, w in out]


def roundtrip(document: Any, homography: Any) -> dict[str, float]:
    """The largest disagreement of each step, checked again (REQ-CRS-001):
    - `<space>`: a stored derived coordinate against a fresh transformation (its unit);
    - `<space>_back_m`: derived -> reference, in metres;
    - `pixel_back_px`: pixel -> reference -> pixel through the homography, in pixels."""
    cps = parse_control_points(document)
    if not cps.points:
        return {}
    project, _ = projector(cps.spaces)
    references = [p.reference for p in cps.points]
    ref = np.asarray(references)
    errors: dict[str, float] = {}
    back = {n: Transformer.from_crs(str(cps.spaces[n].crs), str(cps.spaces["reference"].crs),
                                    always_xy=True) for n in DERIVED}  # fmt: skip
    for name in DERIVED:
        fresh = np.asarray(project(name, references))
        stored = np.asarray([p.derived[name] for p in cps.points])
        errors[name] = float(np.max(np.abs(fresh - stored)))
        xs, ys = back[name].transform(stored[:, 0], stored[:, 1])
        gap = np.hypot(np.asarray(xs) - ref[:, 0], np.asarray(ys) - ref[:, 1])
        errors[f"{name}_back_m"] = float(np.max(gap))
    pixels = [p.pixel for p in cps.points]
    there = _homography(pixels, homography)
    again = _homography(there, np.linalg.inv(np.asarray(homography, dtype=np.float64)))
    errors["pixel_back_px"] = float(np.max(np.hypot(*(np.asarray(again) - pixels).T)))
    return errors
