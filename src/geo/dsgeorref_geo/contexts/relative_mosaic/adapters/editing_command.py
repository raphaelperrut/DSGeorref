"""`dsgeorref ops relative-mosaic-anchor-edit MOSAIC --previous FILE --adjusted FILE --profile
FILE [--points DIR] [--remove PHOTO ...] (--preview FILE | --accept FILE --out FILE
--adjusted-out FILE)` (EPIC-100 Lote 2, ADR-076 D7, REQ-ANC-008): points a person placed on the
photos in QGIS, in two steps.

- `--preview` says what the edit would change and changes nothing: which photos move and how far,
  how sure each would be, which points contradict the anchors there were;
- `--accept` does it, from a preview of the very same inputs: the points, the set or the
  mosaic changed since, or a preview that says `contradicts`, are refused.

`--previous` is the anchor set the edit starts from and `--adjusted` its adjustment. DIR has one
`.points` file per photo, named after it. The points of a photo take the place of the ones it
had; `--remove` takes a photo's anchors away. The result is another anchor set, which says the
one it replaces, and another adjustment, where only the components with an edited photo are
solved again. No file is ever overwritten. Exit 0 it helps, or it was accepted; 3 it changes
nothing, contradicts, or was refused; 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import CRS, Transformer

from ..domain.anchoring import AnchoringProfile, parse_anchoring_profile
from ..domain.anchors import Anchor, parse_set, set_document, spread
from ..domain.editing import impact
from ..domain.profile import MosaicError
from .anchoring_command import adjusted, adjusted_document
from .anchors_command import Mark, common_crs, photo_of, plain, read_marks
from .building import sha256_of, write_json
from .jointly import applied, similarity
from .reading import Stored, read_stored

OK, NOT, UNUSABLE = 0, 3, 1
IMPACT_VERSION = "1.0.0"
SLIP_M = 500.0  # a point this far from where the others of its photo put it was misplaced
FEW = 4  # points: with fewer nobody can say which one is wrong


@dataclass(frozen=True)
class Edit:
    """The inputs, and what comes out of them."""

    stored: Stored
    before: Mapping[str, Any]
    anchors: dict[str, Any]  # the new set
    adjusted: dict[str, Any]  # the new adjustment, but for the SHA-256 of the set
    impact: dict[str, Any]


def slip(marks: Sequence[Mark]) -> dict[str, Any] | None:
    """The point that does not go with the others of its photo, if there is one."""
    if len(marks) < FEW:
        return None
    pixels = np.array([[p[0], -p[1]] for _, p, _ in marks], np.float64)
    ground = np.array([g for _, _, g in marks], np.float64)
    ground = ground - ground.mean(axis=0)
    tries = []
    for k in range(len(marks)):
        rest = np.arange(len(marks)) != k
        matrix = similarity(pixels[rest], ground[rest])
        off = np.hypot(*(applied(matrix, pixels) - ground).T)
        tries.append((float(off[rest].max()), float(off[k]), marks[k][0]))
    among, away, number = min(tries)
    if away <= max(SLIP_M, 3 * among):
        return None
    return {"point": number, "off_m": round(away, 1)}


def _files(folder: Path, photos: Mapping[str, str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(folder.glob("*.points")):
        photo = photo_of(path.stem, photos)
        if photo is None:
            raise MosaicError(f"{path.name}: nenhuma foto do mosaico tem esse nome")
        if photo in found:
            raise MosaicError(f"dois arquivos de pontos para {photo}")
        found[photo] = path
    if not found:
        raise MosaicError(f"nenhum .points em {folder}")
    return found


class _Edits:
    """The new anchors and a row for each edited photo."""

    def __init__(self, sizes: Mapping[str, tuple[int, int]], profile: AnchoringProfile) -> None:
        self.sizes, self.profile = sizes, profile
        self.anchors: list[Anchor] = []
        self.sources: list[dict[str, str]] = []
        self.rows: list[dict[str, Any]] = []

    def place(self, photo: str, path: Path, crs: CRS, had: bool) -> None:
        declared, marks = read_marks(path)
        if len(marks) < 2:
            raise MosaicError(f"{path.name}: marque pelo menos dois pontos (melhor: quatro)")
        to = Transformer.from_crs(declared, crs, always_xy=True)
        there = [(n, p, (float(x), float(y))) for n, p, g in marks for x, y in [to.transform(*g)]]
        source = sha256_of(path)
        sigma = self.profile.sigma("operator")
        used = spread([(p, g) for _, p, g in there], self.sizes[photo], self.profile.cells)
        self.anchors += [Anchor(photo, "operator", p, g, sigma, source) for p, g in used]
        self.sources.append({"photo": photo, "file": path.name, "sha256": source})
        self.rows.append({"photo": photo, "action": "replaced" if had else "placed",
                          "source_sha256": source, "points": len(marks), "used": len(used),
                          "slip": slip(there)})  # fmt: skip

    def remove(self, photo: str) -> None:
        self.rows.append({"photo": photo, "action": "removed", "source_sha256": None,
                          "points": 0, "used": 0, "slip": None})  # fmt: skip


def _crs(previous: Mapping[str, Any], files: Mapping[str, Path]) -> CRS:
    """The CRS of the set there was; one with no anchor has no zone yet, and takes the points'."""
    crs = CRS.from_user_input(previous["crs"])
    if crs.is_projected:
        return crs
    declared, marks = read_marks(next(iter(files.values())))
    return common_crs((declared, marks[0][2]) if marks else None, None)


def _edited(
    previous: Mapping[str, Any], sizes: Mapping[str, tuple[int, int]], profile: AnchoringProfile,
    options: Mapping[str, Any],
) -> tuple[list[Anchor], list[dict[str, Any]], CRS, list[dict[str, Any]]]:  # fmt: skip
    """The anchors of the new set, its sources, its CRS and the row of each edited photo."""
    names = {plain(n): n for n in sizes}
    files = _files(Path(options["points"]), names) if options.get("points") else {}
    gone = list(dict.fromkeys(options.get("remove") or ()))
    old = parse_set(previous, sizes)
    have = {a.photo for a in old}
    if set(gone) - have or set(gone) & set(files) or not (gone or files):
        raise MosaicError("--points e --remove: algo a editar, e só tira a foto que tem âncora")
    crs = _crs(previous, files)
    edits = _Edits(sizes, profile)
    for photo, path in files.items():
        edits.place(photo, path, crs, photo in have)
    for photo in gone:
        edits.remove(photo)
    touched = set(files) | set(gone)
    anchors = [a for a in old if a.photo not in touched] + edits.anchors
    sources = [s for s in previous["sources"] if s["photo"] not in touched] + edits.sources
    return anchors, sorted(sources, key=lambda s: str(s["photo"])), crs, edits.rows


def _same(name: str, given: Any, sha: str) -> None:
    if given != sha:
        raise MosaicError(f"{name} não é deste conjunto: refaça os passos anteriores")


def _again(
    stored: Stored, made: Mapping[str, Any], before: Mapping[str, Any],
    profile: AnchoringProfile, touched: set[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:  # fmt: skip
    """The new adjustment and the components solved again: only the ones with an edited photo;
    the others are as they were."""
    again, placed = adjusted(stored, made, profile, touched)
    done = {c["id"]: c for c in again}
    inside = {n for c in again for p in c["parts"] for n in p["photos"]}
    kept = {p["name"]: {k: v for k, v in p.items() if k != "name"}
            for p in before["photos"] if p["name"] not in inside}  # fmt: skip
    known = {c["id"] for c in before["components"]}
    whole = [done.get(c["id"], c) for c in before["components"]]
    whole += [c for c in again if c["id"] not in known]
    after = adjusted_document({k: before[k] for k in ("mosaic", "anchors", "profile")}
                              | {"crs": made["crs"]}, whole, kept | placed, made["unsettled"],
                              profile.max_uncertainty_m)  # fmt: skip
    return after, again


def _made(path: Path, options: Mapping[str, Any]) -> Edit:
    stored = read_stored(path)
    raws = [Path(options[k]) for k in ("previous", "adjusted", "profile")]
    previous, before, raw = (json.loads(p.read_text(encoding="utf-8")) for p in raws)
    profile = parse_anchoring_profile(raw)
    mosaic, base = sha256_of(stored.file), sha256_of(raws[0])
    _same("--previous", previous["mosaic"]["sha256"], mosaic)
    _same("--adjusted", before["anchors"]["sha256"], base)
    _same("--adjusted", before["profile"]["sha256"], sha256_of(raws[2]))
    sizes = {n: f.size for n, f in stored.frames.items()}
    anchors, sources, crs, rows = _edited(previous, sizes, profile, options)
    head = {k: previous[k] for k in ("mosaic", "profile", "unsettled")}
    head |= {"crs": f"EPSG:{crs.to_epsg()}", "previous": {"sha256": base}, "sources": sources}
    made = set_document(anchors, sizes, profile.cells, head)

    after, again = _again(stored, made, before, profile, {r["photo"] for r in rows})
    text = json.dumps(made, sort_keys=True, ensure_ascii=False)
    result = {
        "schema_version": IMPACT_VERSION,
        "role": "preview",
        "mosaic": {"sha256": mosaic},
        "previous": {"sha256": base},
        "edits": rows,
        **impact(before, after, again, any(r["slip"] for r in rows)),
        "result_digest": hashlib.sha256(text.encode()).hexdigest(),
    }
    return Edit(stored, before, made, after, result)


def _told(edit: Edit) -> dict[str, Any]:
    keys = ("verdict", "edits", "affected", "missing", "new_conflicts")
    return {k: edit.impact[k] for k in keys}


def _fresh(*paths: Any) -> list[Path]:
    given = [Path(p) for p in paths]
    for path in given:
        if path.exists():
            raise MosaicError(f"{path.name} já existe: nada é regravado")
        path.parent.mkdir(parents=True, exist_ok=True)
    return given


def _preview(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    (out,) = _fresh(options["preview"])
    edit = _made(path, options)
    write_json(out, edit.impact)
    helps = edit.impact["verdict"] == "helps"
    return {"ok": helps, "written": str(out), **_told(edit)}, OK if helps else NOT


def _accept(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    if not options.get("out") or not options.get("adjusted_out"):
        raise MosaicError("--accept precisa de --out e --adjusted-out")
    out, beside = _fresh(options["out"], options["adjusted_out"])
    seen = json.loads(Path(options["accept"]).read_text(encoding="utf-8"))
    edit = _made(path, options)
    if seen != json.loads(json.dumps(edit.impact)):
        why = "a prévia não é mais esta: algo mudou depois dela; faça outra"
        return {"ok": False, "refused": why, **_told(edit)}, NOT
    if edit.impact["verdict"] == "contradicts":
        why = "os pontos se contradizem com as âncoras: corrija e faça outra prévia"
        return {"ok": False, "refused": why, **_told(edit)}, NOT
    write_json(out, edit.anchors)
    write_json(beside, edit.adjusted | {"anchors": {"sha256": sha256_of(out)}})
    return {"ok": True, "written": [str(out), str(beside)], **_told(edit)}, OK


def anchor_edit_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: previous, adjusted, profile, points, remove, preview, accept, out,
    adjusted_out."""
    try:
        if bool(options.get("preview")) == bool(options.get("accept")):
            raise MosaicError("diga --preview ou --accept, um dos dois")
        return _preview(path, options) if options.get("preview") else _accept(path, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
