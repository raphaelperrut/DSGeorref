"""`dsgeorref ops lot-look-again MANIFEST ... --adjusted FILE --check FILE --out DIR [--root DIR]`
(EPIC-099, ADR-076 D3, REQ-ANC-003): one more look for the photos that ended without a file,
now where the adjusted mosaic says they fall (`ops relative-mosaic-adjust`).

The first MANIFEST is the lot's; the others are the ones the cascade derived from it. For each
suggested photo, the manifest written in DIR has one pair per source of reference already in
those manifests, against the image that best covers it, in a window as wide as the photo and
its uncertainty, with the turn the adjustment found. They take the place of the photo's old
pair. A photo the search never placed, so out of the lot's manifest, is added to it.

The suggestion is the window and the turn, and nothing else: `georef-run` finds the photo's own
points, the SGV judges them, and `neighbour-confirm` compares the result. A photo in --check
(the last `neighbour-check`) already has a file and is never paired again, even if it disagrees
with its neighbours. No image is downloaded or prepared. Exit 0 some pair; 3 none (nothing
written); 1 unusable input.
"""

import json
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import cos, radians, sin
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.windows import from_bounds

from ...domain import corpus
from .alternative_manifest import MAX_ID
from .checking import corpus_root, load
from .lot_manifest import GEOGRAPHIC, photo_asset
from .lot_neighbours import SOURCE as NEIGHBOURS

OK, NONE, UNUSABLE = 0, 3, 1
SIGMAS = 3.0  # how much of the uncertainty the window takes in
MIN_MARGIN_M = 1000.0
MIN_SHARE = 0.5  # of the window with image
LOOK = 64  # pixels of the coarse look at what the image covers
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Image:
    """A reference of the lot, where it is and what it covers."""

    asset: Mapping[str, Any]
    path: Path
    bounds: Box


def _images(documents: Sequence[Mapping[str, Any]], root: Path) -> list[Image]:
    """Every satellite reference of the manifests that is still on disk."""
    assets: dict[str, Mapping[str, Any]] = {}
    for document in documents:
        for asset in document["assets"]:
            if asset["role"] == "reference" and asset["source_id"] != NEIGHBOURS:
                assets.setdefault(asset["asset_id"], asset)
    found = []
    for asset in assets.values():
        path = root / asset["path"]
        if path.is_file():
            with rasterio.open(path) as source:
                found.append(Image(asset, path, tuple(source.bounds)))
    return found


def _share(image: Image, window: Box) -> float:
    """How much of the window has image in it."""
    with rasterio.open(image.path) as source:
        view = from_bounds(*window, transform=source.transform)
        seen = source.read(1, window=view, out_shape=(LOOK, LOOK), boundless=True, fill_value=0)
        nodata = source.nodata
    return float(np.mean((seen != 0) & (seen != (0 if nodata is None else nodata))))


def _best(images: Iterable[Image], where: Mapping[str, Any], half: float) -> list[Any]:
    """Per source, the image that covers most of the window around the photo, and the window."""
    best: dict[str, tuple[float, Image, Box]] = {}
    for image in images:
        to = Transformer.from_crs(GEOGRAPHIC, image.asset["crs"], always_xy=True)
        x, y = to.transform(where["longitude"], where["latitude"])
        west, south, east, north = image.bounds
        if not (west < x < east and south < y < north):
            continue
        window: Box = (x - half, y - half, x + half, y + half)
        share, source = _share(image, window), image.asset["source_id"]
        if share >= MIN_SHARE and (source not in best or share > best[source][0]):
            inside = (max(window[0], west), max(window[1], south),
                      min(window[2], east), min(window[3], north))  # fmt: skip
            best[source] = share, image, inside
    return [(image, window) for _, image, window in best.values()]


def _half(photo: Path, gsd: float, where: Mapping[str, Any]) -> float:
    """Half the side of a window that holds the photo, as it lies, and how far it may be off."""
    with rasterio.open(photo) as source:
        side = max(source.width, source.height) * gsd
    turn = radians(where["turn_deg"])
    lying = float(side) * (abs(cos(turn)) + abs(sin(turn)))
    return lying / 2 + max(MIN_MARGIN_M, SIGMAS * float(where["uncertainty_m"]))


class Again:
    """The manifest of the lot with the new pairs of the suggested photos."""

    def __init__(self, documents: Sequence[Mapping[str, Any]], root: Path) -> None:
        self.document: dict[str, Any] = json.loads(json.dumps(documents[0]))
        self.root, self.images = root, _images(documents, root)
        self.sources = {s["source_id"]: s for d in documents for s in d["sources"]}
        self.targets: dict[str, dict[str, Any]] = {
            Path(a["path"]).stem: a for a in self.document["assets"] if a["role"] == "target"
        }
        if not self.targets:
            raise corpus.CorpusError("o manifesto do lote não tem fotos")

    def photo(self, name: str) -> dict[str, Any] | None:
        """The photo in the manifest, added from the folder of the others when it is missing."""
        if name in self.targets:
            return self.targets[name]
        like = next(iter(self.targets.values()))
        folder = (self.root / like["path"]).parent
        files = [p for p in sorted(folder.glob(f"{name}.*")) if p.suffix.lower()[:4] == ".tif"]
        if not files:
            return None
        asset = photo_asset(files[0], self.root, int(like["decade"]), float(like["gsd_m"]))
        self.document["assets"].append(asset)
        self.targets[name] = asset
        groups = self.document["splits"]["development"]["leakage_groups"]
        if asset["leakage_group"] not in groups:
            groups.append(asset["leakage_group"])
        return asset

    def _refer(self, image: Image) -> None:
        """The reference, its source and its decade, when the lot's manifest has not them."""
        asset, document = dict(image.asset), self.document
        if asset["asset_id"] not in {a["asset_id"] for a in document["assets"]}:
            document["assets"].append(asset)
        if asset["source_id"] not in {s["source_id"] for s in document["sources"]}:
            document["sources"].append(self.sources[asset["source_id"]])
        decades = document["strata"].setdefault("decade", [])
        if asset["decade"] not in decades:
            document["strata"]["decade"] = sorted([*decades, asset["decade"]])

    def look(self, where: Mapping[str, Any]) -> dict[str, Any]:
        """The new pairs of one photo, or why there is none."""
        row = {"name": where["name"]}
        photo = self.photo(where["name"])
        if photo is None:
            return row | {"reason": "foto não encontrada na pasta do lote"}
        half = _half(self.root / photo["path"], float(photo["gsd_m"]), where)
        found = _best(self.images, where, half)
        if not found:
            return row | {"reason": "nenhuma imagem do lote cobre o lugar sugerido"}
        place = {"method": "relative_mosaic", "crs": GEOGRAPHIC, "lon": where["longitude"],
                 "lat": where["latitude"], "turn_deg": where["turn_deg"]}  # fmt: skip
        pairs = []
        for image, window in found:
            self._refer(image)
            end = f"-ajuste-{image.asset['source_id']}"
            pairs.append({
                "pair_id": photo["asset_id"][: MAX_ID - len(end)] + end,
                "kind": "positive",
                "target_asset_id": photo["asset_id"],
                "reference_asset_id": image.asset["asset_id"],
                "reference_window": {"crs": image.asset["crs"],
                                     "bounds": [round(v, 3) for v in window]},
                "approximate_location": place,
                "strata": {"decade": photo["decade"]},
            })  # fmt: skip
        old = [p for p in self.document["pairs"] if p["target_asset_id"] != photo["asset_id"]]
        self.document["pairs"] = old + pairs
        made = [
            {"pair_id": p["pair_id"], "gsd_m": image.asset["gsd_m"]}
            for p, (image, _) in zip(pairs, found, strict=True)
        ]
        return row | {"photo_id": photo["asset_id"], "window_km": round(half / 500, 1),
                      "pairs": made}  # fmt: skip


def _wanted(
    adjusted: Mapping[str, Any], again: Again, check: Mapping[str, Any]
) -> tuple[list[Any], list[str]]:
    """The suggestions for the photos that have no file, and the photos that have one."""
    if adjusted.get("role") != "bootstrap":
        raise corpus.CorpusError("--adjusted espera um anchored-mosaic (relative-mosaic-adjust)")
    done = {str(p["photo_id"]) for p in check["photos"]}
    have = {name for name, asset in again.targets.items() if asset["asset_id"] in done}
    rows = adjusted["suggestions"]
    kept = sorted(s["name"] for s in rows if s["name"] in have)
    return [s for s in rows if s["name"] not in have], kept


def _root(document: Mapping[str, Any], options: Mapping[str, Any], out: Path) -> Path:
    given = options.get("root")
    parsed = corpus.validate(corpus.parse(document))
    root = corpus_root(parsed, Path(given) if given else None, options.get("env") or {})
    if root is None:
        raise corpus.CorpusError("raiz do corpus indisponível: use --root")
    if out.exists():
        raise corpus.CorpusError(f"{out} já existe")
    return root.resolve()


def again_file(manifests: Sequence[Path], options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: adjusted, check, out, root, env."""
    out, began = Path(options["out"]).resolve(), False
    try:
        documents = [load(m, "manifesto") for m in manifests]
        root = _root(documents[0], options, out)
        again = Again(documents, root)
        adjusted = load(Path(options["adjusted"]), "ajuste do mosaico")
        check = load(Path(options["check"]), "conferência entre vizinhas")
        wanted, kept = _wanted(adjusted, again, check)
        rows = [again.look(s) for s in wanted]
        pairs = [p for row in rows for p in row.get("pairs", ())]
        if pairs:
            corpus.validate(corpus.parse(again.document))
            out.mkdir(parents=True)
            began = True
            text = json.dumps(again.document, indent=2, ensure_ascii=False)
            (out / "manifest.json").write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        if began:
            shutil.rmtree(out, ignore_errors=True)
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {
        "ok": True,
        "photos": rows,
        "pairs": pairs,
        "kept": kept,  # with a file, though they disagree with their neighbours: left alone
        "without_suggestion": adjusted["without_suggestion"],
        "manifest": str(out / "manifest.json") if pairs else None,
    }
    return report, OK if pairs else NONE
