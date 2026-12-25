"""`dsgeorref ops relative-mosaic-anchors MOSAIC --profile FILE --out FILE [--delivery DIR ...]
[--check FILE ...] [--operator PHOTO=FILE ...] [--previous FILE]
[--crs EPSG:N]` (EPIC-099, ADR-076 D1,
REQ-ANC-001): the anchor set of a relative mosaic, from what is already delivered.

- `--delivery`: a folder of `ops georef-render` (`<photo>_georref.sgv-verdict.json`) with the
  QGIS `.points` of `ops gcps-export` in `pontos/`; several in order, the last that has the
  photo counts. It only reads: no image is opened, nothing there is written;
- `--check`: a `neighbour-check`; a photo that disagrees there gives no anchor, and is one of
  those to look for again. The last check that knows the photo counts;
- `--operator`: points a person placed (`.points` saved by QGIS); they take the place of the
  delivered ones of that photo, and settle that it may anchor;
- `--previous`: the set this one takes the place of, kept by its SHA-256.

Only enabled points count, brought to the CRS of `--crs` (default: the SIRGAS 2000 / UTM zone
of the points). Photos with no verdict, a rejected one, or that disagree are `unsettled`.
Exit 0 written; 3 written, with no anchor at all; 1 unusable input.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyproj import CRS, Transformer

from ..domain.anchoring import AnchoringProfile, parse_anchoring_profile
from ..domain.anchors import Anchor, Point, set_document, spread
from ..domain.profile import MosaicError
from .building import sha256_of, write_json
from .reading import read_document

OK, NONE, UNUSABLE = 0, 3, 1
VERDICT = "_georref.sgv-verdict.json"
HEADER = "mapX,mapY,sourceX,sourceY,enable"
KNOWN = {"accepted", "reviewable"}


@dataclass
class Found:
    """What the inputs say of each photo: its verdict, its points, and who disagrees."""

    verdicts: dict[str, str] = field(default_factory=dict)
    points: dict[str, tuple[str, Path]] = field(default_factory=dict)  # photo -> kind, file
    disagree: dict[str, bool] = field(default_factory=dict)


def plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower())


def photo_of(name: str, photos: Mapping[str, str]) -> str | None:
    """The photo a file or a pair is of: the longest name it starts with. `photos`: plain name
    -> name. The manifest writes img_1 as img-1-operacional-landsat-tm."""
    called = plain(name)
    mine = [p for p in photos if called == p or called.startswith(f"{p}-")]
    return photos[max(mine, key=len)] if mine else None


Mark = tuple[int, Point, Point]  # its ID in QGIS, the pixel, the ground


def read_marks(path: Path) -> tuple[CRS, list[Mark]]:
    """The CRS and the enabled points of a QGIS Georeferencer file, which numbers them from 0."""
    lines = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()]
    declared = next((line[5:].strip() for line in lines if line.startswith("#CRS:")), "")
    body = [line for line in lines if line and not line.startswith("#")]
    if not declared or not body or not body[0].replace(" ", "").startswith(HEADER):
        raise MosaicError(f"{path.name}: sem a linha #CRS ou sem o cabeçalho {HEADER}")
    marks = []
    for number, line in enumerate(body[1:]):
        x, y, column, row, enable = (float(c) for c in line.split(",")[:5])
        if enable == 1:
            marks.append((number, (column, -row), (x, y)))
    return CRS.from_user_input(declared), marks


def read_points(path: Path) -> tuple[CRS, list[tuple[Point, Point]]]:
    crs, marks = read_marks(path)
    return crs, [(pixel, ground) for _, pixel, ground in marks]


def _delivery(folder: Path, photos: Mapping[str, str], found: Found) -> None:
    files = sorted(folder.glob(f"*{VERDICT}"))
    if not files:
        raise MosaicError(f"nenhum veredito em {folder}")
    here = {}
    for file in files:
        photo = photo_of(file.name.removesuffix(VERDICT), photos)
        if photo is not None:
            here[photo] = str(json.loads(file.read_text(encoding="utf-8"))["verdict"])
    found.verdicts |= here
    for file in sorted((folder / "pontos").glob("*.points")):
        photo = photo_of(file.stem, photos)
        if photo in here and here[photo] in KNOWN:
            found.points[photo] = here[photo], file


def _gathered(options: Mapping[str, Any], photos: Mapping[str, str]) -> Found:
    found = Found()
    for folder in options.get("delivery") or ():
        _delivery(Path(folder), photos, found)
    for file in options.get("check") or ():
        for row in json.loads(Path(file).read_text(encoding="utf-8"))["photos"]:
            photo = photo_of(row["photo_id"], photos)
            if photo is not None:
                found.disagree[photo] = row["status"] == "disagrees"
    for photo in [p for p, bad in found.disagree.items() if bad]:
        found.points.pop(photo, None)
    for pair in options.get("operator") or ():
        name, _, file = str(pair).partition("=")
        if name not in photos.values() or not file:
            raise MosaicError(f"--operator espera FOTO=ARQUIVO, com uma foto do mosaico: {pair}")
        found.points[name] = "operator", Path(file)
    return found


def common_crs(first: tuple[CRS, Point] | None, wanted: Any) -> CRS:
    """The CRS of the set: the one asked for, or the SIRGAS 2000 / UTM zone of a point."""
    if wanted is None and first is None:
        return CRS.from_epsg(4674)  # no anchor, no zone
    if wanted is not None:
        chosen = CRS.from_user_input(wanted)
    else:
        source, point = first or (CRS.from_epsg(4674), (0.0, 0.0))
        east, north = Transformer.from_crs(source, 4674, always_xy=True).transform(*point)
        zone = int((east + 180) // 6) + 1
        chosen = CRS.from_epsg((31960 if north < 0 else 31954) + zone)
    if not chosen.is_projected or chosen.axis_info[0].unit_conversion_factor != 1:
        raise MosaicError("as âncoras precisam de um CRS projetado, em metros")
    return chosen


def _anchors(
    found: Found, sizes: Mapping[str, tuple[int, int]], profile: AnchoringProfile, wanted: Any
) -> tuple[list[Anchor], CRS, list[dict[str, str]]]:
    read = {n: read_points(path) for n, (_, path) in sorted(found.points.items())}
    read = {n: (crs, points) for n, (crs, points) in read.items() if points}
    first = next(((crs, points[0][1]) for crs, points in read.values()), None)
    common = common_crs(first, wanted)
    anchors, sources = [], []
    for name, (crs, points) in read.items():
        kind, path = found.points[name]
        source = sha256_of(path)
        sources.append({"photo": name, "file": path.name, "sha256": source})
        to = Transformer.from_crs(crs, common, always_xy=True)
        for pixel, ground in spread(points, sizes[name], profile.cells):
            x, y = to.transform(*ground)
            anchors.append(
                Anchor(name, kind, pixel, (float(x), float(y)), profile.sigma(kind), source)
            )
    return anchors, common, sources


def anchors_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, out, delivery, check, operator, previous, crs."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe: um conjunto de âncoras não é alterado")
        document, file = read_document(path)
        sizes = {p["name"]: (int(p["width"]), int(p["height"])) for p in document["photos"]}
        raw = Path(options["profile"])
        profile = parse_anchoring_profile(json.loads(raw.read_text(encoding="utf-8")))
        found = _gathered(options, {plain(n): n for n in sizes})
        anchors, crs, sources = _anchors(found, sizes, profile, options.get("crs"))
        settled = {n for n, v in found.verdicts.items() if v in KNOWN and not found.disagree.get(n)}
        head = {
            "mosaic": {"sha256": sha256_of(file)},
            "crs": f"EPSG:{crs.to_epsg()}",
            "profile": {"profile_id": profile.profile_id, "sha256": sha256_of(raw)},
            "previous": None if not options.get("previous")
            else {"sha256": sha256_of(Path(options["previous"]))},
            "sources": sources,
            "unsettled": sorted(set(sizes) - settled),
        }  # fmt: skip
        made = set_document(anchors, sizes, profile.cells, head)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, made)
    kinds = [a.kind for a in anchors]
    report = {"ok": bool(anchors), "written": str(out), "crs": made["crs"],
              "anchors": {k: kinds.count(k) for k in sorted(set(kinds))},
              "photos": len(made["photos"]), "unsettled": made["unsettled"]}  # fmt: skip
    return report, OK if anchors else NONE
