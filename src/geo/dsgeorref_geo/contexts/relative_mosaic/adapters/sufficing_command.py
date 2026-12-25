"""`dsgeorref ops relative-mosaic-anchor-plan MOSAIC --anchors FILE --profile FILE --sufficiency
FILE --out FILE [--gsd-m M]` (EPIC-100 Lote 1, ADR-076 D6, REQ-ANC-006, REQ-ANC-007): whether
the anchors are enough to place the photos still without a file and, when they are not, on which
photos a person should place points, in order, and what each would change.

Writes `anchor-plan` 1.0.0, one row per part of the mosaic: the four criteria (uncertainty,
coverage, conditioning, diversity), the anchored photos with how far each disagrees and what it
still weighs, the conflicts by type, and `next`. It only advises (role `advice`): no anchor is
made or changed, no image opened, nothing delivered touched. `--gsd-m`, metres per pixel of the
photos, is needed when nothing holds any part yet. The file is never overwritten. Exit 0 no
point is needed; 3 some would help, or a conflict is open; 1 unusable input.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from statistics import median
from typing import Any

from ..domain.anchoring import parse_anchoring_profile
from ..domain.profile import MosaicError
from ..domain.sufficiency import conflicts, criteria, parse_sufficiency_profile
from .anchoring_command import components_of
from .building import sha256_of, write_json
from .grounding import Given, Grounded
from .reading import read_stored
from .sufficing import Outlook, plan

OK, SOME, UNUSABLE = 0, 3, 1
PLAN_VERSION = "1.0.0"


def _verdict(missing: list[str], chosen: list[Any], stop: str, open_: bool) -> str:
    if open_:
        return "conflict"
    if not missing:
        return "nothing_to_place"
    if chosen:
        return "mark"
    return "enough" if stop == "reached" else "no_gain"


def _row(
    name: str, outlook: Outlook, unsettled: set[str], told: list[dict[str, Any]],
    profile: Mapping[str, Any],
) -> dict[str, Any]:  # fmt: skip
    missing = sorted(unsettled & set(outlook.photos))
    now, anchored = outlook.standing(missing), outlook.anchored()
    rows = criteria(now, outlook.edges, profile)
    chosen, stop = plan(outlook, missing, profile) if missing else ([], "reached")
    tie = any(c["type"] == "tie" for c in told)
    return {
        "id": name,
        "photos": len(outlook.photos),
        "missing": missing,
        "verdict": _verdict(missing, chosen, stop, tie),
        "criteria": rows,
        "anchored": anchored,
        "conflicts": told,
        "next": chosen,
        "stop": stop,
    }


Part = tuple[str, Given, Grounded, int]  # its id, what pulls it, and how many the component has


def _metres(parts: list[Part], held: Mapping[str, Outlook], gsd_m: float | None) -> float:
    """How many metres a work pixel has where nothing says it: what was given, or as the others."""
    if gsd_m is not None and parts:
        return gsd_m * parts[0][1][3]
    if held:
        return median(o.unit for o in held.values())
    raise MosaicError("nenhuma parte tem âncora: diga o tamanho do pixel com --gsd-m")


def _rows(
    parts: list[Part], unsettled: set[str], profile: Mapping[str, Any], gsd_m: float | None
) -> list[dict[str, Any]]:
    held = {n: Outlook(p, g, 1.0) for n, g, p, _ in parts if p.to_ground}
    rows = []
    for name, given, part, count in parts:
        outlook = held.get(name) or Outlook(part, given, _metres(parts, held, gsd_m))
        told = conflicts(part.anchored if part.to_ground else [], part.quarantined, count)
        rows.append(_row(name, outlook, unsettled, told, profile))
    return rows


def _read(path: Path, options: Mapping[str, Any]) -> tuple[list[Part], dict[str, Any], set[str]]:
    """The parts, the head of the document with the profile in it, and the photos to place."""
    stored = read_stored(path)
    raws = [Path(options[k]) for k in ("anchors", "profile", "sufficiency")]
    document, first, second = (json.loads(p.read_text(encoding="utf-8")) for p in raws)
    anchoring, profile = parse_anchoring_profile(first), parse_sufficiency_profile(second)
    sha = sha256_of(stored.file)
    if document["mosaic"]["sha256"] != sha:
        raise MosaicError("as âncoras são de outro mosaico: refaça o relative-mosaic-anchors")
    parts = [
        (f"{name}/{k}", given, part, len(solved))
        for name, given, solved in components_of(stored, document, anchoring)
        for k, part in enumerate(solved, 1)
    ]
    head = {
        "mosaic": {"sha256": sha},
        "anchors": {"sha256": sha256_of(raws[0])},
        "profile": {"profile_id": anchoring.profile_id, "sha256": sha256_of(raws[1])},
        "sufficiency": {"profile_id": profile["profile_id"], "sha256": sha256_of(raws[2])},
    }
    return parts, {"head": head, "profile": profile}, set(document["unsettled"])


def _report(made: Mapping[str, Any], out: Path) -> dict[str, Any]:
    rows = made["parts"]
    asked = [n["photo"] for r in rows for n in r["next"]]
    quiet = all(r["verdict"] in ("enough", "nothing_to_place") for r in rows)
    return {
        "ok": quiet and not made["alone"],
        "written": str(out),
        "mark": asked,
        "alone": made["alone"],
        "verdicts": {r["id"]: r["verdict"] for r in rows},
        "conflicts": sum(len(r["conflicts"]) for r in rows),
    }


def anchor_plan_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: anchors, profile, sufficiency, out, gsd_m."""
    try:
        out, gsd = Path(options["out"]), options.get("gsd_m")
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        if gsd is not None and not 0.01 <= float(gsd) <= 100:
            raise MosaicError("--gsd-m entre 0.01 e 100")
        parts, given, unsettled = _read(path, options)
        rows = _rows(parts, unsettled, given["profile"], None if gsd is None else float(gsd))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    inside = {n for _, _, part, _ in parts for n in part.photos}
    alone = sorted(unsettled - inside)
    made = {"schema_version": PLAN_VERSION, "role": "advice", **given["head"],
            "parts": rows, "alone": alone}  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, made)
    report = _report(made, out)
    return report, OK if report["ok"] else SOME
