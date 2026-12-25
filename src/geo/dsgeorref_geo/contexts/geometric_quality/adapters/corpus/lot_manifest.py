"""`dsgeorref ops lot-manifest`: the manifest of an operational lot (corpus manifest 1.2.0,
`purpose: operational`): photos to deliver, with no ground truth, each paired with the
reference scene that holds its approximate location and a square window around it.

PHOTOS (files or a folder, under --root) --reference FILE ... (CBERS-4A WPM pancromática
L4, under --root) --root DIR --decade N (of the photos) --out FILE [--lot-id ID] [--gsd-m M]
[--window-km K] [--hint PHOTO=LON,LAT ...] [--positions FILE] [--anchor PHOTO
--anchor-candidate FILE --mosaic DOC]. Where each photo falls:

- `--hint`: the operator says where (method `operator_hint`); only hinted photos are paired
  when there is no anchor (a first round on the photos the operator can place);
- `--positions` (EPIC-101): the document of the national search (`lot-location` or
  `photo-positions`), with where each photo falls and, when it says so, how it lies
  (`turn_deg`, method `relative_mosaic`); a photo no reference covers goes on, with the nearest
  one, for the cascade to try another source;
- `--anchor`: a photo already georeferenced (its candidate) and the relative mosaic (EPIC-098)
  that holds it: each photo's centre goes into the mosaic, back into the anchor photo and
  through the anchor's homography (method `relative_mosaic`). Every photo of the mosaic is
  paired; a hint wins over the anchor.

The pairs are `positive` without `gcp_set_id`; nothing is evaluated against ground truth.
All flight lines go to the development split. Exit 0 written, 1 unusable input.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from pyproj import Transformer

from ...domain.corpus import CorpusError
from ...domain.corpus.invariants import validate
from ...domain.corpus.manifest import parse

SCHEMA_VERSION = "1.3.0"
GEOGRAPHIC = "EPSG:4674"
PHOTO_SOURCE = "lote-fotos-aereas"
REFERENCE_SOURCE = "cbers4a-wpm-inpe"
DATE = re.compile(r"_(\d{4})(\d{2})(\d{2})_")
STRIP = re.compile(r"R-?(\d+)", re.IGNORECASE)
SOURCES = [
    {
        "source_id": PHOTO_SOURCE,
        "kind": "historical_aerial",
        "provider": "Fotografias aéreas históricas do lote do operador",
        "custodian": "Órgãos públicos brasileiros que guardam o acervo",
        "rights": {
            "license": "NOASSERTION",
            "owner": "UNDECLARED",
            "access_basis": "Acervo público fornecido ao operador",
            "known_restrictions": "NONE_KNOWN",
            "attribution": "Fotografias aéreas históricas, sob custódia de órgãos públicos",
        },
        "notes": "Sem licença formal conhecida; ajustar se o custodiante publicar termo.",
    },
    {
        "source_id": REFERENCE_SOURCE,
        "kind": "reference_satellite",
        "provider": "INPE — CBERS-4A WPM, nível L4, banda pancromática (BAND0)",
        "custodian": "INPE (Brazil Data Cube, catálogo STAC)",
        "rights": {
            "license": "NOASSERTION",
            "owner": "INPE",
            "access_basis": "Distribuição gratuita do INPE",
            "known_restrictions": "NONE_KNOWN",
            "attribution": "CBERS-4A/WPM, INPE",
        },
        "notes": "Cenas inteiras, como baixadas do INPE.",
    },
]


class LotError(ValueError):
    """An operational lot that cannot be built."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def slug(name: str) -> str:
    out = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    if len(out) < 2:
        raise LotError(f"nome sem letras ou números: {name}")
    return out[:80]


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise LotError(f"{path} não está dentro de --root {root}") from error


def _photos(given: Sequence[Path]) -> list[Path]:
    found: list[Path] = []
    for item in given:
        found += (
            sorted(p for p in item.iterdir() if p.suffix.lower() in (".tif", ".tiff"))
            if item.is_dir()
            else [item]
        )
    if not found:
        raise LotError("nenhuma foto .tif")
    return found


def _reference(path: Path, root: Path) -> dict[str, Any]:
    date = DATE.search(path.name)
    if date is None:
        raise LotError(f"{path.name}: sem data AAAAMMDD no nome")
    with rasterio.open(path) as src:
        if src.crs is None or src.crs.to_epsg() is None:
            raise LotError(f"{path.name}: sem CRS EPSG")
        crs, bounds, gsd = f"EPSG:{src.crs.to_epsg()}", tuple(src.bounds), abs(src.transform.a)
    year = int(date.group(1))
    asset = {
        "asset_id": slug(path.stem),
        "role": "reference",
        "source_id": REFERENCE_SOURCE,
        "path": _relative(path, root),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
        "decade": year // 10 * 10,
        "acquired": "-".join(date.groups()),
        "gsd_m": gsd,
        "crs": crs,
    }
    return {"asset": asset, "bounds": bounds}


def _hints(given: Sequence[str]) -> dict[str, tuple[float, float]]:
    out = {}
    for item in given:
        name, _, where = item.partition("=")
        try:
            lon, lat = (float(v) for v in where.split(","))
        except ValueError as error:
            raise LotError(f"--hint {item}: use FOTO=LON,LAT") from error
        out[name.strip()] = (lon, lat)
    return out


def _anchored(options: Mapping[str, Any]) -> dict[str, tuple[float, float]]:
    """Each photo of the relative mosaic placed through the anchor's homography."""
    candidate = json.loads(Path(options["anchor_candidate"]).read_text(encoding="utf-8"))
    document = json.loads(Path(options["mosaic"]).read_text(encoding="utf-8"))
    if candidate.get("status") != "estimated" or candidate.get("homography") is None:
        raise LotError("o candidato da âncora não foi estimado")
    anchor = str(options["anchor"])
    built = [m for m in document["mosaics"] if m["state"] == "built" and anchor in m["to_mosaic"]]
    if not built:
        raise LotError(f"a âncora {anchor} não está num mosaico construído")
    to_mosaic = {k: np.asarray(v, float) for k, v in built[0]["to_mosaic"].items()}
    photo = {p["name"]: p for p in document["photos"]}
    if photo[anchor]["sha256"] != candidate["target"]["sha256"]:
        raise LotError("o candidato da âncora é de outra foto")
    to_map = np.asarray(candidate["homography"], float) @ np.linalg.inv(to_mosaic[anchor])
    back = Transformer.from_crs(candidate["reference"]["crs"], GEOGRAPHIC, always_xy=True)
    out = {}
    for name, matrix in to_mosaic.items():
        centre = np.array([photo[name]["width"] / 2, photo[name]["height"] / 2, 1.0])
        x, y, w = to_map @ matrix @ centre
        out[name] = back.transform(x / w, y / w)
    return out


def _places(options: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Where each photo falls: the operator's word, then the anchor's, then the search's."""
    places: dict[str, dict[str, Any]] = {}
    if options.get("positions"):
        path = Path(options["positions"])
        for photo in json.loads(path.read_text(encoding="utf-8-sig"))["photos"]:
            turn = {k: float(v) for k, v in photo.items() if k == "turn_deg"}
            told = {"method": "relative_mosaic", "crs": GEOGRAPHIC, **turn}
            places[photo["name"]] = told | {"lon": photo["longitude"], "lat": photo["latitude"]}
    anchored = _anchored(options) if options.get("anchor") else {}
    hints = _hints(options.get("hints") or [])
    for method, found in (("relative_mosaic", anchored), ("operator_hint", hints)):
        for name, (lon, lat) in found.items():
            given = {"method": method, "lon": lon, "lat": lat, "crs": GEOGRAPHIC}
            places[name] = places.get(name, {}) | given
    return places


def _window(
    where: tuple[float, float], refs: Sequence[Mapping[str, Any]], half_m: float, cover: bool
) -> tuple[Mapping[str, Any], list[float]]:
    """The reference whose footprint best holds the window around the location."""
    best: tuple[float, Mapping[str, Any], list[float]] | None = None
    for ref in refs:
        x, y = Transformer.from_crs(GEOGRAPHIC, ref["asset"]["crs"], always_xy=True).transform(
            *where
        )
        west, south, east, north = ref["bounds"]
        margin = min(x - west, east - x, y - south, north - y)
        if best is None or margin > best[0]:
            best = (margin, ref, [x - half_m, y - half_m, x + half_m, y + half_m])
    if best is None or (cover and best[0] <= 0):
        raise LotError(f"nenhuma referência cobre {where[0]:.4f}, {where[1]:.4f}")
    return best[1], best[2]


def _document(
    options: Mapping[str, Any],
    photos: list[dict[str, Any]],
    refs: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    groups = sorted({p["leakage_group"] for p in photos})
    decades = sorted({int(options["decade"]), *(r["asset"]["decade"] for r in refs)})
    return {
        "schema_version": SCHEMA_VERSION,
        "purpose": "operational",
        "corpus_id": slug(options.get("lot_id") or "lote-operacional"),
        "corpus_version": "1.0.0",
        "description": f"Lote operacional: {len(photos)} fotografias aéreas, sem gabarito.",
        "storage": {"root_env": "DSGEOREF_CORPUS_ROOT", "in_repository": False},
        "strata": {"decade": decades},
        "sources": SOURCES,
        "assets": photos + [r["asset"] for r in refs],
        "gcp_sets": [],
        "pairs": pairs,
        "splits": {
            "leakage_key": "leakage_group",
            "development": {"leakage_groups": groups},
            "validation_protected": {"leakage_groups": []},
            "holdout_blind": {"leakage_groups": []},
        },
    }


def photo_asset(path: Path, root: Path, decade: int, gsd: float) -> dict[str, Any]:
    strip = STRIP.search(path.stem)
    return {
        "asset_id": slug(path.stem),
        "role": "target",
        "source_id": PHOTO_SOURCE,
        "path": _relative(path, root),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
        "decade": decade,
        "gsd_m": gsd,
        "leakage_group": f"faixa-r{strip.group(1)}" if strip else "lote",
    }


def _pair(
    asset: Mapping[str, Any],
    place: Mapping[str, Any],
    refs: Sequence[Mapping[str, Any]],
    half_m: float,
    cover: bool,
) -> dict[str, Any]:
    ref, bounds = _window((place["lon"], place["lat"]), refs, half_m, cover)
    return {
        "pair_id": f"{asset['asset_id']}-operacional",
        "kind": "positive",
        "target_asset_id": asset["asset_id"],
        "reference_asset_id": ref["asset"]["asset_id"],
        "reference_window": {"crs": ref["asset"]["crs"], "bounds": bounds},
        "approximate_location": dict(place),
        "strata": {"decade": asset["decade"]},
    }


def lot_manifest_file(
    given: Sequence[Path], options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: root, references, decade, out, lot_id, gsd_m, window_km, hints, positions,
    anchor, anchor_candidate, mosaic."""
    try:
        root, decade = Path(options["root"]), int(options["decade"])
        where = _places(options)
        files = [p for p in _photos(given) if p.stem in where]
        if not files:
            raise LotError("nenhuma foto com localização (--hint, --positions ou --anchor)")
        refs = [_reference(Path(r), root) for r in options["references"]]
        half = float(options.get("window_km") or 22.0) * 500.0
        gsd, cover = float(options.get("gsd_m") or 2.54), not options.get("positions")
        photos = [photo_asset(path, root, decade, gsd) for path in files]
        pairs = [
            _pair(asset, where[path.stem], refs, half, cover)
            for asset, path in zip(photos, files, strict=True)
        ]
        document = _document(options, photos, refs, pairs)
        validate(parse(document))
    except (LotError, CorpusError, OSError, KeyError, ValueError) as error:
        return {"ok": False, "problems": [str(error)]}, 1
    out = Path(options["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    listed = [
        {
            "pair": p["pair_id"],
            "reference": p["reference_asset_id"],
            "method": p["approximate_location"]["method"],
            "lon": round(p["approximate_location"]["lon"], 5),
            "lat": round(p["approximate_location"]["lat"], 5),
        }
        for p in pairs
    ]
    return {"ok": True, "out": str(out), "pairs": listed}, 0
