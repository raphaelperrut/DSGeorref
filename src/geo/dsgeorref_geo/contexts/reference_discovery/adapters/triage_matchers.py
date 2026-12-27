"""`dsgeorref ops reference-triage ... --modelpack FILE --pack-dir DIR ...` (EPIC-112 Lote 2,
ADR-074 D3, D4): the national triage with the AI matchers, in the order of the profile
(`triage-profile` 2.0.0; the rules are in domain/triage/matchers.py).

The matchers come from outside (BC-009 builds them from their ModelPacks). Each sheet is read
in place from the national mosaic, with the step's margin, at the step's pixel; a mosaic
longer than `max_side_px` there goes in overlapping pieces, whose matches are judged together
as one mosaic. With `--features DIR`, the first matcher keeps what it says of each sheet, and
the next search only analyses its own mosaic (triage_features.py). A sheet with
almost no image (the sea, a gap) is not matched. With `--near TRIAGEM`, only the sheets around
the best ones of another search are seen: how the groups of a lot confirm the one that led
(EPIC-101, ADR-075); without a known turn, also between the sheets (triage_windows.py). Each
result is written to the cache as soon as it exists, so a run stopped by the budget or by hand
goes on where it was; the cache is bound to the mosaic, the national raster, the pack and the
step. Writes `triagem.json` (reference-triage 2.0.0) and `triagem.gpkg`. Exit 0 candidates and
every step complete; 3 no candidate, or stopped by the budget; 1 unusable input.
"""

import hashlib
import json
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import rasterio

from ..domain.triage import TriageError, ranked, truth_positions
from ..domain.triage.matchers import (
    MATCHER_TRIAGE_VERSION,
    MatcherStep,
    MatcherTriage,
    parse_matcher_profile,
    passed,
    together,
)
from .triage import SHEETS, Sheet, footprint, read_sheets, similarity
from .triage_command import NOTHING, UNUSABLE, centre_of, mosaic_of, owned
from .triage_features import Arrays, Describer, FeatureStore
from .triage_images import Image, query_image, sheet_image
from .triage_outputs import write_layers
from .triage_queries import Given, Query, Seen, pairs
from .triage_windows import Found, best_window

MIN_VALID_RATIO = 0.05  # of the sheet's window: below it there is nothing to match
PROGRESS = 25
FAILURES = 25  # in a row: the matcher itself is failing
SHEET_DEG = 0.5  # the side of a 1:100,000 sheet


def _once(
    given: Given, query: Query, sheet: Seen, turn: float, scale: tuple[float, MatcherStep, float]
) -> dict[str, Any]:
    """Inliers of a similarity from the mosaic (metres) to the ground (metres around the
    sheet's centre, y down). A failure of the matcher on one sheet is that sheet's."""
    pixel, step, tolerance = scale
    try:
        a, b, back = pairs(given, query, sheet, turn)
    except (ValueError, RuntimeError) as error:
        return {"inliers": 0, "matches": 0, "problem": str(error)}
    if len(a) < step.min_inliers:
        return {"inliers": 0, "matches": len(a)}
    original = np.c_[np.asarray(a), np.ones(len(a))] @ back.T
    half = np.array([sheet.shape[1], sheet.shape[0]]) / 2
    ground = (np.asarray(b) + 0.5 - half) * pixel
    found = similarity((original + 0.5) * pixel, ground, step.ransac_px * pixel, tolerance,
                       step.min_inliers)  # fmt: skip
    return {**found, "matches": len(a)}


def _match(
    given: Given,
    query: Query,
    sheet: Seen | None,
    turns: Sequence[float],
    scale: tuple[float, MatcherStep, float],
) -> dict[str, Any]:
    """The best of the turns; a sheet with almost no image (None) is not matched."""
    if sheet is None:
        return {"inliers": 0, "matches": 0}
    tried = [_once(given, query, sheet, turn, scale) for turn in turns]
    best = max(tried, key=lambda r: (r["inliers"], r["matches"]))
    problems = [r["problem"] for r in tried if "problem" in r]
    return {**best, "problem": problems[0]} if problems else best


def _store(cache: Path, parts: Mapping[str, Any]) -> tuple[Path, dict[int, dict[str, Any]]]:
    """The step's results so far; a line cut by an interruption is matched again."""
    key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]
    path = cache / f"{parts['step']['matcher_id']}-{key}.jsonl"
    done: dict[int, dict[str, Any]] = {}
    if path.exists():
        lines = path.read_text(encoding="utf-8").split("\n")
        for line in lines[:-1]:
            row = json.loads(line)
            if not row.get("problem"):  # one the matcher failed on is matched again
                done[int(row["fid"])] = row
        path.write_text("".join(f"{x}\n" for x in lines[:-1]), encoding="utf-8")
    return path, done


def _seen(
    src: Any,
    sheet: Sheet,
    step: MatcherStep,
    store: FeatureStore | None,
    query: Query,
) -> Seen | None:
    """The sheet as the matcher takes it; None when it has almost no image."""
    describer = query.describer
    longest = None if describer is None else query.longest  # it takes the sheet in one piece

    def image() -> Image | None:
        found = sheet_image(src, sheet, step.gsd_m, step.margin_km, longest)
        return found if (found[1] > 0).mean() >= MIN_VALID_RATIO else None

    if describer is None:
        found = image()
        return None if found is None else Seen(found[0].shape, image=found)

    def make() -> Arrays:
        found = image()
        if found is None:
            return {"shape": np.zeros(2, np.int64)}
        return {"shape": np.array(found[0].shape), **describer.describe(*found)}

    arrays = make() if store is None else store.of(sheet, make)  # None: between the sheets
    rows, cols = (int(n) for n in arrays["shape"])
    return Seen((rows, cols), arrays=arrays) if rows else None


def _opened(
    step: MatcherStep, first: bool, context: Mapping[str, Any]
) -> tuple[Query, FeatureStore | None, tuple[Path, dict[int, dict[str, Any]]], float]:
    """What the step works with: the mosaic, what is kept of the sheets (only the first step,
    which sees them all, and only of a matcher that can), and its results so far."""
    profile, given = context["profile"], context["matchers"][step.matcher_id]
    raster = Path(context["national"][step.mosaic])
    image, pixel = query_image(context["raster"], context["gsd"], step)
    stat = raster.stat()
    national = [raster.name, stat.st_size, stat.st_mtime_ns]
    describer = None
    if first and context["features"] is not None and isinstance(given.matcher, Describer):
        describer = given.matcher
    parts = {"national": national, "pack": dict(given.pack)}
    store = None
    if describer is not None:
        depends = {**parts, "gsd_m": step.gsd_m, "margin_km": step.margin_km}
        store = FeatureStore(Path(context["features"]), step.matcher_id, depends)
    between = {"between": True} if context["between"] else {}
    results = _store(context["cache"], {
        **between,
        "mosaic": context["sha256"], "gsd": context["gsd"], **parts,
        "described": describer is not None,
        "step": {k: v for k, v in asdict(step).items() if k != "keep"},
        "tolerance": profile.scale_tolerance_ratio, "longest": profile.max_side_px,
    })  # fmt: skip
    return Query(image, profile.max_side_px, describer), store, results, pixel


def _failed(step: MatcherStep, sheet: Sheet, problem: str, times: int) -> None:
    """Says that the matcher failed on a sheet; many in a row are not of the sheets (the video
    card lost, no memory left), and the search stops instead of finding nothing."""
    print(f"triagem {step.matcher_id}: folha {sheet['mi']}: {problem}", file=sys.stderr, flush=True)
    if times >= FAILURES:
        raise ValueError(f"o casador falhou em {times} folhas seguidas: {problem}")


def _run_step(
    step: MatcherStep,
    wanted: Sequence[Sheet],
    before: Mapping[int, float] | None,
    context: Mapping[str, Any],
) -> dict[str, Any]:
    """`before`: the turn the step before found for each sheet; None in the first step."""
    profile, given = context["profile"], context["matchers"][step.matcher_id]
    raster = Path(context["national"][step.mosaic])
    query, store, (path, done), pixel = _opened(step, before is None, context)
    size_m = (query.image[0].shape[1] * pixel, query.image[0].shape[0] * pixel)
    rows, late, failed = [], False, 0
    scale = (pixel, step, profile.scale_tolerance_ratio)
    shared: dict[float, dict[tuple[float, float], Found]] = {}  # windows between, by turn
    with rasterio.open(raster) as src, path.open("a", encoding="utf-8") as log:
        for k, sheet in enumerate(wanted, 1):
            first = (before or {}).get(sheet["fid"], context["turn"])
            turns = [round(first + turn, 2) for turn in step.rotations_deg]
            row = done.get(sheet["fid"])
            if row is None or row["turns"] != turns:
                if time.monotonic() > context["deadline"]:
                    late = True
                    continue
                started = time.monotonic()
                found = _match(given, query, _seen(src, sheet, step, store, query), turns, scale)
                mine = {**owned(found, sheet, size_m), "matches": found["matches"]}
                if context["between"]:

                    def look(window: Sheet, turns: Sequence[float] = turns) -> Found:
                        seen = _seen(src, window, step, None, query)
                        return _match(given, query, seen, turns, scale)

                    found = mine = best_window(
                        sheet, found, look, shared.setdefault(first, {}), size_m
                    )
                row = {"fid": sheet["fid"], "inom": sheet["inom"], "mi": sheet["mi"],
                       **mine, "turns": turns,
                       "seconds": round(time.monotonic() - started, 2)}  # fmt: skip
                failed = failed + 1 if "problem" in found else 0
                if failed:  # never kept: the sheet is matched again the next time
                    _failed(step, sheet, found["problem"], failed)
                else:
                    log.write(json.dumps(row, ensure_ascii=False) + "\n")
                    log.flush()
            rows.append(row)
            if k % PROGRESS == 0 or k == len(wanted):
                print(f"triagem {step.matcher_id}: {k}/{len(wanted)} folhas", file=sys.stderr,
                      flush=True)  # fmt: skip
    return {"step": step, "rows": ranked(rows), "wanted": len(wanted), "complete": not late,
            "pixel": pixel, "size_m": size_m, "described": store is not None}  # fmt: skip


def _steps(sheets: Sequence[Sheet], context: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The steps in order; one the budget stopped is the last."""
    by_fid = {s["fid"]: s for s in sheets}
    wanted, found = list(sheets), []
    turns: dict[int, float] | None = None
    for step in context["profile"].steps:
        result = _run_step(step, wanted, turns, context)
        found.append(result)
        if not result["complete"]:
            break
        kept = passed(result["rows"], step)
        turns = {r["fid"]: r["rotation_deg"] for r in result["rows"] if r["inliers"]}
        wanted = list(sheets) if kept is None else [by_fid[f] for f in kept]
    return found


def _sheet_rows(sheets: Sequence[Sheet], found: Sequence[Mapping[str, Any]]) -> Any:
    """(fields, rows) of the layer `folhas`: per matcher, whether the sheet was selected (it
    went on, or is a candidate of the last step), discarded or never seen."""
    fields: list[tuple[str, type]] = [("mi", str), ("inom", str)]
    rows = [{"fid": s["fid"], "mi": s["mi"], "inom": s["inom"]} for s in sheets]
    for result in found:
        name = result["step"].matcher_id.replace("-", "_")
        fields += [(f"busca_{name}", str), (f"posicao_{name}", int), (f"inliers_{name}", int)]
        seen = {r["fid"]: r for r in result["rows"]}
        kept = set(passed(result["rows"], result["step"]) or ())
        for row in rows:
            got = seen.get(row["fid"])
            state = "selecionada" if row["fid"] in kept else "descartada"
            row[f"busca_{name}"] = "nao_avaliada" if got is None else state
            row[f"posicao_{name}"] = 0 if got is None else int(got["position"])
            row[f"inliers_{name}"] = 0 if got is None else int(got["inliers"])
    return tuple(fields), rows


def _candidates(
    found: Sequence[Mapping[str, Any]], top: int, by_fid: Mapping[int, Sheet]
) -> list[dict[str, Any]]:
    each = {r["step"].matcher_id: {x["fid"]: x["inliers"] for x in r["rows"]} for r in found}
    return [
        {
            **{k: row[k] for k in ("position", "fid", "mi", "inom", "inliers")},
            "inliers_by_matcher": {m: int(seen.get(row["fid"], 0)) for m, seen in each.items()},
            "scale": row["scale"],
            "rotation_deg": row["rotation_deg"],
            "footprint": footprint(row, centre_of(by_fid[row["fid"]]), found[0]["size_m"]),
        }
        for row in together([r["rows"] for r in found])[:top]
    ]


def _step_report(result: Mapping[str, Any], given: Given, truth: Sequence[str]) -> dict[str, Any]:
    rows = result["rows"]
    return {
        **{k: v for k, v in asdict(result["step"]).items() if k != "gsd_m"},
        "pack": dict(given.pack),
        "working_gsd_m": round(result["pixel"], 3),
        "wanted": result["wanted"],
        "seen": len(rows),
        "described": result["described"],
        "complete": result["complete"],
        "matched": sum(r["inliers"] > 0 for r in rows),
        "problems": sum("problem" in r for r in rows),
        "seconds": round(sum(r["seconds"] for r in rows), 1),
        "top": [{k: r[k] for k in ("position", "mi", "inliers", "matches")} for r in rows[:50]],
        "truth": truth_positions(rows, truth) if truth else None,
    }


def around(sheets: Sequence[Sheet], options: Mapping[str, Any]) -> list[Sheet]:
    """The sheets up to `near_ring` away from the `near_top` best of the search `near`, or
    from the ones the operator named (`around`, EPIC-033)."""
    if options.get("near") is None and not options.get("around"):
        return list(sheets)
    top, ring = int(options.get("near_top", 3)), int(options.get("near_ring", 3))
    if not 1 <= top <= 50 or not 1 <= ring <= 20:
        raise TriageError("--near-top entre 1 e 50, e --near-ring entre 1 e 20")
    best = list(options.get("around") or ())
    if not best:
        file = Path(options["near"])
        file = file / "triagem.json" if file.is_dir() else file
        best = [c["mi"] for c in json.loads(file.read_text(encoding="utf-8"))["candidates"][:top]]
    seeds = [centre_of(s) for s in sheets if s["mi"] in best]
    if not seeds:
        raise TriageError("nenhuma folha da grade em volta do que foi pedido")
    reach = (ring + 0.5) * SHEET_DEG
    points, wanted = np.array([centre_of(s) for s in sheets]), np.array(seeds)
    apart = np.abs(points[:, None, :] - wanted[None, :, :]).max(axis=2).min(axis=1)
    return [sheets[int(k)] for k in np.flatnonzero(apart < reach)]


def _centre(options: Mapping[str, Any]) -> str | None:
    if options.get("around"):
        return f"MI {', '.join(options['around'])}"
    return str(options["near"]) if options.get("near") is not None else None


def _context(
    path: Path, options: Mapping[str, Any], matchers: Mapping[str, Given]
) -> tuple[dict[str, Any], list[Sheet]]:
    raster, sha = mosaic_of(path, options.get("component"))
    profile: MatcherTriage = parse_matcher_profile(
        json.loads(Path(options["profile"]).read_text(encoding="utf-8"))
    )
    declared = {s.matcher_id for s in profile.steps}
    if declared != set(matchers):
        raise TriageError(f"o perfil usa {', '.join(sorted(declared))}; "
                          f"os packs dados são de {', '.join(sorted(matchers))}")  # fmt: skip
    if not 0.1 <= float(options["gsd_m"]) <= 100:
        raise TriageError("--gsd-m entre 0,1 e 100")
    national = {name: options.get(name) for name in ("coarse", "fine")}
    for step in profile.steps:
        raster_path = national[step.mosaic]
        if raster_path is None or not Path(raster_path).is_file():
            raise TriageError(f"o perfil usa o mosaico nacional {step.mosaic}, que não foi achado")
    cache = Path(options.get("cache") or Path(options["out"]) / "cache")
    near = _centre(options)
    context = {"profile": profile, "matchers": matchers, "raster": raster, "sha256": sha,
               "gsd": float(options["gsd_m"]), "national": national, "cache": cache,
               "features": options.get("features"),
               "turn": float(options.get("turn") or 0.0),
               "between": bool(near) and options.get("turn") is None,
               "near": near,
               "deadline": time.monotonic() + profile.budget_hours * 3600}  # fmt: skip
    return context, around(read_sheets(Path(options.get("sheets") or SHEETS)), options)


def _document(
    sheets: Sequence[Sheet], context: Mapping[str, Any], truth: Sequence[str]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The search itself: (the triagem.json, each step's result)."""
    profile, matchers = context["profile"], context["matchers"]
    found = _steps(sheets, context)
    candidates = _candidates(found, profile.report_top, {s["fid"]: s for s in sheets})
    document = {
        "schema_version": MATCHER_TRIAGE_VERSION,
        "profile": profile.profile_id,
        "mosaic": {"raster": str(context["raster"].resolve()), "sha256": context["sha256"],
                   "gsd_m": context["gsd"]},
        "national": {k: None if v is None else str(v) for k, v in context["national"].items()},
        "sheets": len(sheets),
        "near": context["near"],
        "turn_deg": context["turn"],
        "complete": len(found) == len(profile.steps) and all(r["complete"] for r in found),
        "matchers": [_step_report(r, matchers[r["step"].matcher_id], truth) for r in found],
        "candidates": candidates,
        "truth": {"sheets": truth, "candidates": truth_positions(candidates, truth)}
        if truth else None,
    }  # fmt: skip
    return document, found


def matcher_triage_file(
    path: Path, options: Mapping[str, Any], matchers: Mapping[str, Given]
) -> tuple[dict[str, Any], int]:
    """`options`: gsd_m, coarse, fine, profile, out, component, sheets, cache, truth, near,
    near_top, near_ring, turn (how the mosaic is known to lie: the turns are around it)."""
    out = Path(options["out"])
    try:
        context, sheets = _context(path, options, matchers)
        context["cache"].mkdir(parents=True, exist_ok=True)
        out.mkdir(parents=True, exist_ok=True)
    except (TriageError, OSError, ValueError, KeyError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    document, found = _document(sheets, context, [str(t) for t in options.get("truth") or []])
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    (out / "triagem.json").write_text(text, encoding="utf-8")
    fields = (("position", int), ("mi", str), ("inom", str), ("inliers", int))
    candidates, complete = document["candidates"], document["complete"]
    by_fid = {s["fid"]: s for s in sheets}
    write_layers(out, by_fid, (fields, candidates), _sheet_rows(sheets, found))
    listed = [{k: c[k] for k in ("position", "mi", "inom", "inliers")} for c in candidates]
    report = {"ok": bool(candidates) and complete, "out": str(out), "complete": complete,
              "candidates": listed, "truth": document["truth"]}  # fmt: skip
    if not complete:
        report["next"] = "o orçamento de tempo acabou; rode de novo para continuar daqui"
    return report, 0 if report["ok"] else NOTHING
