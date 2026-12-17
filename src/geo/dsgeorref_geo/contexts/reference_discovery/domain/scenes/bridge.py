"""The bridge of an old scene to the CBERS-4A of the lot (EPIC-059 Lote 6a, ADR-068 D11-D15).

Every reference that is not the CBERS-4A is matched to it first, satellite to satellite, by
the standard initial flow only (matching, homography, SGV: no neighbours, graph, mosaic or
other source, no orthorectification), and only then stands for the photos:
- the CBERS-4A is cut around the scene's approximate position (its grid, or the control
  points of a level 1A scene), grown by the recipe's `bridge.buffer_m` (D12);
- the scene is accepted only when the SGV accepts its match (D13): a reviewable or
  rejected match, or none, leaves it out with the reason, never stopping the lot;
- accepted, it is warped by the homography onto the CBERS-4A's CRS and grid (D14), and its
  shift (where its own position put it against where the bridge puts it) is recorded.
`reference-bridge` 1.0.0 is that record, one per scene (D15).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..search import SearchError
from ..search.fields import ID, field, number, text
from .errors import SceneError

BRIDGE_VERSION = "1.0.0"
POSITIONS = ("grid", "gcps")
VERDICTS = ("accepted", "reviewable", "rejected", "not_estimated")
SHA = re.compile(r"^[a-f0-9]{64}$")
SAMPLE = 5  # points per side where the shift is measured
NO_MATCH = "ponte sem estimativa"


@dataclass(frozen=True)
class Bridge:
    scene_id: str
    source_id: str
    scene: dict[str, Any]  # file, sha256, position (grid | gcps)
    cbers: dict[str, Any]  # asset_id, sha256, crs
    window: dict[str, Any]  # crs, bounds: the CBERS-4A cut
    buffer_m: float
    matching_profile: dict[str, Any]  # profile_id, profile_version, sha256
    verdict: str
    reason: str | None  # why it is not accepted
    homography: list[list[float]] | None  # scene pixel -> CBERS-4A map
    shift_m: dict[str, float] | None  # median, max
    output: dict[str, Any] | None  # sha256, crs, gsd_m: the warped scene

    @property
    def accepted(self) -> bool:
        return self.verdict == "accepted"

    def document(self) -> dict[str, Any]:
        return {"schema_version": BRIDGE_VERSION, "scene_id": self.scene_id,
                "source_id": self.source_id, "scene": self.scene, "cbers": self.cbers,
                "window": self.window, "buffer_m": self.buffer_m,
                "matching_profile": self.matching_profile, "verdict": self.verdict,
                "accepted": self.accepted, "reason": self.reason,
                "homography": self.homography, "shift_m": self.shift_m,
                "output": self.output}  # fmt: skip


def decide(verdict: str, failure: str | None = None) -> str | None:
    """Why a match does not make a bridge (None: it does). Only the SGV's acceptance does."""
    if verdict not in VERDICTS:
        raise SceneError(f"veredito desconhecido: {verdict}")
    if verdict == "accepted":
        return None
    if verdict == "not_estimated":
        return f"{NO_MATCH}: {failure or 'sem homografia'}"
    return f"ponte {'revisável' if verdict == 'reviewable' else 'rejeitada'} pelo SGV"


def sample(width: int, height: int, per_side: int = SAMPLE) -> list[tuple[float, float]]:
    """Pixel centres on a regular grid over the scene, where the shift is measured."""
    if width < 1 or height < 1 or per_side < 2:
        raise SceneError("grade de amostra inválida")
    step = (width / (per_side - 1), height / (per_side - 1))
    return [
        (min(i * step[0], width - 0.5), min(j * step[1], height - 0.5))
        for j in range(per_side)
        for i in range(per_side)
    ]


def shift(
    before: Sequence[tuple[float, float]], after: Sequence[tuple[float, float]]
) -> dict[str, float]:
    """Median and max of the distances, in map units, between the same points placed by the
    scene's own position and by the bridge."""
    if len(before) != len(after) or not before:
        raise SceneError("pontos do deslocamento não se correspondem")
    distances = sorted(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                       for a, b in zip(before, after, strict=True))  # fmt: skip
    middle = len(distances) // 2
    median = (
        distances[middle] if len(distances) % 2 else sum(distances[middle - 1 : middle + 1]) / 2
    )
    return {"median": round(median, 1), "max": round(distances[-1], 1)}


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(value)
    return float(value)


def _matrix(raw: Any, where: str) -> list[list[float]] | None:
    if raw is None:
        return None
    try:
        rows = [[_number(v) for v in row] for row in raw]
    except TypeError as error:
        raise SearchError(f"{where}: homography é 3x3, só com números") from error
    if len(rows) != 3 or any(len(row) != 3 for row in rows):
        raise SearchError(f"{where}: homography é 3x3, só com números")
    return rows


def _bridge(raw: Any) -> Bridge:
    where = "reference-bridge"
    if text(raw, "schema_version", where) != BRIDGE_VERSION:
        raise SearchError(f"{where}: schema_version deve ser {BRIDGE_VERSION}")
    scene = field(raw, "scene", Mapping, where)
    if text(scene, "position", f"{where}.scene") not in POSITIONS:
        raise SearchError(f"{where}.scene: position deve ser um de {', '.join(POSITIONS)}")
    text(scene, "sha256", f"{where}.scene", SHA)
    text(field(raw, "cbers", Mapping, where), "sha256", f"{where}.cbers", SHA)
    verdict, reason = text(raw, "verdict", where), raw.get("reason")
    if verdict not in VERDICTS:
        raise SearchError(f"{where}: verdict deve ser um de {', '.join(VERDICTS)}")
    expected = decide(verdict)
    unexplained = reason != expected and not (
        verdict == "not_estimated" and isinstance(reason, str) and reason.startswith(NO_MATCH)
    )
    if raw.get("accepted") is not (verdict == "accepted") or unexplained:
        raise SearchError(f"{where}: accepted e reason não seguem do veredito")
    homography = _matrix(raw.get("homography"), where)
    output = raw.get("output")
    if (verdict == "accepted") != (output is not None) or (output and homography is None):
        raise SearchError(f"{where}: só a ponte aceita tem saída, e com a homografia")
    return Bridge(
        text(raw, "scene_id", where),
        text(raw, "source_id", where, ID),
        dict(scene),
        dict(raw["cbers"]),
        dict(field(raw, "window", Mapping, where)),
        number(raw, "buffer_m", where, 0, 5e4),
        dict(field(raw, "matching_profile", Mapping, where)),
        verdict,
        reason,
        homography,
        raw.get("shift_m"),
        None if output is None else dict(output),
    )


def parse_bridge(raw: Any) -> Bridge:
    """A bridge record, fail-closed."""
    try:
        return _bridge(raw)
    except SearchError as error:
        raise SceneError(str(error)) from error
