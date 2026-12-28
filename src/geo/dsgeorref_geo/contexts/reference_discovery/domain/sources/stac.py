"""A STAC API provider and the items it answers with (EPIC-058 Lote 3, D4, REQ-CRS-007).

`stac-provider.schema.json` 1.0.0 configures one collection of one STAC API: the
provider's capabilities (1.1.0), the API root, the collection, the one asset taken from
each item (for the INPE's CBERS-4A WPM L4, only the panchromatic `BAND0`, never a fused
product), its asset class, the CRSs the system accepts from it and the paging limits.

`parse_page(page, config)` turns one page of items (a GeoJSON FeatureCollection) into
`StacItem`s, each with the offer of its asset: URL, media type (parameters dropped), size
(`bdc:size`, when given) and SHA-256 (from `checksum:multihash`, when it is a SHA2-256);
with the cloud cover (`eo:cloud_cover`) and the footprint the scene search uses (EPIC-059).
In 1.1.0, `download_twin` gives another address of the same files (EPIC-101, ADR-075 D15).
In 1.2.0, `cloud_catalogue` names the catalogue that says how cloudy the same scenes are, for
a collection that does not (ADR-075 D19); a scene is the same by its date, path and row.
The CRS an item declares (`proj:code` or `proj:epsg`, on the asset or the item) must be
one the configuration accepts, or the item is skipped with the reason; an item that
declares none is accepted here and its file is checked after download (the INPE declares
none: the gateway reads the CRS of the file and refuses one it does not accept).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from .availability import Offer
from .capabilities import ProviderCapabilities, parse_capabilities
from .errors import SourceError
from .policy import ID, keys

STAC_VERSION = "1.0.0"
STAC_VERSIONS = (STAC_VERSION, "1.1.0", "1.2.0")  # + download_twin, + cloud_catalogue
KEYS = (
    "schema_version",
    "capabilities",
    "api_root",
    "collection",
    "asset_key",
    "class_id",
    "supported_crs",
    "page_limit",
    "max_pages",
)
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA2_256 = re.compile(r"^1220([a-f0-9]{64})$")  # multihash: code 0x12, length 0x20
HEX64 = re.compile(r"^[a-f0-9]{64}$")
Point = tuple[float, float]
TWIN = ("from", "to", "email_env")
CLOUDS = ("api_root", "collection")
PASS = re.compile(
    r"(?<!\d)(\d{8})_(\d{3})_(\d{3})(?!\d)"
)  # date, path and row, in an id of the INPE


@dataclass(frozen=True)
class Twin:
    """Another address of the same provider with the same files, that asks for the e-mail of
    a registered user (1.1.0). The e-mail is read from the environment, never written."""

    old: str
    new: str
    email_env: str

    def url(self, url: str, email: str | None) -> str | None:
        if not email or not EMAIL.match(email) or not url.startswith(self.old):
            return None
        return f"{self.new}{url.removeprefix(self.old)}?{urlencode({'email': email})}"


@dataclass(frozen=True)
class CloudCatalogue:
    """The catalogue with the cloud cover of the same scenes (1.2.0)."""

    api_root: str
    collection: str


@dataclass(frozen=True)
class StacConfig:
    capabilities: ProviderCapabilities
    api_root: str
    collection: str
    asset_key: str
    class_id: str
    supported_crs: frozenset[str]
    page_limit: int
    max_pages: int
    twin: Twin | None = None
    clouds: CloudCatalogue | None = None


@dataclass(frozen=True)
class StacItem:
    item_id: str
    datetime: str | None
    bbox: tuple[float, ...]
    offer: Offer
    cloud: float | None = None  # eo:cloud_cover, when the item says (EPIC-059)
    footprint: tuple[tuple[float, float], ...] = ()  # the outer ring, else the bbox


def _count(value: Any, top: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= top


def _well_formed(c: Mapping[str, Any]) -> bool:
    root, crs = c["api_root"], c["supported_crs"]
    checks = (
        isinstance(root, str) and root.startswith("https://") and not root.endswith("/"),
        isinstance(c["collection"], str) and bool(NAME.match(c["collection"])),
        isinstance(c["asset_key"], str) and bool(NAME.match(c["asset_key"])),
        isinstance(c["class_id"], str) and bool(ID.match(c["class_id"])),
        isinstance(crs, list) and bool(crs),
        isinstance(crs, list) and all(isinstance(x, str) and EPSG.match(x) for x in crs),
        _count(c["page_limit"], 1000) and _count(c["max_pages"], 100),
    )
    return all(checks)


def _twin(value: Any) -> Twin | None:
    """The gateway refuses a host the provider does not declare, as for any download."""
    if value is None:
        return None
    t = keys(value, TWIN, "endereço gêmeo")
    ends = [t["from"], t["to"]]
    if not all(isinstance(v, str) and v.startswith("https://") and v.endswith("/") for v in ends):
        raise SourceError("endereço gêmeo: prefixos https terminados em /")
    if not isinstance(t["email_env"], str) or not NAME.match(t["email_env"]):
        raise SourceError("endereço gêmeo: email_env malformado")
    return Twin(t["from"], t["to"], t["email_env"])


def _clouds(value: Any) -> CloudCatalogue | None:
    if value is None:
        return None
    c = keys(value, CLOUDS, "catálogo da nuvem")
    root, collection = c["api_root"], c["collection"]
    known = isinstance(root, str) and root.startswith("https://") and not root.endswith("/")
    if not known or not isinstance(collection, str) or not NAME.match(collection):
        raise SourceError("catálogo da nuvem: api_root ou collection malformados")
    return CloudCatalogue(root, collection)


def parse_stac_config(document: Any) -> StacConfig:
    w = "provider STAC"
    version = document.get("schema_version") if isinstance(document, Mapping) else None
    if version not in STAC_VERSIONS:
        raise SourceError(f"{w}: schema_version deve ser {' ou '.join(STAC_VERSIONS)}")
    added = ("download_twin", "cloud_catalogue")[: STAC_VERSIONS.index(version)]
    c: Mapping[str, Any] = keys(document, (*KEYS, *added), w)
    capabilities = parse_capabilities(c["capabilities"])
    if not _well_formed(c):
        raise SourceError(f"{w}: configuração malformada")
    if c["class_id"] not in capabilities.classes or capabilities.hosts["search"] is None:
        raise SourceError(f"{w}: classe não declarada ou provider sem busca")
    return StacConfig(
        capabilities,
        c["api_root"],
        c["collection"],
        c["asset_key"],
        c["class_id"],
        frozenset(c["supported_crs"]),
        c["page_limit"],
        c["max_pages"],
        _twin(c.get("download_twin")),
        _clouds(c.get("cloud_catalogue")),
    )


def _declared_crs(item: Mapping[str, Any], asset: Mapping[str, Any]) -> str | None:
    for record in (asset, item.get("properties") or {}):
        if isinstance(record.get("proj:code"), str):
            return str(record["proj:code"])
        epsg = record.get("proj:epsg")
        if isinstance(epsg, int) and not isinstance(epsg, bool):
            return f"EPSG:{epsg}"
    return None


def _sha256(asset: Mapping[str, Any]) -> str | None:
    found = SHA2_256.match(str(asset.get("checksum:multihash", "")).lower())
    return found.group(1) if found else None


def _size(asset: Mapping[str, Any]) -> int | None:
    size = asset.get("bdc:size")
    return size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else None


def _item(feature: Any, config: StacConfig) -> StacItem | str:
    """The item, or the reason it is skipped."""
    if not isinstance(feature, Mapping) or not isinstance(feature.get("id"), str):
        return "item sem id"
    asset = (feature.get("assets") or {}).get(config.asset_key)
    if not isinstance(asset, Mapping) or not isinstance(asset.get("href"), str):
        return f"item sem o asset {config.asset_key}"
    crs = _declared_crs(feature, asset)
    if crs is not None and crs not in config.supported_crs:
        return f"crs_not_supported: {crs}"
    media = str(asset.get("type") or "").split(";")[0].strip()
    offer = Offer(
        config.capabilities.provider_id,
        config.class_id,
        f"{feature['id']}/{config.asset_key}",
        asset["href"],
        media,
        _size(asset),
        _sha256(asset),
        crs,
    )
    properties = feature.get("properties") or {}
    when = properties.get("datetime")
    bbox = feature.get("bbox")
    box = tuple(float(v) for v in bbox) if isinstance(bbox, list) else ()
    when = when if isinstance(when, str) else None
    cloud = _cloud(properties.get("eo:cloud_cover"))
    return StacItem(feature["id"], when, box, offer, cloud, _footprint(feature, box))


def _cloud(value: Any) -> float | None:
    number = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if number and 0 <= value <= 100 else None


def pass_of(item_id: str) -> tuple[str, int, int] | None:
    """The date, the path and the row in the id of a scene."""
    found = PASS.search(item_id)
    return (found[1], int(found[2]), int(found[3])) if found else None


def parse_clouds(page: Any) -> tuple[dict[tuple[str, int, int], float], int, int]:
    """One page of the cloud catalogue: the cloud of each pass, the scenes in it and in all."""
    if not isinstance(page, Mapping) or not isinstance(page.get("features"), list):
        raise SourceError("catálogo da nuvem: resposta sem features")
    found = {}
    for feature in page["features"]:
        told = feature.get("properties") if isinstance(feature, Mapping) else None
        told = told if isinstance(told, Mapping) else {}
        cloud, when = _cloud(told.get("cloud_cover")), str(told.get("datetime") or "")[:10]
        path, row = told.get("path"), told.get("row")
        if cloud is not None and isinstance(path, int) and isinstance(row, int):
            found[when.replace("-", ""), path, row] = cloud
    matched = (page.get("context") or {}).get("matched")
    many = len(page["features"])
    return found, many, matched if isinstance(matched, int) else many


def _footprint(feature: Mapping[str, Any], box: tuple[float, ...]) -> tuple[Point, ...]:
    """The outer ring of a Polygon (the first one of a MultiPolygon), else the bbox."""
    geometry = feature.get("geometry")
    geometry = geometry if isinstance(geometry, Mapping) else {}
    rings: Any = geometry.get("coordinates")
    if geometry.get("type") == "MultiPolygon" and rings:
        rings = rings[0]
    try:
        ring = tuple((float(x), float(y)) for x, y, *_ in rings[0])
    except (TypeError, ValueError, IndexError, KeyError):
        ring = ()
    if len(ring) >= 4:
        return ring
    if len(box) == 4:
        w, s, e, n = box
        return ((w, s), (e, s), (e, n), (w, n), (w, s))
    return ()


def parse_page(page: Any, config: StacConfig) -> tuple[list[StacItem], list[str], str | None]:
    """The items of one page, the items skipped (id: reason) and the next page's URL."""
    if not isinstance(page, Mapping) or not isinstance(page.get("features"), list):
        raise SourceError("resposta STAC sem features")
    items, skipped = [], []
    for feature in page["features"]:
        found = _item(feature, config)
        if isinstance(found, StacItem):
            items.append(found)
        else:
            name = feature.get("id") if isinstance(feature, Mapping) else None
            skipped.append(f"{name or '?'}: {found}")
    links = page.get("links") or []
    following = [
        link["href"]
        for link in links
        if isinstance(link, Mapping)
        and link.get("rel") == "next"
        and isinstance(link.get("href"), str)
    ]
    return items, skipped, following[0] if following else None
