"""A version of the typed ground control points of one pair (EPIC-063, ADR-070 D1-D3, D5).

Each point has a stable id, its origin (`automatic`: the selection of EPIC-052; `operator`:
added by a person), its state in this version and the history of its changes:

- `used`: a GCP of the set;
- `discarded`: set aside by the selection, with its reason (`estimator_outlier`,
  `high_residual`, `cell_quota`, `too_close`);
- `rejected`: taken out by the operator, with the operator's reason;
- `withdrawn`: a point the operator had added and then took back (terminal).

The id of an automatic point comes from its pair and its two measured coordinates; the id of
an operator's point from its pair, its version and its order. An id never changes, also when
the operator moves the point.
"""

import hashlib
from dataclasses import dataclass

from .spaces import XY

STATES = ("used", "discarded", "rejected", "withdrawn")
ORIGINS = ("automatic", "operator")
SELECTION_REASONS = ("estimator_outlier", "high_residual", "cell_quota", "too_close")
CHANGES = ("selected", "discarded", "moved", "rejected", "reinstated", "added", "withdrawn")
ORIGINS_OF_SET = ("automatic_selection", "operator_import")


@dataclass(frozen=True)
class Point:
    point_id: str
    origin: str
    state: str
    reason: str | None
    pixel: XY
    reference: XY
    derived: dict[str, XY]  # target, discovery, display
    residual_m: float | None
    history: tuple[tuple[int, str], ...]  # (version, change)


def point_id(set_id: str, key: str) -> str:
    return "gcp-" + hashlib.sha256(f"{set_id}|{key}".encode()).hexdigest()[:16]


def automatic_id(set_id: str, pixel: XY, reference: XY) -> str:
    return point_id(set_id, f"{pixel[0]!r},{pixel[1]!r}|{reference[0]!r},{reference[1]!r}")


def operator_id(set_id: str, version: int, order: int) -> str:
    return point_id(set_id, f"operator|{version}|{order}")
