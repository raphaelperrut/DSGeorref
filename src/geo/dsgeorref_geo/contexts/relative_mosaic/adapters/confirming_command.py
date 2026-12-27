"""`dsgeorref ops neighbour-confirm --check FILE --final DIR --attempt NAME MANIFEST VERDICTS
DELIVERY ... --profile FILE --out FILE` (EPIC-101, ADR-075 D16).

The photos of a delivery that is done stay as they are; each photo of the attempts that is not
among them enters only if it agrees with the ones it overlaps (domain/neighbours.py, the same
limit). That is the one proof there is, without ground truth, for a photo the SGV sent to
review. A photo that overlaps none has no proof, and stays out. One that enters counts as a
neighbour for the next ones, so a strip is confirmed from its end inwards.

--check is the last `neighbour-check` and --final the folder of the files that count. Writes a
new `neighbour-check` with the old photos and the ones that entered. Exit 0 some photo entered;
3 none; 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.checking import load
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.delivered_image import (
    delivered_file,
)

from ..domain import neighbours as nb
from ..domain.profile import MosaicError
from .neighbour_command import OK, SOME, UNUSABLE, Attempts
from .neighbouring import Comparer


def _settled(
    document: Mapping[str, Any], final: Path, stems: Mapping[str, str]
) -> tuple[dict[str, nb.Delivered], dict[str, nb.Delivered], dict[nb.Delivered, Path]]:
    """The photos of the last check: the attempt each started from, the one that counts and
    its file."""
    start, chosen, files = {}, {}, {}
    for row in document["photos"]:
        photo = str(row["photo_id"])
        told = (str(row["source_id"]), str(row["pair_id"]), str(row["verdict"]), 0)
        item = nb.Delivered(photo, str(row["attempt"]), *told)
        path = delivered_file(final, stems[photo])
        if path is None:
            raise MosaicError(f"{photo}: sem GeoTIFF em {final}")
        before = row["changed_from"]
        start[photo] = item if before is None else nb.Delivered(photo, str(before), *told)
        chosen[photo], files[item] = item, path
    return start, chosen, files


def confirm_file(
    given: Sequence[Sequence[str]], options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: check, final, profile, out."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        raw = Path(options["profile"]).read_bytes()
        profile = nb.parse_neighbour_profile(json.loads(raw))
        attempts, stems = Attempts(), {}
        for number, one in enumerate(given, start=1):
            attempts.add(number, one)
            for asset in load(Path(one[1]), "manifesto")["assets"]:
                stems[str(asset["asset_id"])] = Path(asset["path"]).stem
        check = load(Path(options["check"]), "conferência entre vizinhas")
        start, settled, files = _settled(check, Path(options["final"]), stems)
        new = {p: o for p, o in attempts.options.items() if p not in settled}
        compare = Comparer(files | attempts.files, profile)
        chosen, scores = nb.confirm(settled, new, compare, profile.max_mismatch_m)
        came = {p: chosen[p] for p in sorted(set(chosen) - set(settled))}
        named = {"profile_id": profile.profile_id, "sha256": hashlib.sha256(raw).hexdigest()}
        document = nb.check_document(named, start | came, chosen, compare, profile.max_mismatch_m)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    if came:
        out.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(document, indent=2, ensure_ascii=False)
        out.write_text(text + "\n", encoding="utf-8")
    report = {
        "ok": True,
        "summary": document["summary"],
        "confirmed": {
            p: {"attempt": item.attempt, "pair_id": item.pair_id, "mismatch_m": scores[p]}
            for p, item in came.items()
        },
        "left_out": {p: scores[p] for p in sorted(set(new) - set(came))},  # None: no neighbour
        "written": str(out) if came else None,
    }
    return report, OK if came else SOME
