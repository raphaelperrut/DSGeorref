"""The first version of a pair's GCPs, from the selection of EPIC-052 (ADR-070 D1-D5).

Every correspondence of the selection becomes a point: the used ones `used` (change
`selected`), the discarded ones `discarded` with the selection's reason. The two measured
coordinates come as the selection wrote them; the derived ones from the injected `Project`.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from .document import ControlPoints, control_points_document, parse_control_points
from .errors import ControlPointError
from .model import Point, automatic_id
from .spaces import DERIVED, XY, Project, Space, xy


def derive(project: Project, references: Sequence[XY]) -> list[dict[str, XY]]:
    """Each point's derived coordinates (target, discovery, display)."""
    carried = {name: project(name, references) for name in DERIVED}
    if any(len(values) != len(references) for values in carried.values()):
        raise ControlPointError("projeção devolveu outro número de pontos")
    return [{name: carried[name][i] for name in DERIVED} for i in range(len(references))]


def _columns(selection: Mapping[str, Any], part: str) -> list[tuple[XY, XY, Any, Any]]:
    block = selection[part]
    extra = block["cell"] if part == "used" else block["reason"]
    rows = zip(block["target_px"], block["reference_xy"], block["residual_m"], extra,
               strict=True)  # fmt: skip
    return [(xy(p, "pixel"), xy(r, "reference"), res, e) for p, r, res, e in rows]


def from_selection(selection: Mapping[str, Any], head: Mapping[str, Any],
                   spaces: Mapping[str, Space], transforms: list[dict[str, Any]],
                   project: Project) -> dict[str, Any]:  # fmt: skip
    """`head`: created_at, created_by, provenance (origin automatic_selection). The document of
    version 1. SIFT gives one place two features when it has two orientations: matched twice,
    it is still one point, and the used one stays."""
    set_id = str(selection["pair_id"])
    rows = [(r, "used", None) for r in _columns(selection, "used")]
    rows += [(r, "discarded", r[3]) for r in _columns(selection, "discarded")]
    once: dict[str, Any] = {}
    for row in rows:
        once.setdefault(automatic_id(set_id, row[0][0], row[0][1]), row)
    derived = derive(project, [r[0][1] for r in once.values()])
    points = []
    for (pid, (measured, state, reason)), extra in zip(once.items(), derived, strict=True):
        pixel, reference, residual, _ = measured
        change = "selected" if state == "used" else "discarded"
        res = None if residual is None else float(residual)
        points.append(Point(pid, "automatic", state, reason,
                            pixel, reference, extra, res, ((1, change),)))  # fmt: skip
    target = selection["target"]
    cps = ControlPoints(set_id, 1, None, dict(head), dict(spaces),
                        (int(target["width"]), int(target["height"])), transforms,
                        tuple(points))  # fmt: skip
    document = control_points_document(cps)
    parse_control_points(document)  # what is written is what can be read (fail-closed)
    return document
