"""The `lot-location` as a GeoJSON, for the operator to see on a map (EPIC-101, ADR-075)."""

from collections.abc import Mapping, Sequence
from typing import Any

from ..domain.locating import Hypothesis


def location_map(document: Mapping[str, Any], chosen: Sequence[Hypothesis]) -> dict[str, Any]:
    def feature(kind: str, geometry: str, at: Any, **more: Any) -> dict[str, Any]:
        return {"type": "Feature", "properties": {"tipo": kind, **more},
                "geometry": {"type": geometry, "coordinates": at}}  # fmt: skip

    features = [
        feature(
            "grupo",
            "Polygon",
            [[*h.footprint, h.footprint[0]]],
            nome=h.group,
            mi=h.mi,
            pontos=h.inliers,
        )
        for h in chosen
    ]
    features += [
        feature("foto", "Point", [p["longitude"], p["latitude"]], nome=p["name"])
        for p in document["photos"]
    ]
    if document["area"]:
        west, south, east, north = document["area"]["bounds"]
        ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
        features.insert(0, feature("area", "Polygon", [ring], nome="área do lote com margem"))
    return {"type": "FeatureCollection", "features": features}
