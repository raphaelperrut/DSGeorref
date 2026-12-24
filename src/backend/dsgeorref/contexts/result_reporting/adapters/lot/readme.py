"""`dsgeorref ops lot-readme FINAL --cascade DIR --manifest FILE ... --out FILE
[--modelpack FILE ...] [--info FILE]` (EPIC-101): the LEIA-ME.txt of a delivered lot, from its
own reports (domain/lot/readme.py).

FINAL is the delivery (`entrega\\final`); --cascade the run it came from (the last
`vizinhas-N.json`, and per round the camera and the candidates); --manifest the corpus manifest
of each round, which names the reference of each pair and its rights. --info is a JSON of what
only the operator knows: `titulo`, `custodia`, `credito`, `licenca`, `datas` (by photo name)
and `observacoes`. A report that is missing leaves its column empty; a delivery without any
photo is unusable. Written in UTF-8 with BOM and Windows line ends, to open well in Notepad.
Exit 0 written; 1 unusable input.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.readme import MATCHERS, Delivered, Lot, text

UNUSABLE = 1
TOLD = {"titulo", "custodia", "credito", "licenca", "datas", "observacoes"}
END = "_georref.render.json"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _last(cascade: Path) -> dict[str, Any]:
    """The last neighbour check: which attempt counts for each photo."""
    files = [p for p in cascade.glob("vizinhas-*.json") if p.stem.split("-")[1].isdigit()]
    if not files:
        return {}
    return dict(_json(max(files, key=lambda p: int(p.stem.split("-")[1]))))


def _attempt(cascade: Path, name: str | None) -> tuple[Path | None, str]:
    """The folder of the round an attempt belongs to, and the suffix of its files."""
    if name is None:
        return None, ""
    suffix = "-loftr" if name.endswith("-loftr") else ""
    folder = cascade / name.removesuffix("-loftr")
    return (folder if folder.is_dir() else None), suffix


def _camera(folder: Path | None, suffix: str, pair: str) -> Mapping[str, Any]:
    file = None if folder is None else folder / f"camera{suffix}.json"
    if file is None or not file.is_file():
        return {}
    return next((dict(p) for p in _json(file).get("pairs", ()) if p["pair_id"] == pair), {})


def _matcher(folder: Path | None, suffix: str, pair: str) -> Mapping[str, Any]:
    if folder is None:
        return {}
    where = folder / ("loftr" if suffix else "ia")
    for file in sorted(where.rglob(f"{pair}.json")):
        found = _json(file).get("matcher")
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


def _references(manifests: Sequence[Path]) -> dict[str, dict[str, Any]]:
    """Per pair, its reference image."""
    found = {}
    for path in manifests:
        document = _json(path)
        sources = {s["source_id"]: s for s in document["sources"]}
        assets = {a["asset_id"]: a for a in document["assets"]}
        for pair in document["pairs"]:
            asset = assets[pair["reference_asset_id"]]
            source = sources[asset["source_id"]]
            rights = source["rights"]
            free = rights["license"] == "NOASSERTION"
            found[pair["pair_id"]] = {
                "name": Path(asset["path"]).stem,
                "provider": source["provider"],
                "acquired": asset.get("acquired"),
                "gsd_m": asset.get("gsd_m"),
                "credit": rights["attribution"],
                "license": rights["access_basis"] if free else rights["license"],
            }
    return found


def _photo(
    render: Path, final: Path, cascade: Path, checks: Mapping[str, Any], reference: Any
) -> tuple[Delivered, Mapping[str, Any], Mapping[str, Any]]:
    """The photo, its render report and the matcher that found its points."""
    base = render.name.removesuffix(END)
    report = _json(render)
    verdict = _json(final / f"{base}_georref.sgv-verdict.json")
    grid = _json(final / f"{base}_georref.output-grid.json")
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
            longitude=x0 + dx * grid["delivery"]["width"] / 2,
            latitude=y0 + dy * grid["delivery"]["height"] / 2,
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
        ),
        report,
        matcher,
    )


def _terrain(reports: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    models = [r["product"]["dem"] for r in reports if r["product"].get("dem")]
    return list({
        m["provider_id"]: {
            "name": str(m["attribution"]).split(",")[0],
            "license": m["license"],
            "attribution": m["attribution"],
        }
        for m in models
    }.values())  # fmt: skip


def _packs(paths: Sequence[str]) -> list[dict[str, Any]]:
    found = []
    for path in paths:
        pack = _json(Path(path))
        name = MATCHERS.get(pack["matcher_id"], pack["matcher_id"])
        found.append(
            {
                "name": f"{name}, pacote {pack['id']} {pack['version']}",
                "license": pack["license"]["spdx"],
                "source": pack["license"]["source"],
            }
        )
    return found


def _told(path: Any) -> dict[str, Any]:
    if path is None:
        return {}
    document = _json(Path(path))
    if not isinstance(document, dict) or set(document) - TOLD:
        raise ValueError(f"--info aceita só {', '.join(sorted(TOLD))}")
    return document


def _made(final: Path, found: Sequence[Any]) -> tuple[str, dict[str, str]]:
    """The day the last photo was made, and the programs that made them."""
    names = [photo.name for photo, _, _ in found]
    runs = [_json(final / f"{n}_georref.provenance.json")["activity"] for n in names]
    programs = dict(runs[0]["runner"]["libraries"])
    versions = [m["runtime_version"] for _, _, m in found if m.get("runtime_version")]
    if versions:
        programs["onnxruntime"] = versions[0]
    day = max(str(r["ended_at"]) for r in runs)[:10].split("-")
    return "/".join(reversed(day)), programs


def _missing(manifest: Path, photos: Sequence[Delivered]) -> list[str]:
    assets = [a for a in _json(manifest)["assets"] if a["role"] == "target"]
    return sorted({Path(a["path"]).stem for a in assets} - {p.name for p in photos})


def _used(references: Mapping[str, Any], photos: Sequence[Delivered]) -> list[dict[str, Any]]:
    names = {p.reference for p in photos}
    return list({r["name"]: r for r in references.values() if r["name"] in names}.values())


def _lot(final: Path, options: Mapping[str, Any]) -> Lot:
    cascade = Path(options["cascade"])
    renders = sorted(final.glob(f"*{END}"))
    if not renders:
        raise ValueError(f"nenhuma foto georreferenciada em {final}")
    check = _last(cascade)
    checks = {p["pair_id"]: p for p in check.get("photos", ())}
    manifests = [Path(p) for p in options["manifests"]]
    references = _references(manifests)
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
        references=_used(references, photos),
        terrain=_terrain([r for _, r, _ in found]),
        packs=_packs(options.get("modelpacks") or ()),
        programs=programs,
        neighbours=summary if summary.get("median_m") is not None else None,
        told=_told(options.get("info")),
    )


def readme_file(final: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: cascade, manifests, out, modelpacks, info, lot_id."""
    try:
        lot = _lot(final, options)
        out = Path(options["out"])
        out.write_text(text(lot), encoding="utf-8-sig", newline="\r\n")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    unknown = sorted(TOLD - {"titulo", "observacoes"} - set(lot.told))
    return {"ok": True, "written": str(out), "photos": len(lot.photos), "missing": lot.missing,
            "not_informed": unknown}, 0  # fmt: skip
