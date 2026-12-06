"""The ground-truth file of a positive pair (EPIC-021 Lote 2): homologous points.

Target points are in pixels of the original image (column, row from the top-left
corner of the first pixel); reference points are map coordinates in the declared CRS
(easting, northing, metres), never pixels of the crop the operator marked on, so one
file serves any crop of the same reference (ADR-041). `parse_gcp_set` fails closed on a
malformed file; `gcp_violations` lists what makes the points unusable as ground truth.
"""

import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .records import GCP_SCHEMA_VERSION, CorpusError

MIN_POINTS = 4
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")


@dataclass(frozen=True)
class GcpFile:
    gcp_set_id: str
    target_asset_id: str
    target_sha256: str
    width: int
    height: int
    reference_asset_id: str
    reference_sha256: str
    crs: str
    points: tuple[tuple[int, float, float, float, float], ...]


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CorpusError(f"{where}: coordenada não numérica")
    return float(value)


def _point(record: Mapping[str, Any]) -> tuple[int, float, float, float, float]:
    where = f"ponto {record.get('point_id')}"
    pid = record.get("point_id")
    px, xy = record.get("target_px"), record.get("reference_xy")
    if not isinstance(pid, int) or isinstance(pid, bool):
        raise CorpusError(f"{where}: point_id inválido")
    if not isinstance(px, list) or not isinstance(xy, list) or len(px) != 2 or len(xy) != 2:
        raise CorpusError(f"{where}: target_px e reference_xy têm dois números cada")
    values = [_number(v, where) for v in (*px, *xy)]
    return (pid, values[0], values[1], values[2], values[3])


def parse_gcp_set(document: Mapping[str, Any]) -> GcpFile:
    if document.get("schema_version") != GCP_SCHEMA_VERSION:
        raise CorpusError(f"gabarito: schema_version deve ser {GCP_SCHEMA_VERSION}")
    try:
        target, reference = document["target"], document["reference"]
        if reference.get("axis_order") != "easting_northing" or reference.get("unit") != "metre":
            raise CorpusError("gabarito: referência deve ser em metros, leste e norte")
        return GcpFile(
            gcp_set_id=str(document["gcp_set_id"]),
            target_asset_id=str(target["asset_id"]),
            target_sha256=str(target["sha256"]),
            width=int(target["width"]),
            height=int(target["height"]),
            reference_asset_id=str(reference["asset_id"]),
            reference_sha256=str(reference["sha256"]),
            crs=str(reference["crs"]),
            points=tuple(_point(p) for p in document["points"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        if isinstance(error, CorpusError):
            raise
        raise CorpusError(f"gabarito malformado: {error}") from error


def gcp_violations(gcp: GcpFile) -> list[str]:
    where = f"gabarito {gcp.gcp_set_id}"
    out = []
    if len(gcp.points) < MIN_POINTS:
        out.append(f"{where}: menos de {MIN_POINTS} pontos")
    if not EPSG.match(gcp.crs):
        out.append(f"{where}: CRS deve ser EPSG:<código>")
    ids = Counter(p[0] for p in gcp.points)
    out += [f"{where}: point_id {k} repetido" for k, n in sorted(ids.items()) if n > 1]
    places = Counter((p[1], p[2]) for p in gcp.points)
    out += [f"{where}: ponto repetido no alvo {k}" for k, n in sorted(places.items()) if n > 1]
    for pid, x, y, east, north in gcp.points:
        if not all(math.isfinite(v) for v in (x, y, east, north)):
            out.append(f"{where}: ponto {pid} com coordenada não finita")
        elif not (0 <= x <= gcp.width and 0 <= y <= gcp.height):
            out.append(f"{where}: ponto {pid} fora da imagem alvo")
    return out
