"""`dsgeorref ops neighbour-check --attempt NAME MANIFEST VERDICTS DELIVERY ... --profile FILE
--out FILE [--request PEDIDO --next FILE]` (EPIC-112 Lote 3, ADR-074).

Every attempt of the cascade that was delivered, each with its manifest, its SGV verdicts and
the folder of its GeoTIFFs. The start is the cascade's own choice (D17) among the attempts
that have a file; the photos are then compared where they overlap (domain/neighbours.py), and
`neighbour-check` 1.0.0 is written with the attempt that counts per photo.

`--next` writes the request of one more round with the photos that still disagree and are in
`--request`, each excluding every source it was already tried with, though the SGV accepted
them. Nothing is written when none is left. Exit 0 every photo agrees or has no neighbour; 3
some disagree; 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import rasterio

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import cascade
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.checking import load

from ..domain import neighbours as nb
from ..domain.profile import MosaicError
from .neighbouring import Comparer

OK, SOME, UNUSABLE = 0, 3, 1


def delivered_file(folder: Path, stem: str) -> Path | None:
    """The photo's GeoTIFF in a projected CRS (the technical one), if it was delivered."""
    for path in sorted(folder.glob(f"{stem}_georref*.tif")):
        if path.name.endswith(".validity.tif"):
            continue
        with rasterio.open(path) as source:
            if source.crs is not None and source.crs.is_projected:
                return path
    return None


class Attempts:
    """The delivered attempts by photo, their files, and the sources each photo was tried with."""

    def __init__(self) -> None:
        self.options: dict[str, list[nb.Delivered]] = {}
        self.ranked: dict[str, list[tuple[Any, nb.Delivered]]] = {}
        self.files: dict[nb.Delivered, Path] = {}
        self.tried: dict[str, set[str]] = {}
        self.names: list[str] = []

    def add(self, number: int, given: Sequence[str]) -> None:
        name, manifest, verdicts, delivery = given
        if name in self.names:
            raise MosaicError(f"tentativa repetida: {name}")
        self.names.append(name)
        assets = {a["asset_id"]: a for a in load(Path(manifest), "manifesto")["assets"]}
        for photo, found in cascade.attempts_of(Path(manifest), Path(verdicts), number).items():
            path = delivered_file(Path(delivery), Path(assets[photo]["path"]).stem)
            for attempt in found:
                self.tried.setdefault(photo, set()).add(attempt.source_id)
                rank = cascade.rank_of(attempt)
                if path is None or rank is None:
                    continue
                item = nb.Delivered(
                    photo, name, attempt.source_id, attempt.pair_id, attempt.verdict, rank
                )
                self.options.setdefault(photo, []).append(item)
                self.ranked.setdefault(photo, []).append((attempt, item))
                self.files[item] = path

    def start(self) -> dict[str, nb.Delivered]:
        chosen = {}
        for photo, ranked in self.ranked.items():
            best = cascade.best_of([attempt for attempt, _ in ranked])
            chosen[photo] = next(item for attempt, item in ranked if attempt is best)
        return chosen


def _next(document: Mapping[str, Any], tried: Mapping[str, set[str]], options: Any) -> list[str]:
    if options.get("next") is None:
        return []
    if options.get("request") is None:
        raise MosaicError("--next exige --request")
    bent = [p["photo_id"] for p in document["photos"] if p["status"] == nb.DISAGREES]
    sources = {photo: tried[photo] for photo in bent}
    return cascade.again_file(Path(options["request"]), sources, Path(options["next"]))


def neighbour_file(
    given: Sequence[Sequence[str]], options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: profile, out, request, next."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        raw = Path(options["profile"]).read_bytes()
        profile = nb.parse_neighbour_profile(json.loads(raw))
        attempts = Attempts()
        for number, one in enumerate(given, start=1):
            attempts.add(number, one)
        start = attempts.start()
        compare = Comparer(attempts.files, profile)
        chosen = nb.resolve(attempts.options, start, compare, profile)
        named = {"profile_id": profile.profile_id, "sha256": hashlib.sha256(raw).hexdigest()}
        document = nb.check_document(named, start, chosen, compare, profile.max_mismatch_m)
        again = _next(document, attempts.tried, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {
        "ok": True,
        "summary": document["summary"],
        "disagreeing": [p["photo_id"] for p in document["photos"] if p["status"] == nb.DISAGREES],
        "again": again,
        "written": str(out),
    }
    return report, SOME if report["disagreeing"] else OK
