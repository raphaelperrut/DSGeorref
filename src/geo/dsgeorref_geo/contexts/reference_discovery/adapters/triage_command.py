"""The two stages of the national triage and its outputs (EPIC-098 Lote 3, ADR-073 D5);
the command is described in `triage.py`."""

import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import rasterio

from ..domain.triage import (
    TRIAGE_SCHEMA_VERSION,
    TriageError,
    TriageProfile,
    kept,
    parse_profile,
    ranked,
    truth_positions,
)
from .geopackage import Layer, write_geopackage
from .triage import SHEETS, SIRGAS, Sheet, _cached, _footprint, _score, query, read_sheets

NEAR_DEG = 0.76  # a sheet and its 8 neighbours (sheets are 0.5 degree)
PROGRESS = 100
NOTHING, UNUSABLE = 3, 1


def _centre(sheet: Sheet) -> tuple[float, float]:
    west, south, east, north = sheet["bounds"]
    return (west + east) / 2, (south + north) / 2


def _owned(result: dict[str, Any], sheet: Sheet, context: Mapping[str, Any]) -> dict[str, Any]:
    """A match counts for the sheet that holds the centre of the mosaic: the block of
    neighbours only lets a mosaic across a sheet border match whole."""
    if not result["inliers"]:
        return result
    width, height = context["size_m"]
    corners = _footprint(result, _centre(sheet), (width, height))
    lon = sum(c[0] for c in corners) / 4
    lat = sum(c[1] for c in corners) / 4
    west, south, east, north = sheet["bounds"]
    return result if west <= lon < east and south <= lat < north else {"inliers": 0}


def stage(
    name: str,
    raster: Path,
    wanted: Sequence[Sheet],
    every: Sequence[Sheet],
    context: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Scores each wanted sheet against the national raster with its neighbours."""
    profile, target_m, q = context["profile"], context["target_m"], context["query"]
    cache = Path(context["cache"]) / name
    cache.mkdir(parents=True, exist_ok=True)
    centres = np.array([_centre(s) for s in every])
    memory: dict[int, Any] = {}
    rows = []
    with rasterio.open(raster) as src:
        for k, sheet in enumerate(wanted, 1):
            cx, cy = _centre(sheet)
            near = np.where(
                (abs(centres[:, 0] - cx) < NEAR_DEG) & (abs(centres[:, 1] - cy) < NEAR_DEG)
            )[0]
            parts = []
            for j in near:
                other = every[int(j)]
                if other["fid"] not in memory:
                    memory[other["fid"]] = _cached(
                        cache, src, other, target_m, profile.sheet_features
                    )
                parts.append(memory[other["fid"]])
            block = (np.vstack([p["lonlat"] for p in parts]), np.vstack([p["desc"] for p in parts]))
            result = _owned(_score(q, block, (cx, cy), profile, target_m), sheet, context)
            rows.append({"fid": sheet["fid"], "inom": sheet["inom"], "mi": sheet["mi"], **result})
            if len(memory) > 400:
                memory.clear()
            if k % PROGRESS == 0 or k == len(wanted):
                print(f"triagem {name}: {k}/{len(wanted)} folhas", file=sys.stderr, flush=True)
    return rows


def _mosaic(path: Path, component: str | None) -> tuple[Path, str]:
    file = path / "mosaico-relativo.json" if path.is_dir() else path
    document = json.loads(file.read_text(encoding="utf-8"))
    built = [
        m for m in document["mosaics"] if m["state"] == "built" and component in (None, m["id"])
    ]
    if not built:
        raise TriageError("nenhum mosaico construído no documento")
    raster = file.parent / built[0]["raster"]
    return raster, hashlib.sha256(raster.read_bytes()).hexdigest()


def _rectangle(bounds: Sequence[float]) -> tuple[tuple[float, float], ...]:
    west, south, east, north = bounds
    return ((west, south), (east, south), (east, north), (west, north), (west, south))


SHEET_FIELDS = (
    ("mi", str),
    ("inom", str),
    ("busca_mss", str),
    ("posicao_mss", int),
    ("inliers_mss", int),
    ("busca_tm", str),
    ("posicao_tm", int),
    ("inliers_tm", int),
)


def sheet_rows(
    found: Mapping[str, Any], candidates: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Every sheet the triage saw and what each stage made of it: the coarse search
    selected it (passed it to the fine one) or discarded it; the fine search selected it
    (a reported candidate), failed it or never saw it. Positions are 0 where none."""
    fine = {r["fid"]: r for r in found["fine"]}
    chosen = {c["fid"] for c in candidates}
    rows = []
    for r in found["coarse"]:
        seen = fine.get(r["fid"])
        tm = "nao_avaliada" if seen is None else (
            "selecionada" if r["fid"] in chosen else "reprovada"
        )  # fmt: skip
        rows.append({
            "fid": r["fid"], "mi": r["mi"], "inom": r["inom"],
            "busca_mss": "selecionada" if seen is not None else "descartada",
            "posicao_mss": int(r["position"]), "inliers_mss": int(r["inliers"]),
            "busca_tm": tm, "posicao_tm": int(seen["position"]) if seen else 0,
            "inliers_tm": int(seen["inliers"]) if seen else 0,
        })  # fmt: skip
    return rows


def _outputs(
    out: Path,
    candidates: Sequence[Mapping[str, Any]],
    by_fid: Mapping[int, Sheet],
    rows: Sequence[Mapping[str, Any]],
) -> None:
    fields = (
        ("position", int),
        ("mi", str),
        ("inom", str),
        ("inliers_coarse", int),
        ("inliers_fine", int),
    )
    sheets = tuple(
        (_rectangle(by_fid[c["fid"]]["bounds"]), {k: c[k] for k, _ in fields}) for c in candidates
    )
    feet = tuple(
        (
            tuple(map(tuple, c["footprint"] + [c["footprint"][0]])),
            {"position": c["position"], "mi": c["mi"]},
        )
        for c in candidates
        if c.get("footprint")
    )
    (out / "triagem.gpkg").unlink(missing_ok=True)  # a new run replaces its own output
    write_geopackage(
        out / "triagem.gpkg",
        SIRGAS,
        [
            Layer("candidatas", "POLYGON", fields, sheets),
            Layer("pegadas", "POLYGON", (("position", int), ("mi", str)), feet),
            Layer(
                "folhas",
                "POLYGON",
                SHEET_FIELDS,
                tuple(
                    (_rectangle(by_fid[r["fid"]]["bounds"]), {k: r[k] for k, _ in SHEET_FIELDS})
                    for r in rows
                ),
            ),
        ],
    )


def _candidates(
    coarse: Sequence[Mapping[str, Any]],
    fine: Sequence[Mapping[str, Any]],
    profile: TriageProfile,
    size_m: tuple[float, float],
    by_fid: Mapping[int, Sheet],
) -> list[dict[str, Any]]:
    first = {r["fid"]: r["inliers"] for r in coarse}
    found = []
    for row in ranked([r for r in fine if r["inliers"] > 0])[: profile.report_top]:
        centre = (
            (by_fid[row["fid"]]["bounds"][0] + by_fid[row["fid"]]["bounds"][2]) / 2,
            (by_fid[row["fid"]]["bounds"][1] + by_fid[row["fid"]]["bounds"][3]) / 2,
        )
        found.append(
            {
                "position": row["position"],
                "fid": row["fid"],
                "mi": row["mi"],
                "inom": row["inom"],
                "inliers_coarse": first.get(row["fid"], 0),
                "inliers_fine": row["inliers"],
                "scale": row["scale"],
                "rotation_deg": row["rotation_deg"],
                "footprint": _footprint(row, centre, size_m),
            }
        )
    return found


def _inputs(path: Path, options: Mapping[str, Any]) -> dict[str, Any]:
    raster, raster_sha = _mosaic(path, options.get("component"))
    profile = parse_profile(json.loads(Path(options["profile"]).read_text(encoding="utf-8")))
    sheets = read_sheets(Path(options.get("sheets") or SHEETS))
    gsd = float(options["gsd_m"])
    if not 0.1 <= gsd <= 100:
        raise TriageError("--gsd-m entre 0,1 e 100")
    return {
        "raster": raster,
        "sha256": raster_sha,
        "profile": profile,
        "sheets": sheets,
        "gsd": gsd,
    }


def _stages(given: Mapping[str, Any], options: Mapping[str, Any], cache: Path) -> dict[str, Any]:
    """The coarse stage over every sheet, then the fine one over the kept sheets."""
    profile: TriageProfile = given["profile"]
    sheets: list[Sheet] = given["sheets"]
    by_fid = {s["fid"]: s for s in sheets}
    found: dict[str, Any] = {}
    for name, target in (("coarse", profile.coarse_m), ("fine", profile.fine_m)):
        points, descriptors, size = query(
            given["raster"], given["gsd"], target, profile.query_features
        )
        size_m = (size[0] * target, size[1] * target)
        context = {
            "profile": profile,
            "target_m": target,
            "query": (points, descriptors),
            "cache": cache,
            "size_m": size_m,
        }
        wanted = (
            sheets
            if name == "coarse"
            else [by_fid[r["fid"]] for r in kept(found["coarse"], profile)]
        )
        found[name] = ranked(stage(name, Path(options[name]), wanted, sheets, context))
        found["size_m"] = size_m
    return found


def _report(
    given: Mapping[str, Any],
    options: Mapping[str, Any],
    found: Mapping[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    truth = [str(t) for t in options.get("truth") or []]
    return {
        "schema_version": TRIAGE_SCHEMA_VERSION,
        "profile": given["profile"].profile_id,
        "mosaic": {
            "raster": str(given["raster"].resolve()),
            "sha256": given["sha256"],
            "gsd_m": given["gsd"],
        },
        "national": {"coarse": str(options["coarse"]), "fine": str(options["fine"])},
        "sheets": len(given["sheets"]),
        "kept_after_coarse": len(found["fine"]),
        "candidates": candidates,
        "coarse_top": [
            {k: r.get(k) for k in ("position", "mi", "inliers")} for r in found["coarse"][:50]
        ],
        "truth": {
            "sheets": truth,
            "coarse": truth_positions(found["coarse"], truth),
            "fine": truth_positions(found["fine"], truth),
        }
        if truth
        else None,
    }


def triage_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: gsd_m, coarse, fine, profile, out, component, sheets, cache, truth."""
    out = Path(options["out"])
    try:
        given = _inputs(path, options)
    except (TriageError, OSError, ValueError, KeyError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    out.mkdir(parents=True, exist_ok=True)
    found = _stages(given, options, Path(options.get("cache") or out / "cache"))
    by_fid = {s["fid"]: s for s in given["sheets"]}
    candidates = _candidates(
        found["coarse"], found["fine"], given["profile"], found["size_m"], by_fid
    )
    document = _report(given, options, found, candidates)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    (out / "triagem.json").write_text(text, encoding="utf-8")
    _outputs(out, candidates, by_fid, sheet_rows(found, candidates))
    keys = ("position", "mi", "inom", "inliers_fine")
    listed = [{k: c[k] for k in keys} for c in candidates]
    report = {
        "ok": bool(candidates),
        "out": str(out),
        "candidates": listed,
        "truth": document["truth"],
    }
    return report, (0 if candidates else NOTHING)
