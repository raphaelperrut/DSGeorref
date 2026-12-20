"""`dsgeorref ops gcps-export` and `ops gcps-import` (EPIC-063 Lote 2, ADR-070 D6-D8,
REQ-GCP-002).

`gcps-export RUN --out DIR [--pair ID ...] [--target-crs EPSG] [--by NOME]`: for each pair of
a run folder with its candidate (`<par>.json`) and selection (`<par>.gcps.json`), version 1
of the typed GCPs and its files (control_points_files.py), with a manifest
(`<set>-v<N>.gcp-export.json`, `gcp-export` 1.0.0: each file's format, size and SHA-256).
`--gcps FILE` exports a version already made (one from `gcps-import`) instead.

`gcps-import FILE --gcps VERSION --out DIR --by NOME [--reason TEXT]`: a file the operator
edited (in QGIS, say) against the version it came from. Each row is compared with its point:
a used point disabled is `rejected` (with the file's reason, `--reason`, or "desligado no
arquivo"); a discarded or rejected point enabled is `reinstated`; a used point the operator
added, then disabled, is `withdrawn`; a measured coordinate that changed is `moved`; a row
without a known id is `added`. A point missing from the file, or a point both moved and
switched, is refused: nothing is ever deleted, and each version carries one change per point.
The new version is written as `<set>-v<N>.json` (never over a file), checked against the
earlier one; the file it came from goes into its provenance.

Exit 0 written, 3 nothing to write (no pair, or nothing changed), 1 unusable input.
"""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

from ..domain.control_points import (
    ControlPointError,
    ControlPoints,
    check_versions,
    next_version,
    parse_control_points,
)
from . import control_points as cpa
from . import control_points_files as files

EXPORT_VERSION = "1.0.0"
OK, UNUSABLE, NOTHING = 0, 1, 3


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _now() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")


def _text(document: Any) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export_version(document: Mapping[str, Any], out: Path, by: str) -> dict[str, Any]:
    """The version and its files in `out`, with the manifest; the manifest."""
    cps = parse_control_points(document)
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"{cps.set_id}-v{cps.version}"
    own = base.with_name(base.name + ".json")
    if not own.exists():
        own.write_text(_text(document), encoding="utf-8")
    elif _load(own) != document:  # the same version (from gcps-import) is reused, never redone
        raise FileExistsError(f"já existe, diferente: {own.name}")
    written = [(own, "ground_control_points"), *files.write_all(cps, base)]
    manifest = {"schema_version": EXPORT_VERSION, "set_id": cps.set_id, "version": cps.version,
                "gcps_sha256": digest(document), "created_at": _now(), "created_by": by,
                "spaces": document["spaces"],
                "files": [{"name": p.name, "format": fmt, "bytes": p.stat().st_size,
                           "sha256": _file_sha256(p)} for p, fmt in written]}  # fmt: skip
    (out / f"{base.name}.gcp-export.json").write_text(_text(manifest), encoding="utf-8")
    return manifest


def _pairs(run: Path, wanted: Sequence[str]) -> list[str]:
    found = sorted(p.name[: -len(".gcps.json")] for p in run.glob("*.gcps.json"))
    if wanted:
        missing = sorted(set(wanted) - set(found))
        if missing:
            raise ControlPointError(f"sem seleção de GCPs na execução: {missing}")
        return [p for p in found if p in wanted]
    return found


def export_file(run: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: out, pairs, target_crs, by, gcps."""
    out, by = Path(options["out"]), str(options.get("by") or "dsgeorref")
    target = str(options.get("target_crs") or cpa.DEFAULT_TARGET)
    try:
        if options.get("gcps"):
            documents = [_load(Path(options["gcps"]))]
        else:
            documents = []
            for pair in _pairs(run, options.get("pairs") or []):
                selection = _load(run / f"{pair}.gcps.json")
                candidate = _load(run / f"{pair}.json")
                shas = {"candidate": _file_sha256(run / f"{pair}.json"),
                        "selection": _file_sha256(run / f"{pair}.gcps.json")}  # fmt: skip
                if selection["candidate_sha256"] != shas["candidate"]:
                    raise ControlPointError(f"{pair}: a seleção é de outro candidato")
                documents.append(cpa.build(selection, candidate, shas, target, by))
        manifests = [export_version(d, out, by) for d in documents]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    exported = [{"set_id": m["set_id"], "version": m["version"],
                 "files": [f["name"] for f in m["files"]]} for m in manifests]  # fmt: skip
    report = {"ok": True, "out": str(out), "exported": exported}
    return report, OK if manifests else NOTHING


def _moved(row: files.Row, point: Any, tolerance: float) -> bool:
    dp = math.hypot(row.pixel[0] - point.pixel[0], row.pixel[1] - point.pixel[1])
    dr = math.hypot(row.reference[0] - point.reference[0], row.reference[1] - point.reference[1])
    return dp > 1e-6 or dr > tolerance


def _switch(row: files.Row, point: Any) -> str | None:
    """What the file's state or enable flag asks of the point, if anything."""
    wanted = row.state if row.state is not None else ("used" if row.enabled else "off")
    if wanted == point.state or (wanted == "off" and point.state != "used"):
        return None
    if point.state == "used" and wanted in ("off", "rejected", "withdrawn"):
        return "withdrawn" if wanted == "withdrawn" else "rejected"
    if wanted == "used" and point.state in ("discarded", "rejected"):
        return "reinstated"
    raise ControlPointError(f"{point.point_id}: {point.state} -> {wanted} não vale")


def changes(cps: ControlPoints, rows: Sequence[files.Row], fmt: str,
            reason: str | None) -> list[dict[str, Any]]:  # fmt: skip
    """The operator's changes, row by row, against the version the file came from."""
    points = {p.point_id: p for p in cps.points}
    seen, out = set(), []
    for row in rows:
        point = points.get(row.point_id or "")
        if point is None:
            if not row.enabled:
                continue  # a new point left disabled is no point
            out.append({"change": "added", "pixel": list(row.pixel),
                        "reference": list(row.reference)})  # fmt: skip
            continue
        seen.add(point.point_id)
        moved = _moved(row, point, files.reading_tolerance(fmt))
        switch = _switch(row, point)
        if moved and switch:
            raise ControlPointError(f"{point.point_id}: movido e trocado de estado juntos")
        if moved:
            out.append({"change": "moved", "point_id": point.point_id,
                        "pixel": list(row.pixel), "reference": list(row.reference)})  # fmt: skip
        elif switch:
            note = row.reason or reason or "desligado no arquivo"
            out.append({"change": switch, "point_id": point.point_id, "reason": note})
    missing = sorted(set(points) - seen)
    if missing:
        raise ControlPointError(f"pontos ausentes do arquivo (nada é apagado): {missing[:5]}")
    return out


def import_file(edited: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: gcps (the version the file came from), out, by, reason."""
    try:
        if not str(options.get("by") or "").strip():
            raise ControlPointError("falta --by (quem editou)")
        earlier = _load(Path(options["gcps"]))
        cps = parse_control_points(earlier)
        fmt, rows = files.read_any(edited, cps)
        asked = changes(cps, rows, fmt, options.get("reason"))
        if not asked:
            return {"ok": True, "changes": {}, "format": fmt}, NOTHING
        provenance = earlier["provenance"] | {"origin": "operator_import", "source": {
            "file": edited.name, "format": fmt, "sha256": _file_sha256(edited)}}  # fmt: skip
        head = {"created_at": _now(), "created_by": str(options["by"]), "provenance": provenance}
        project, _ = cpa.projector(cps.spaces)
        later = next_version(earlier, asked, head, project, digest(earlier))
        by_change = check_versions(earlier, later, digest(earlier))
        out = Path(options["out"])
        out.mkdir(parents=True, exist_ok=True)
        target = out / f"{cps.set_id}-v{later['version']}.json"
        if target.exists():
            raise FileExistsError(f"já existe: {target.name}")
        target.write_text(_text(later), encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {"ok": True, "format": fmt, "written": str(target), "version": later["version"],
              "changes": {k: len(v) for k, v in by_change.items()}}  # fmt: skip
    return report, OK
