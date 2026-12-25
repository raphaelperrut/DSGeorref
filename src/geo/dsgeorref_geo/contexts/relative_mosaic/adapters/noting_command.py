"""`dsgeorref ops relative-mosaic-notes MOSAIC --adjusted FILE --notes DIR --profile FILE --out
FILE [--names FILE]` (EPIC-099 Lote 4, ADR-076 D5): the photos the adjusted mosaic could not
place, placed by the numbers written on them and on the ones around (domain/noting.py) and,
failing that, by the names of places (`--names`, from `ops relative-mosaic-names`).

Writes `noted-positions` 1.0.0: the suggestions of the adjustment as they came and, with `by`
(`numbers`, `between` or `names`), the ones found here. Like the adjustment, it is only where to
look (role `bootstrap`), for `ops lot-look-again`. Exit 0 every photo has a suggestion; 3 some
do not; 1 unusable input. The file is never overwritten.
"""

import json
from collections.abc import Mapping
from math import atan2, degrees, hypot
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer

from ..domain import naming
from ..domain import noting as nt
from ..domain.locating import half_turn
from ..domain.profile import MosaicError
from .building import sha256_of, write_json
from .reading import read_document

OK, SOME, UNUSABLE = 0, 3, 1
PROFILE_VERSION = "1.0.0"
NOTED_VERSION = "1.0.0"
LIMITS = {
    "error_m": (10.0, 5000.0),
    "max_disagreement_m": (100.0, 10_000.0),
    "names_error_m": (100.0, 10_000.0),
    "max_uncertainty_m": (100.0, 20_000.0),
}


def parse_noting_profile(document: Any) -> dict[str, Any]:
    keys = {"schema_version", "profile_id", *LIMITS}
    if not keys <= set(document) or set(document) - keys - {"provisional", "note"}:
        raise MosaicError(f"perfil das anotações: chaves {', '.join(sorted(keys))}")
    if document["schema_version"] != PROFILE_VERSION:
        raise MosaicError(f"perfil das anotações: schema_version deve ser {PROFILE_VERSION}")
    for name, (low, high) in LIMITS.items():
        value = document[name]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise MosaicError(f"perfil das anotações: {name} é um número")
        if not low <= value <= high:
            raise MosaicError(f"perfil das anotações: {name} entre {low} e {high}")
    return dict(document)


def _known(
    adjusted: Mapping[str, Any], sizes: Mapping[str, tuple[int, int]]
) -> dict[str, nt.Placed]:
    """The photos the adjustment placed: centre, turn and sides on the ground."""
    settled = {s["name"] for s in adjusted["suggestions"]}
    known = {}
    for row in adjusted["photos"]:
        if row["name"] in settled:
            continue  # itself only a suggestion
        width, height = sizes[row["name"]]
        points = np.array([[0.5, 0.5], [0, 0.5], [1, 0.5], [0.5, 0], [0.5, 1]])
        pixels = np.vstack([points.T * [[width], [height]], [1] * 5])
        u, v, w = np.asarray(row["to_ground"]) @ pixels
        x, y = u / w, v / w
        side = float(hypot(x[2] - x[1], y[2] - y[1])), float(hypot(x[4] - x[3], y[4] - y[3]))
        turn = atan2(y[2] - y[1], x[2] - x[1])
        centre = float(x[0]), float(y[0])
        known[row["name"]] = nt.Placed(centre, turn, side, float(row["uncertainty_m"]))
    return known


def _notes(folder: Path, photos: Mapping[str, Mapping[str, Any]]) -> dict[str, nt.Notes]:
    documents = {}
    for name, photo in photos.items():
        path = folder / f"{name}.json"
        if path.is_file():
            document = json.loads(path.read_text(encoding="utf-8"))
            if document["photo"]["sha256"] != photo["sha256"]:
                raise MosaicError(f"{path.name}: leitura de outra foto")
            documents[name] = document
    digits = nt.figures(documents.values())
    return {name: nt.notes_of(d, digits) for name, d in documents.items()}


def _suggestion(name: str, at: nt.Point, turn: float, unsure: float, by: str) -> dict[str, Any]:
    return {
        "name": name,
        "longitude": round(at[0], 5),
        "latitude": round(at[1], 5),
        "turn_deg": half_turn(-degrees(turn)),
        "uncertainty_m": round(unsure, 1),
        "by": by,
    }


def _named(
    path: Any, missing: list[str], side: nt.Point, profile: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The photos that the names written on them place."""
    if path is None:
        return []
    found = []
    for photo in json.loads(Path(path).read_text(encoding="utf-8"))["photos"]:
        if photo["name"] in missing:
            at = naming.placed(photo["terms"], side, float(profile["max_disagreement_m"]))
            if at is not None:
                error = float(profile["names_error_m"])
                found.append(_suggestion(photo["name"], at[0], at[1], error, "names"))
    return found


def _placed(
    document: Mapping[str, Any], adjusted: Mapping[str, Any], options: Mapping[str, Any],
    profile: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:  # fmt: skip
    photos = {p["name"]: p for p in document["photos"]}
    sizes = {n: (int(p["width"]), int(p["height"])) for n, p in photos.items()}
    known = _known(adjusted, sizes)
    if not known:
        raise MosaicError(
            "o ajuste não posicionou nenhuma foto: as anotações não têm de onde partir"
        )
    notes = _notes(Path(options["notes"]), photos)
    error, limit = float(profile["error_m"]), float(profile["max_disagreement_m"])
    solver = nt.Solver(notes, known, error, limit)
    missing = sorted(r["name"] for r in adjusted["without_suggestion"])
    to = Transformer.from_crs(adjusted["crs"], 4674, always_xy=True)
    found = []
    for name, at in solver.solve(missing).items():
        if at.uncertainty_m <= profile["max_uncertainty_m"]:
            degrees_at = to.transform(*at.centre)
            found.append(_suggestion(name, degrees_at, at.turn, at.uncertainty_m, at.by))
    left = [n for n in missing if n not in {f["name"] for f in found}]
    found += _named(options.get("names"), left, solver.side, profile)
    told = {"own_numbers": sum(n.own is not None for n in notes.values()),
            "numbers_around": sum(len(n.around) for n in notes.values()),
            "stretch": round(solver.stretch, 3)}  # fmt: skip
    return sorted(found, key=lambda f: str(f["name"])), told


def notes_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: adjusted, notes, profile, out, names."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        document, file = read_document(path)
        source, raw = Path(options["adjusted"]), Path(options["profile"])
        adjusted = json.loads(source.read_text(encoding="utf-8"))
        if adjusted.get("role") != "bootstrap" or adjusted["mosaic"]["sha256"] != sha256_of(file):
            raise MosaicError("--adjusted é o relative-mosaic-adjust deste mosaico")
        profile = parse_noting_profile(json.loads(raw.read_text(encoding="utf-8")))
        found, told = _placed(document, adjusted, options, profile)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    have = {f["name"] for f in found}
    left = [r for r in adjusted["without_suggestion"] if r["name"] not in have]
    made = {
        "schema_version": NOTED_VERSION,
        "role": "bootstrap",
        "mosaic": adjusted["mosaic"],
        "adjusted": {"sha256": sha256_of(source)},
        "profile": {"profile_id": profile["profile_id"], "sha256": sha256_of(raw)},
        "read": told,
        "suggestions": [s | {"by": "mosaic"} for s in adjusted["suggestions"]] + found,
        "without_suggestion": left,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, made)
    by = {k: sum(f["by"] == k for f in found) for k in ("numbers", "between", "names")}
    report = {"ok": not left, "written": str(out), "found": by, "read": told,
              "without_suggestion": left}  # fmt: skip
    return report, SOME if left else OK
