"""The packages of a lot, ready to be sent (EPIC-102 Lote 2, ADR-078 D4, REQ-RMR-003): which there
are, what each holds, and what every one of them tells about what is not in it.

The delivery is the product: it always has the GeoTIFFs. The others are for whoever needs only a
part. The photographs as they came and the satellite scenes are in none: their name, origin,
licence and SHA-256 are. A licence nobody told is said to be unknown, never left out.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.readme import UNKNOWN, Lot
from dsgeorref.contexts.result_reporting.domain.lot.review import Review
from dsgeorref.contexts.result_reporting.domain.lot.sections import VERDICTS

PROFILE_VERSION, VERSION = "1.0.0", "1.2.0"
PARTS = (
    *("images", "reports", "points", "tables", "readme", "page"),
    *(
        "previews",
        "mosaic",
        "profiles",
        "manifests",
        "provenance",
        "history",
        "undelivered",
        "label",
        "heat",
    ),
)
HEAD = {"schema_version", "profile_id", "reserve_gb", "preview", "packages"}
ROW = {"id", "title", "form", "parts"}
GB = 1024**3


def _between(value: Any, low: float, high: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"perfil dos pacotes: {name} entre {low} e {high}")


def parse_profile(document: Any) -> dict[str, Any]:
    where = "perfil dos pacotes"
    if not isinstance(document, dict) or not set(document) >= HEAD:
        raise ValueError(f"{where}: chaves {', '.join(sorted(HEAD))} (e note)")
    if set(document) - HEAD - {"note"} or document["schema_version"] != PROFILE_VERSION:
        raise ValueError(f"{where}: chave desconhecida ou schema_version que não é o atual")
    _between(document["reserve_gb"], 0, 10_000, "reserve_gb")
    _between(document["preview"]["longest_px"], 100, 20_000, "longest_px")
    _between(document["preview"]["quality"], 10, 100, "quality")
    seen: set[str] = set()
    for row in document["packages"]:
        if (
            set(row) != ROW
            or not re.fullmatch(r"[a-z][a-z-]*", str(row["id"]))
            or row["id"] in seen
        ):
            raise ValueError(f"{where}: pacote com {', '.join(sorted(ROW))}, sem id repetido")
        if row["form"] not in ("folder", "zip") or not set(row["parts"]) <= set(PARTS):
            raise ValueError(f"{where}: {row['id']}: form ou parts desconhecido")
        seen.add(row["id"])
    if not any("images" in r["parts"] for r in document["packages"]):
        raise ValueError(f"{where}: um dos pacotes precisa levar as GeoTIFFs")
    return dict(document)


def wanted(profile: Mapping[str, Any], ids: Sequence[str]) -> list[dict[str, Any]]:
    unknown = sorted(set(ids) - {r["id"] for r in profile["packages"]})
    if unknown:
        raise ValueError(f"pacote que não existe: {', '.join(unknown)}")
    return [r for r in profile["packages"] if not ids or r["id"] in ids]


def folder_name(lot_id: str, package: str) -> str:
    return f"{re.sub(r'[^0-9A-Za-z._-]+', '-', lot_id).strip('-.') or 'lote'}-{package}"


COLUMNS = (
    ("name", "Foto"), ("verdict", "SGV"), ("orthophoto", "Ortofoto"), ("latitude", "Latitude"),
    ("longitude", "Longitude"), ("pixel_m", "Pixel (m)"), ("inliers", "Pontos bons"),
    ("points", "Pontos de controle"), ("p50_m", "Mediana contra a referência (m)"),
    ("p95_m", "P95 contra a referência (m)"), ("relief_m", "Desnível (m)"),
    ("camera_px", "Câmera (px)"), ("neighbours_m", "Vizinhas (m)"), ("reference", "Referência"),
    ("stretch_pct", "Maior deformação (%)"), ("worst_m", "Pior trecho (m)"),
    ("unmeasured_pct", "Sem medida (%)"), ("warped", "Aviso de deformação"),
)  # fmt: skip


def cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "sim" if value else "não"
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", ",")
    return VERDICTS.get(str(value), str(value))


def footprints(lot: Lot, review: Review) -> dict[str, Any]:
    """The extent of each GeoTIFF, with what the table says, for a map."""
    features, used = [], {r["name"]: r for r in lot.references}
    dates = lot.told.get("datas") or {}
    for photo in lot.photos:
        west, south, east, north = photo.extent
        ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
        facts = {key: getattr(photo, key) for key, _ in COLUMNS}
        scene = used.get(photo.reference, {})
        facts |= {"matcher": photo.matcher, "provider": scene.get("provider"),
                  "acquired": scene.get("acquired"), "date": dates.get(photo.name),
                  "review": review.of(photo.name)}  # fmt: skip
        features.append({
            "type": "Feature", "properties": facts,
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        })  # fmt: skip
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4674"}}
    return {"type": "FeatureCollection", "name": "fotos", "crs": crs, "features": features}


def _scene_licence(source: Mapping[str, Any]) -> str:
    rights = source.get("rights") or {}
    free = rights.get("license") in (None, "NOASSERTION")
    return str((rights.get("access_basis") if free else rights.get("license")) or UNKNOWN)


def left_out(manifests: Sequence[Mapping[str, Any]], lot: Lot) -> list[dict[str, Any]]:
    """The photographs as they came and the scenes that placed them: named, not included."""
    delivered, used = {p.name for p in lot.photos}, {p.reference for p in lot.photos}
    licence = str(lot.told.get("licenca") or UNKNOWN)
    found: dict[str, dict[str, Any]] = {}
    for document in manifests:
        sources = {s["source_id"]: s for s in document["sources"]}
        for asset in document["assets"]:
            file = str(asset["path"]).replace("\\", "/").rsplit("/", 1)[-1]
            name = file.rsplit(".", 1)[0]
            photo = asset["role"] == "target"
            if name not in (delivered if photo else used):
                continue
            source = sources.get(asset["source_id"], {})
            found[file] = {
                "kind": "photograph" if photo else "reference",
                "name": file, "sha256": asset.get("sha256"),
                "origin": str(source.get("provider") or UNKNOWN),
                "license": licence if photo else _scene_licence(source),
            }  # fmt: skip
    return [found[k] for k in sorted(found)]


def not_told(lot: Lot) -> list[str]:
    """Of the photographs, what only the operator knows and did not say."""
    return sorted(k for k in ("credito", "custodia", "licenca") if not lot.told.get(k))
