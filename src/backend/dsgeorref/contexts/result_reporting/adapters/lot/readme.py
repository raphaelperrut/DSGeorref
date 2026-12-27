"""`dsgeorref ops lot-readme FINAL --cascade DIR --manifest FILE ... --out FILE
[--page FILE] [--positions FILE] [--modelpack FILE ...] [--info FILE] [--history DIR]
[--mosaic DIR [--mosaic-verdict FILE]]` (EPIC-101, EPIC-102): the
LEIA-ME.txt of a delivered lot, from its own reports (domain/lot/readme.py), and with --page the
same facts as an HTML page that works offline (domain/lot/page.py).

FINAL is the delivery (`entrega\\final`); --cascade the run it came from (the last
`vizinhas-N.json`, and per round the camera and the candidates); --manifest the corpus manifest
of each round, which names the reference of each pair and its rights. --positions is the
`lot-location` the photos were placed with, which names the sheets found in Brazil. --info is a
JSON of what only the operator knows: `titulo`, `custodia`, `credito`, `licenca`, `datas` (by
photo name) and `observacoes`. A report that is missing leaves its column empty; a delivery
without any photo is unusable. The LEIA-ME is UTF-8 with BOM and Windows line ends, to open well
in Notepad. --history is the folder where every report of the lot is kept
(adapters/lot/history.py, ADR-078): --out and --page show the current one, and the ones
before are never written over. --mosaic is the relative mosaic of the lot, shown as parts and
links. Exit 0 written; 1 unusable input.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot import history, inputs
from dsgeorref.contexts.result_reporting.adapters.lot.mosaic import NAME, mosaic
from dsgeorref.contexts.result_reporting.domain.lot import history as told_before
from dsgeorref.contexts.result_reporting.domain.lot.page import facts, page
from dsgeorref.contexts.result_reporting.domain.lot.readme import UNKNOWN, Delivered, Lot, text

UNUSABLE = 1
GEOGRAPHIC = "EPSG:4674"  # what is delivered; the ones in metres are of the work
TOLD = {"titulo", "custodia", "credito", "licenca", "datas", "observacoes"}
END = "_georref.render.json"
PAGE = Path(__file__).with_name("page.html")


def _last(cascade: Path) -> dict[str, Any]:
    """The last neighbour check: which attempt counts for each photo."""
    files = [p for p in cascade.glob("vizinhas-*.json") if p.stem.split("-")[1].isdigit()]
    if not files:
        return {}
    return dict(inputs.read(max(files, key=lambda p: int(p.stem.split("-")[1]))))


def _attempt(cascade: Path, name: str | None) -> tuple[Path | None, str]:
    """The folder of the round an attempt belongs to, and the suffix of its files."""
    if name is None:
        return None, ""
    name = name.removesuffix("-plana")  # lote-completar.ps1: the same round, rendered later
    suffix = "-loftr" if name.endswith("-loftr") else ""
    folder = cascade / name.removesuffix("-loftr")
    return (folder if folder.is_dir() else None), suffix


def _camera(folder: Path | None, suffix: str, pair: str) -> Mapping[str, Any]:
    file = None if folder is None else folder / f"camera{suffix}.json"
    if file is None or not file.is_file():
        return {}
    return next((dict(p) for p in inputs.read(file).get("pairs", ()) if p["pair_id"] == pair), {})


def _matcher(folder: Path | None, suffix: str, pair: str) -> Mapping[str, Any]:
    if folder is None:
        return {}
    where = folder / ("loftr" if suffix else "ia")
    for file in sorted(where.rglob(f"{pair}.json")):
        found = inputs.read(file).get("matcher")
        if found:
            return dict(found)
    return {}


def _points(final: Path, pair: str) -> int | None:
    files = sorted((final / "pontos").rglob(f"{pair}-v*.csv")) if final.is_dir() else []
    if not files:
        return None
    lines = files[-1].read_text(encoding="utf-8-sig").splitlines()
    column = lines[0].split(",").index("state")
    return sum(line.split(",")[column] == "used" for line in lines[1:])


def _photo(
    render: Path, final: Path, cascade: Path, checks: Mapping[str, Any], reference: Any
) -> tuple[Delivered, Mapping[str, Any], Mapping[str, Any]]:
    """The photo, its render report and the matcher that found its points."""
    base = render.name.removesuffix(END)
    report = inputs.read(render)
    verdict = inputs.read(final / f"{base}_georref.sgv-verdict.json")
    grid = inputs.read(final / f"{base}_georref.output-grid.json")
    pair = verdict["candidate_id"]
    row = checks.get(pair, {})
    folder, suffix = _attempt(cascade, row.get("attempt"))
    camera, matcher = _camera(folder, suffix, pair), _matcher(folder, suffix, pair)
    x0, dx, _, y0, _, dy = grid["delivery"]["geotransform"]
    gates = {g["name"]: g["value"] for g in verdict["hard_gates"]}
    metrics = verdict["metrics"]
    return (
        Delivered(
            name=base,
            verdict=verdict["verdict"],
            orthophoto=report["product"]["product"] == "orthophoto",
            extent=(
                x0,
                y0 + dy * grid["delivery"]["height"],
                x0 + dx * grid["delivery"]["width"],
                y0,
            ),
            pixel_m=grid["resolution"]["pixel_size_m"],
            inliers=int(gates["min_inliers"]),
            p50_m=metrics["transfer_error_p50_m"]["value"],
            p95_m=metrics["transfer_error_p95_m"]["value"],
            points=_points(final, pair),
            relief_m=camera.get("relief_m"),
            camera_px=camera.get("median_px"),
            neighbours_m=row.get("mismatch_m"),
            reference=reference(pair)["name"],
            matcher=matcher.get("matcher_id"),
            inlier_ratio=(metrics.get("inlier_ratio") or {}).get("value"),
        ),
        report,
        matcher,
    )


def _told(path: Any) -> dict[str, Any]:
    if path is None:
        return {}
    document = inputs.read(Path(path))
    if not isinstance(document, dict) or set(document) - TOLD:
        raise ValueError(f"--info aceita só {', '.join(sorted(TOLD))}")
    return document


def _made(final: Path, found: Sequence[Any]) -> tuple[str, dict[str, str]]:
    """The day the last photo was made, and the programs that made them."""
    names = [photo.name for photo, _, _ in found]
    runs = [inputs.read(final / f"{n}_georref.provenance.json")["activity"] for n in names]
    programs = dict(runs[0]["runner"]["libraries"])
    versions = [m["runtime_version"] for _, _, m in found if m.get("runtime_version")]
    if versions:
        programs["onnxruntime"] = versions[0]
    last = datetime.fromisoformat(max(str(r["ended_at"]) for r in runs)).astimezone()
    return last.strftime("%d/%m/%Y"), programs  # the operator's own day, not the UTC one


def _missing(manifest: Path, positions: Any, photos: Sequence[Delivered]) -> list[str]:
    """The ones that were compared and did not go in, and the ones the search did not place."""
    unplaced = inputs.read(Path(positions)).get("without_position", ()) if positions else ()
    assets = [a for a in inputs.read(manifest)["assets"] if a["role"] == "target"]
    names = {Path(a["path"]).stem for a in assets} | {str(n) for n in unplaced}
    return sorted(names - {p.name for p in photos})


def read_lot(final: Path, options: Mapping[str, Any]) -> Lot:
    cascade = Path(options["cascade"])
    renders = sorted(final.glob(f"*{END}"))
    if not renders:
        raise ValueError(f"nenhuma foto georreferenciada em {final}")
    check = _last(cascade)
    checks = {p["pair_id"]: p for p in check.get("photos", ())}
    manifests = [Path(p) for p in options["manifests"]]
    references = inputs.references(manifests)
    found = [_photo(r, final, cascade, checks, references.__getitem__) for r in renders]
    photos = [p for p, _, _ in found]
    processed, programs = _made(final, found)
    summary = check.get("summary") or {}
    return Lot(
        lot_id=str(options.get("lot_id") or cascade.name),
        processed=processed,
        photos=photos,
        missing=_missing(manifests[0], options.get("positions"), photos),
        crs=sorted({o["crs"] for _, r, _ in found for o in r["outputs"]} & {GEOGRAPHIC})
        or [UNKNOWN],
        references=inputs.used(references, photos),
        terrain=inputs.terrain([r for _, r, _ in found]),
        packs=inputs.packs(options.get("modelpacks") or ()),
        programs=programs,
        neighbours=summary if summary.get("median_m") is not None else None,
        told=_told(options.get("info")),
        located=inputs.located(options.get("positions")),
    )


def _images(final: Path, lot: Lot) -> dict[str, list[str]]:
    """The SHA-256 of the GeoTIFFs of each photo, as its render report wrote them."""
    found = {}
    for photo in lot.photos:
        outputs = inputs.read(final / f"{photo.name}{END}")["outputs"]
        found[photo.name] = sorted(o["file"]["sha256"] for o in outputs if "file" in o)
    return found


def _sources(options: Mapping[str, Any]) -> dict[str, Any]:
    folder = options.get("mosaic")
    checks = sorted(Path(options["cascade"]).glob("vizinhas-*.json"))
    return {
        "manifests": history.named(options["manifests"]),
        "neighbours": history.named([p for p in checks if p.stem.split("-")[1].isdigit()][-1:]),
        "mosaic": history.named(
            [Path(folder) / NAME if folder else None, options.get("mosaic_verdict")]
        ),
        "positions": history.named([options.get("positions")]),
        "info": history.named([options.get("info")]),
    }


def _files(lot: Lot, options: Mapping[str, Any]) -> dict[Path, bytes]:
    """What is written: the LEIA-ME and, when asked for, the page."""
    body = text(lot).replace("\n", "\r\n")
    made = {Path(options["out"]): b"\xef\xbb\xbf" + body.encode("utf-8")}
    if options.get("page"):
        html = page(lot, PAGE.read_text(encoding="utf-8"))
        made[Path(options["page"])] = html.encode("utf-8")
    return made


def _kept(final: Path, lot: Lot, options: Mapping[str, Any]) -> tuple[Lot, dict[str, Any]]:
    """The lot with its history; what is not in it yet becomes one more report."""
    folder = Path(options["history"])
    reports, problems = history.earlier(folder)
    current = told_before.content(lot, _images(final, lot), history.digest(facts(lot)))
    rows = [told_before.row(r) for r, _ in reports]
    if reports and reports[-1][0]["content"] == current:
        number = reports[-1][0]["number"]
        return replace(lot, history=rows), {"number": number, "new": False, "problems": problems}
    head = {"lot_id": lot.lot_id, "created_at": history.now()}
    report = told_before.build(head, current, _sources(options), reports[-1] if reports else None)
    report["number"] = history.free_number(folder)
    lot = replace(lot, history=[*rows, told_before.row(report)])
    written = [Path(options[k]) for k in ("out", "page") if options.get(k)]
    history.keep_what_was(folder, written)
    history.save(folder, report, {p.name: raw for p, raw in _files(lot, options).items()})
    return lot, {"number": report["number"], "new": True, "problems": problems}


def _with_history(final: Path, lot: Lot, options: Mapping[str, Any]) -> tuple[Lot, dict[str, Any]]:
    """A history that cannot be written does not keep the lot from its report."""
    try:
        return _kept(final, lot, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        problem = f"relatório não guardado: {error!r}"
        return lot, {"number": None, "new": False, "problems": [problem]}


def readme_file(final: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: cascade, manifests, out, page, positions, modelpacks, info, lot_id,
    history, mosaic, mosaic_verdict."""
    report: dict[str, Any] | None = None
    problems: list[str] = []
    try:
        shown, problems = mosaic(options.get("mosaic"), options.get("mosaic_verdict"))
        lot = replace(read_lot(final, options), mosaic=shown)
        if options.get("history"):
            lot, report = _with_history(final, lot, options)
        for path, raw in _files(lot, options).items():
            path.write_bytes(raw)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    unknown = sorted(TOLD - {"titulo", "observacoes"} - set(lot.told))
    return {"ok": True, "written": str(options["out"]), "report": report, "problems": problems,
            "page": options.get("page"),
            "photos": len(lot.photos), "missing": lot.missing,
            "not_informed": unknown}, 0  # fmt: skip
