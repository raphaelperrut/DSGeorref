"""The `ground-control-points` 1.0.0 document: written, read fail-closed (EPIC-063, ADR-070)."""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .errors import ControlPointError
from .model import ORIGINS, ORIGINS_OF_SET, SELECTION_REASONS, STATES, Point
from .spaces import DERIVED, SPACES, Space, parse_space, space_document, xy

SCHEMA_VERSION = "1.0.0"
HEX64 = re.compile(r"^[a-f0-9]{64}$")
POINT_ID = re.compile(r"^gcp-[a-f0-9]{16}$")
KEYS = {"schema_version", "set_id", "version", "previous_sha256", "created_at", "created_by",
        "provenance", "spaces", "transforms", "points", "summary"}  # fmt: skip


@dataclass(frozen=True)
class ControlPoints:
    set_id: str
    version: int
    previous_sha256: str | None
    head: dict[str, Any]  # created_at, created_by, provenance
    spaces: dict[str, Space]
    pixel_size: tuple[int, int]  # width, height of the photo
    transforms: list[dict[str, Any]]
    points: tuple[Point, ...]


def summary(points: Sequence[Point]) -> dict[str, Any]:
    reasons = [p.reason for p in points if p.state == "discarded"]
    return {
        "points": len(points),
        **{state: sum(p.state == state for p in points) for state in STATES},
        "operator": sum(p.origin == "operator" for p in points),
        "by_reason": {r: reasons.count(r) for r in SELECTION_REASONS},
    }


def _point_document(point: Point) -> dict[str, Any]:
    return {
        "point_id": point.point_id, "origin": point.origin, "state": point.state,
        "reason": point.reason, "pixel": list(point.pixel), "reference": list(point.reference),
        **{name: list(point.derived[name]) for name in DERIVED},
        "residual_m": point.residual_m,
        "history": [{"version": v, "change": c} for v, c in point.history],
    }  # fmt: skip


def control_points_document(cps: ControlPoints) -> dict[str, Any]:
    spaces = {name: space_document(cps.spaces[name]) for name in SPACES}
    spaces["pixel"] |= {"convention": "target_pixel_corner_origin",
                        "width": cps.pixel_size[0], "height": cps.pixel_size[1]}  # fmt: skip
    return {
        "schema_version": SCHEMA_VERSION, "set_id": cps.set_id, "version": cps.version,
        "previous_sha256": cps.previous_sha256, **cps.head, "spaces": spaces,
        "transforms": cps.transforms, "points": [_point_document(p) for p in cps.points],
        "summary": summary(cps.points),
    }  # fmt: skip


def _reason(state: str, origin: str, reason: Any) -> str | None:
    if state == "discarded":
        if origin != "automatic" or reason not in SELECTION_REASONS:
            raise ControlPointError("descartado: só automático, com o motivo da seleção")
        return str(reason)
    if state == "rejected":
        if not isinstance(reason, str) or not reason.strip():
            raise ControlPointError("rejeitado: com o motivo do operador")
        return reason
    if state not in ("used", "withdrawn") or reason is not None:
        raise ControlPointError(f"estado {state}: sem motivo")
    if state == "withdrawn" and origin != "operator":
        raise ControlPointError("retirado: só ponto do operador")
    return None


def _history(document: Any, version: int) -> tuple[tuple[int, str], ...]:
    if not isinstance(document, list) or not document:
        raise ControlPointError("histórico do ponto vazio")
    history = tuple((int(h["version"]), str(h["change"])) for h in document)
    versions = [v for v, _ in history]
    if versions != sorted(set(versions)) or not 1 <= versions[0] <= versions[-1] <= version:
        raise ControlPointError("histórico do ponto fora de ordem")
    return history


def _point(document: Any, version: int) -> Point:
    if not isinstance(document, Mapping):
        raise ControlPointError("ponto: objeto")
    origin, state = document.get("origin"), document.get("state")
    if origin not in ORIGINS or state not in STATES:
        raise ControlPointError(f"ponto: origem {origin} ou estado {state}")
    if not POINT_ID.match(str(document.get("point_id"))):
        raise ControlPointError("ponto: point_id gcp-<16 hex>")
    residual = document.get("residual_m")
    if residual is not None and (not isinstance(residual, (int, float)) or residual < 0
                                 or not math.isfinite(residual)):  # fmt: skip
        raise ControlPointError("ponto: residual_m >= 0 ou null")
    return Point(str(document["point_id"]), str(origin), str(state),
                 _reason(str(state), str(origin), document.get("reason")),
                 xy(document.get("pixel"), "pixel"), xy(document.get("reference"), "reference"),
                 {n: xy(document.get(n), n) for n in DERIVED},
                 None if residual is None else float(residual),
                 _history(document.get("history"), version))  # fmt: skip


def _head(document: Mapping[str, Any]) -> tuple[int, str | None]:
    if set(document) != KEYS or document["schema_version"] != SCHEMA_VERSION:
        raise ControlPointError(f"ground-control-points {SCHEMA_VERSION}: campos esperados")
    version, previous = document["version"], document["previous_sha256"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ControlPointError("version >= 1")
    if (version == 1) != (previous is None) or (previous and not HEX64.match(str(previous))):
        raise ControlPointError("previous_sha256: null na versão 1, sha256 depois")
    _provenance(document["provenance"])
    if not str(document["created_by"]).strip() or "T" not in str(document["created_at"]):
        raise ControlPointError("created_by e created_at (ISO 8601)")
    return version, previous


def _provenance(provenance: Any) -> None:
    """origin, the candidate the points belong to (its homography is pixel -> reference)."""
    if not isinstance(provenance, Mapping) or provenance.get("origin") not in ORIGINS_OF_SET:
        raise ControlPointError("provenance.origin: automatic_selection ou operator_import")
    if not HEX64.match(str(provenance.get("candidate_sha256"))):
        raise ControlPointError("provenance.candidate_sha256")


def _pixel_size(document: Any) -> tuple[int, int]:
    size = (document.get("width"), document.get("height"))
    if document.get("convention") != "target_pixel_corner_origin" or not all(
        isinstance(v, int) and v > 0 for v in size
    ):
        raise ControlPointError("espaço pixel: convenção e tamanho da foto")
    return int(size[0]), int(size[1])


def _transforms(document: Any) -> list[dict[str, Any]]:
    """The chain: pixel -> reference by the candidate's homography, reference -> each derived
    space by a recorded operation."""
    expected = [("pixel", "reference"), *(("reference", n) for n in DERIVED)]
    if not isinstance(document, list) or [(t.get("from"), t.get("to")) for t in document
                                          if isinstance(t, Mapping)] != expected:  # fmt: skip
        raise ControlPointError("transforms: pixel->reference e reference->derivados")
    if document[0].get("method") != "homography" or not all(
        t.get("method") == "pyproj" and str(t.get("operation", "")).strip() for t in document[1:]
    ):
        raise ControlPointError("transforms: homografia e operações pyproj gravadas")
    return [dict(t) for t in document]


def parse_control_points(document: Any) -> ControlPoints:
    """Fail-closed: every field, state, reason, history and the summary."""
    if not isinstance(document, Mapping):
        raise ControlPointError("ground-control-points: objeto")
    version, previous = _head(document)
    spaces = {name: parse_space(name, document["spaces"].get(name)) for name in SPACES}
    points = tuple(_point(p, version) for p in document["points"])
    if len({p.point_id for p in points}) != len(points):
        raise ControlPointError("point_id repetido")
    if document["summary"] != summary(points):
        raise ControlPointError("summary não confere com os pontos")
    head = {k: document[k] for k in ("created_at", "created_by", "provenance")}
    return ControlPoints(str(document["set_id"]), version, previous, head, spaces,
                         _pixel_size(document["spaces"]["pixel"]),
                         _transforms(document["transforms"]), points)  # fmt: skip
