"""The relative mosaic of a lot, as its report shows it (EPIC-102 Lote 1, ADR-078 D2): which
photos are tied to which, in how many parts, and what the verifier said of each. Read from
`mosaico-relativo.json` and `veredito.json` (BC-008); no image is opened.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot.inputs import read

NAME = "mosaico-relativo.json"


def _verdicts(path: Any) -> dict[frozenset[str], Mapping[str, Any]]:
    """By the photos it judged: a part that is one group whole was judged as that group, whose
    image is another. The groups are beside the verdict, and it names them by their SHA-256."""
    if not path or not Path(path).is_file():
        return {}
    judged, groups = read(Path(path)), Path(path).parent / "grupos" / NAME
    if not groups.is_file():
        return {}
    raw = groups.read_bytes()
    if hashlib.sha256(raw).hexdigest() != judged["mosaic_sha256"]:
        return {}
    photos = {m["id"]: frozenset(m["photos"]) for m in json.loads(raw)["mosaics"]}
    return {photos[m["id"]]: m for m in judged["mosaics"]}


def _shown(folder: Any, verdict: Any) -> dict[str, Any] | None:
    if not folder or not (Path(folder) / NAME).is_file():
        return None
    document, judged = read(Path(folder) / NAME), _verdicts(verdict)
    parts, links = [], []
    for part in document["mosaics"]:
        edges = part["quality"]["edges"]
        count = Counter(n for e in edges for n in (e["a"], e["b"]))
        said = judged.get(frozenset(part["photos"]))
        links += [[e["a"], e["b"], e["inliers"]] for e in edges]
        parts.append({
            "id": part["id"],
            "photos": len(part["photos"]),
            "links": len(edges),
            "residual_px": part["quality"]["residual_median_px"],
            "verdict": None if said is None else said["verdict"],
            "holding": [] if said is None else list(said["articulation_photos"]),
            "single": sorted(n for n in part["photos"] if count[n] == 1),
        })  # fmt: skip
    alone = sorted(x["photo"] for x in document["left_out"])
    parts.sort(key=lambda p: (-p["photos"], p["id"]))
    return {"parts": parts, "links": links, "alone": alone}


def mosaic(folder: Any, verdict: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """None when the lot has no mosaic. It is one more thing in the report: when it cannot be
    read, the report goes out without it and says why."""
    try:
        return _shown(folder, verdict), []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return None, [f"sem o mosaico no relatório: {error!r}"]
