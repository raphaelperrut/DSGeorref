"""A new version of a pair's GCPs, and the rule between two versions (EPIC-063, ADR-070 D2, D3).

A version is never edited: the operator's changes make the next one, with `previous_sha256`.
Allowed per point (anything else is refused):

- `moved`: a used point gets other measured coordinates (its derived ones follow);
- `rejected`: used -> rejected, with the operator's reason;
- `reinstated`: discarded or rejected -> used;
- `added`: a new operator point, used;
- `withdrawn`: an operator point, used -> withdrawn (terminal).

No point ever leaves the set; the measurement spaces, the candidate and the photo stay.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from .building import derive
from .document import control_points_document, parse_control_points
from .errors import ControlPointError
from .model import Point, operator_id
from .spaces import XY, Project, xy

STEPS = {  # change: (states it may come from, state it leads to)
    "moved": (("used",), "used"),
    "rejected": (("used",), "rejected"),
    "reinstated": (("discarded", "rejected"), "used"),
    "withdrawn": (("used",), "withdrawn"),
}


def _changed(point: Point, change: Mapping[str, Any], version: int) -> Point:
    kind = change.get("change")
    if kind not in STEPS or point.state not in STEPS[str(kind)][0]:
        raise ControlPointError(f"{point.point_id}: {kind} não vale de {point.state}")
    if kind == "withdrawn" and point.origin != "operator":
        raise ControlPointError(f"{point.point_id}: só ponto do operador é retirado")
    state = STEPS[str(kind)][1]
    reason = str(change.get("reason") or "").strip() or None if state == "rejected" else None
    if state == "rejected" and reason is None:
        raise ControlPointError(f"{point.point_id}: rejeitar exige o motivo")
    pixel, reference = point.pixel, point.reference
    if kind == "moved":
        pixel, reference = xy(change.get("pixel"), "pixel"), xy(change.get("reference"), "ref")
    return replace(point, state=state, reason=reason, pixel=pixel, reference=reference,
                   history=(*point.history, (version, str(kind))))  # fmt: skip


def next_version(earlier: Any, changes: Sequence[Mapping[str, Any]], head: Mapping[str, Any],
                 project: Project, previous_sha256: str) -> dict[str, Any]:  # fmt: skip
    """`changes`: {change, point_id, pixel, reference, reason}; `added` has no point_id."""
    cps = parse_control_points(earlier)
    version = cps.version + 1
    points = {p.point_id: p for p in cps.points}
    added: list[Point] = []
    for change in changes:
        if change.get("change") == "added":
            pixel, reference = xy(change.get("pixel"), "pixel"), xy(change.get("reference"), "r")
            new_id = operator_id(cps.set_id, version, len(added))
            added.append(Point(new_id, "operator", "used", None, pixel, reference, {}, None,
                               ((version, "added"),)))  # fmt: skip
        elif change.get("point_id") in points:
            pid = str(change["point_id"])
            points[pid] = _changed(points[pid], change, version)
        else:
            raise ControlPointError(f"ponto desconhecido: {change.get('point_id')}")
    every = [*points.values(), *added]
    for point, extra in zip(every, derive(project, [p.reference for p in every]), strict=True):
        every[every.index(point)] = replace(point, derived=extra)
    later = replace(cps, version=version, previous_sha256=previous_sha256, head=dict(head),
                    points=tuple(every))  # fmt: skip
    document = control_points_document(later)
    parse_control_points(document)
    return document


def check_versions(earlier: Any, later: Any, earlier_sha256: str) -> dict[str, list[str]]:
    """The rule between two versions; the points by change in the later one."""
    old, new = parse_control_points(earlier), parse_control_points(later)
    if (new.set_id, new.version, new.previous_sha256) != (old.set_id, old.version + 1,
                                                          earlier_sha256):  # fmt: skip
        raise ControlPointError("a versão nova não segue a anterior")
    if (new.spaces, new.pixel_size, new.transforms[0]) != (old.spaces, old.pixel_size,
                                                           old.transforms[0]):  # fmt: skip
        raise ControlPointError("espaços, foto ou candidato mudaram entre versões")
    before = {p.point_id: p for p in old.points}
    by_change: dict[str, list[str]] = {}
    for point in new.points:
        _step(before.pop(point.point_id, None), point, new.version, by_change)
    if before:
        raise ControlPointError(f"pontos sumiram: {sorted(before)}")
    return by_change


def _step(old: Point | None, new: Point, version: int, by_change: dict[str, list[str]]) -> None:
    last = new.history[-1]
    if old is None:
        if (new.origin, new.state, new.history) != ("operator", "used", ((version, "added"),)):
            raise ControlPointError(f"{new.point_id}: ponto novo só do operador, usado")
        by_change.setdefault("added", []).append(new.point_id)
        return
    if new.history[:-1] != old.history and new.history != old.history:
        raise ControlPointError(f"{new.point_id}: histórico reescrito")
    if new.history == old.history:
        same = (new.state, new.reason, new.pixel, new.reference)
        if same != (old.state, old.reason, old.pixel, old.reference):
            raise ControlPointError(f"{new.point_id}: mudou sem registrar no histórico")
        return
    kind = last[1]
    if last[0] != version or kind not in STEPS or old.state not in STEPS[kind][0]:
        raise ControlPointError(f"{new.point_id}: {kind} não vale de {old.state}")
    moved = (new.pixel, new.reference) != (old.pixel, old.reference)
    if new.state != STEPS[kind][1] or moved != (kind == "moved") or new.origin != old.origin:
        raise ControlPointError(f"{new.point_id}: {kind} incoerente")
    by_change.setdefault(kind, []).append(new.point_id)


def xy_list(values: Sequence[XY]) -> list[list[float]]:
    return [[x, y] for x, y in values]
