"""`dsgeorref ops lot-readme FINAL --cascade DIR --manifest FILE ... --out FILE
[--page FILE] [--positions FILE] [--modelpack FILE ...] [--info FILE]` (EPIC-101): the
LEIA-ME.txt of a delivered lot, from its own reports (domain/lot/readme.py), and with --page the
same facts as an HTML page that works offline (domain/lot/page.py).

FINAL is the delivery (`entrega\\final`); --cascade the run it came from (the last
`vizinhas-N.json`, and per round the camera and the candidates); --manifest the corpus manifest
of each round, which names the reference of each pair and its rights. --positions is the
`lot-location` the photos were placed with, which names the sheets found in Brazil. --info is a
JSON of what only the operator knows: `titulo`, `custodia`, `credito`, `licenca`, `datas` (by
photo name) and `observacoes`. A report that is missing leaves its column empty; a delivery
without any photo is unusable. The LEIA-ME is UTF-8 with BOM and Windows line ends, to open well
in Notepad. Exit 0 written; 1 unusable input.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot import inputs
from dsgeorref.contexts.result_reporting.domain.lot.page import page
from dsgeorref.contexts.result_reporting.domain.lot.readme import Delivered, Lot, text

UNUSABLE = 1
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


def _missing(manifest: Path, photos: Sequence[Delivered]) -> list[str]:
    assets = [a for a in inputs.read(manifest)["assets"] if a["role"] == "target"]
    return sorted({Path(a["path"]).stem for a in assets} - {p.name for p in photos})


def _lot(final: Path, options: Mapping[str, Any]) -> Lot:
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
        missing=_missing(manifests[0], photos),
        crs=sorted({o["crs"] for _, r, _ in found for o in r["outputs"]}),
        references=inputs.used(references, photos),
        terrain=inputs.terrain([r for _, r, _ in found]),
        packs=inputs.packs(options.get("modelpacks") or ()),
        programs=programs,
        neighbours=summary if summary.get("median_m") is not None else None,
        told=_told(options.get("info")),
        located=inputs.located(options.get("positions")),
    )


def readme_file(final: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: cascade, manifests, out, page, positions, modelpacks, info, lot_id."""
    try:
        lot = _lot(final, options)
        out = Path(options["out"])
        out.write_text(text(lot), encoding="utf-8-sig", newline="\r\n")
        if options.get("page"):
            html = page(lot, PAGE.read_text(encoding="utf-8"))
            Path(options["page"]).write_text(html, encoding="utf-8", newline="\n")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    unknown = sorted(TOLD - {"titulo", "observacoes"} - set(lot.told))
    return {"ok": True, "written": str(out), "page": options.get("page"),
            "photos": len(lot.photos), "missing": lot.missing,
            "not_informed": unknown}, 0  # fmt: skip
