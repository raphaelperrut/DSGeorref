"""`dsgeorref ops relative-mosaic-place TRIAGEM --mosaic MOSAICO --out FILE [--candidate MI]
[--min-lead N]` (EPIC-112 Lote 3, ADR-074).

Reads the `triagem.json` of `ops reference-triage` with the AI matchers and the relative
mosaic it searched for (bound by the raster's SHA-256), and writes `photo-positions` 1.0.0:
the centre of each photo, for the windows of the lot (`lote-cascata.ps1 -Posicoes`). Only a
candidate that stands out is taken alone (domain/placing.py); `--candidate` is the operator's
choice. Exit 0 written; 3 no candidate stands out, or a photo is out of the mosaic; 1 unusable.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..domain import placing
from ..domain.profile import MosaicError

OK, SOME, UNUSABLE = 0, 3, 1


def _document(path: Path, name: str) -> tuple[Any, str]:
    file = path / name if path.is_dir() else path
    raw = file.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _component(mosaic: Mapping[str, Any], sha256: str) -> Mapping[str, Any]:
    for component in mosaic["mosaics"]:
        if component.get("raster_sha256") == sha256:
            return dict(component)
    raise MosaicError("a triagem procurou outro mosaico relativo")


def _chosen(triage: Mapping[str, Any], options: Mapping[str, Any]) -> tuple[Any, str | None]:
    """The candidate to use, or why none is."""
    candidates, wanted = triage["candidates"], options.get("candidate")
    if wanted is not None:
        for candidate in candidates:
            if candidate["mi"] == str(wanted):
                return candidate, None
        raise MosaicError(f"a folha {wanted} não está entre as candidatas")
    if not triage["complete"]:
        return None, "a triagem não terminou: rode de novo para continuar"
    why = placing.clear(candidates, float(options.get("min_lead") or placing.MIN_LEAD))
    return (candidates[0] if why is None else None), why


def place_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: mosaic, out, candidate, min_lead."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        triage, triage_sha = _document(path, "triagem.json")
        mosaic, mosaic_sha = _document(Path(options["mosaic"]), "mosaico-relativo.json")
        component = _component(mosaic, triage["mosaic"]["sha256"])
        candidate, why = _chosen(triage, options)
        if candidate is None:
            return {"ok": False, "problems": [f"{why}; confirme com --candidate MI"]}, SOME
        sizes = {p["name"]: (int(p["width"]), int(p["height"])) for p in mosaic["photos"]}
        canvas = int(component["width"]), int(component["height"])
        found = placing.placed(candidate["footprint"], canvas, component["to_mosaic"], sizes)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    left = sorted(set(sizes) - set(found))
    document = {
        "schema_version": placing.POSITIONS_VERSION,
        "triage": {"sha256": triage_sha, "profile": triage["profile"]},
        "mosaic": {"sha256": mosaic_sha, "component": component["id"]},
        "sheet": {k: candidate[k] for k in ("mi", "inom", "inliers", "inliers_by_matcher")},
        "chosen_by": "operator" if options.get("candidate") is not None else "lead",
        "photos": [
            {"name": n, "longitude": round(x, 5), "latitude": round(y, 5)}
            for n, (x, y) in found.items()
        ],
        "without_position": left,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {"ok": not left, "sheet": document["sheet"], "photos": len(found), "written": str(out),
              "without_position": left}  # fmt: skip
    return report, SOME if left else OK
