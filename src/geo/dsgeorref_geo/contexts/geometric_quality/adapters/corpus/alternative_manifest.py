"""The corpus manifest with the alternative references (EPIC-059 Lote 3, ADR-068 D7, D9).

The manifest of the lot, unchanged, plus, for each alternative reference prepared: its
source (the recipe's), its asset (role reference, in the scene's CRS), and, for each
positive pair of a photo the scene covers, a new pair `<pair>-<source>` (`-2`, `-3` for a
second scene of the same source) with the same target, kind, strata and location, its own
reference window carried to the scene's CRS (EPIC-112 Lote 3: a prepared file covers every
photo of the lot, and matching one photo against all of it floods the pair with wrong
matches), or the whole prepared file when the pair has none, and its ground truth: the same
homologous points, the reference coordinates carried exactly to the scene's CRS (they are map
coordinates, ADR-041), in a new file; the scene's decade is declared among the strata when the
lot had none of it. Nothing of the original is changed: the files of the new entries
are under the output folder, inside the corpus root, so every path stays relative to it.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyproj

from ...domain import corpus
from ...domain.corpus.gcp import parse_gcp_set

SLUG = re.compile(r"[^a-z0-9]+")
MAX_ID = 79


@dataclass(frozen=True)
class Reference:
    """A prepared reference: the file (relative to the root) and what the manifest says."""

    asset_id: str
    source_id: str
    path: str
    sha256: str
    bytes: int
    crs: str
    gsd_m: float
    acquired: str | None  # YYYY-MM-DD
    bounds: tuple[float, float, float, float]  # of the file, its CRS


def asset_id(scene_id: str) -> str:
    slug = SLUG.sub("-", scene_id.lower()).strip("-")[:MAX_ID].strip("-")
    if len(slug) < 2:
        raise corpus.CorpusError(f"id de cena inutilizável como asset: {scene_id}")
    return slug


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _asset(ref: Reference, decade: int | None) -> dict[str, Any]:
    """`decade`: of a reference with no date (photos of the lot itself)."""
    year = int(ref.acquired[:4]) if ref.acquired else int(decade or 0)
    asset = {
        "asset_id": ref.asset_id,
        "role": "reference",
        "source_id": ref.source_id,
        "path": ref.path,
        "sha256": ref.sha256,
        "bytes": ref.bytes,
        "decade": year - year % 10,
        "acquired": ref.acquired,
        "gsd_m": ref.gsd_m,
        "crs": ref.crs,
    }
    return asset if ref.acquired else {k: v for k, v in asset.items() if k != "acquired"}


def _gcp_document(original: Mapping[str, Any], gcp_id: str, ref: Reference) -> dict[str, Any]:
    parsed = parse_gcp_set(original)
    move = pyproj.Transformer.from_crs(parsed.crs, ref.crs, always_xy=True)
    points = []
    for point in original["points"]:
        x, y = move.transform(*point["reference_xy"])
        points.append({**point, "reference_xy": [round(x, 3), round(y, 3)]})
    reference = {**original["reference"], "asset_id": ref.asset_id, "sha256": ref.sha256}
    return {
        **original,
        "gcp_set_id": gcp_id,
        "reference": {**reference, "crs": ref.crs},
        "points": points,
    }


def _window(pair: Mapping[str, Any], ref: Reference) -> dict[str, Any]:
    """The pair's own window in the scene's CRS, inside the file; the whole file when the
    pair has no window, or when the file does not reach it."""
    left, bottom, right, top = ref.bounds
    if (own := pair.get("reference_window")) is not None:
        move = pyproj.Transformer.from_crs(own["crs"], ref.crs, always_xy=True)
        box = move.transform_bounds(*own["bounds"])
        inside = (max(left, box[0]), max(bottom, box[1]), min(right, box[2]), min(top, box[3]))
        if inside[0] < inside[2] and inside[1] < inside[3]:
            left, bottom, right, top = inside
    return {"crs": ref.crs, "bounds": [round(v, 3) for v in (left, bottom, right, top)]}


class Derived:
    """The manifest document growing with the alternative references."""

    def __init__(self, document: Mapping[str, Any], root: Path, folder: str) -> None:
        self.document: dict[str, Any] = json.loads(json.dumps(document))
        self.root, self.folder = root, folder
        self.ids = {a["asset_id"] for a in self.document["assets"]}
        self.pair_ids = {p["pair_id"] for p in self.document["pairs"]}
        self.gcps = {g["gcp_set_id"]: g for g in self.document["gcp_sets"]}

    def add_source(self, source_id: str, source: Mapping[str, Any]) -> None:
        wanted = {"source_id": source_id, **source}
        known = [s for s in self.document["sources"] if s["source_id"] == source_id]
        if known and known[0] != wanted:
            raise corpus.CorpusError(f"a fonte {source_id} já existe no manifesto com outros dados")
        if not known:
            self.document["sources"].append(wanted)

    def add_reference(self, ref: Reference, decade: int | None = None) -> None:
        if ref.asset_id in self.ids:
            raise corpus.CorpusError(f"asset já existe no manifesto: {ref.asset_id}")
        self.ids.add(ref.asset_id)
        asset = _asset(ref, decade)
        decades = self.document["strata"].setdefault("decade", [])
        if asset["decade"] not in decades:  # a scene of a decade the lot has not: declared
            decades.append(asset["decade"])
            decades.sort()
        self.document["assets"].append(asset)

    def _pair_id(self, pair_id: str, source_id: str) -> str:
        base = f"{pair_id}-{source_id}"[:MAX_ID]
        new, n = base, 1
        while new in self.pair_ids:
            n += 1
            new = f"{base[: MAX_ID - len(str(n)) - 1]}-{n}"
        self.pair_ids.add(new)
        return new

    def add_pair(self, pair: Mapping[str, Any], ref: Reference) -> str:
        """The pair against the reference, with its ground truth carried to it (an operational
        lot, manifest 1.2.0, has none: the pair goes without)."""
        new = self._pair_id(pair["pair_id"], ref.source_id)
        window = _window(pair, ref)
        if pair.get("gcp_set_id") is None:
            self.document["pairs"].append(
                {**pair, "pair_id": new, "reference_asset_id": ref.asset_id}
                | {"reference_window": window}
            )
            return new
        entry = self.gcps[pair["gcp_set_id"]]
        original = json.loads((self.root / entry["path"]).read_text(encoding="utf-8"))
        if file_digest(self.root / entry["path"]) != entry["sha256"]:
            raise corpus.CorpusError(f"gabarito {entry['gcp_set_id']} difere do manifesto")
        path = f"{self.folder}/gabaritos/{new}.json"
        text = json.dumps(_gcp_document(original, new, ref), indent=2, ensure_ascii=False)
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text + "\n", encoding="utf-8")
        gcp = {**entry, "gcp_set_id": new, "reference_asset_id": ref.asset_id, "path": path}
        self.document["gcp_sets"].append(gcp | {"sha256": file_digest(self.root / path)})
        self.document["pairs"].append(
            {**pair, "pair_id": new, "reference_asset_id": ref.asset_id, "gcp_set_id": new}
            | {"reference_window": window}
        )
        return new

    def checked(self) -> dict[str, Any]:
        """The document, refused when the corpus would not be valid."""
        corpus.validate(corpus.parse(self.document))
        return self.document
