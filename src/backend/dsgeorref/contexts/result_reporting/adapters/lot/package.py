"""`dsgeorref ops lot-package FINAL --cascade DIR --manifest FILE ... --profile FILE --out DIR
[--package ID ...] [--mosaic DIR] [--used FILE ...] [--revision SHA] [--info FILE] [--reserve-gb GB]
[--max-mb MB]` (EPIC-102 Lote 2, ADR-078 D4, REQ-RMR-003): the packages of a delivered lot.

`entrega` is the whole delivery, always with the GeoTIFFs, as a folder; `resumo`, `tecnico`,
`visualizacao` and `reproducao` are zips with a part of it. Every one has LICENCAS.txt and
`pacote.json` (`lot-package` 1.0.0): its files with their SHA-256, the report of the lot it comes
from, and the photographs and scenes that are not in it. --used are the profiles the lot ran
with. There is no limit of size but the room on the disk, less the reserve; --max-mb sets one.
A package that says the same as the one there is not made again. Nothing in FINAL changes.
Exit 0 every package is there; 3 one is not (no room, over --max-mb, or it failed); 1 unusable.
"""

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot import history, inputs, packaging
from dsgeorref.contexts.result_reporting.adapters.lot.packaging import Item
from dsgeorref.contexts.result_reporting.adapters.lot.readme import END, read_lot
from dsgeorref.contexts.result_reporting.domain.lot import packages as rules
from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot, licences

OK, PART, UNUSABLE = 0, 3, 1
PAGES = {"readme": "LEIA-ME.txt", "page": "resultados.html"}


def _declared(final: Path) -> dict[str, str]:
    """The SHA-256 of each GeoTIFF, as its render report gives it."""
    found = {}
    for render in final.glob(f"*{END}"):
        for output in inputs.read(render)["outputs"]:
            for file in (output.get("file"), output.get("validity")):
                if file:
                    found[str(file["name"])] = str(file["sha256"])
    return found


def _tree(folder: Path, where: str = "") -> list[Item]:
    if not folder.is_dir():
        return []
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    return [Item(where + p.relative_to(folder).as_posix(), p) for p in files]


def _named(paths: Sequence[Path], where: str) -> list[Item]:
    """Files of many folders in one, none over another."""
    found: dict[str, Item] = {}
    for path in paths:
        name, n = path.name, 1
        while name in found:
            n += 1
            name = f"{path.stem}-{n}{path.suffix}"
        found[name] = Item(f"{where}/{name}", path)
    return list(found.values())


def _images(final: Path) -> list[Item]:
    """Every GeoTIFF of the delivery; one that is told of and is not there stops the packages."""
    declared = _declared(final)
    images = [Item(p.name, p, declared.get(p.name), True) for p in sorted(final.glob("*.tif"))]
    missing = sorted(set(declared) - {i.name for i in images})
    if missing:
        raise ValueError(f"GeoTIFF que não está na entrega: {', '.join(missing[:5])}")
    return images


def _parts(final: Path, lot: Lot, options: Mapping[str, Any]) -> dict[str, list[Item]]:
    """Every part there may be, and its files."""
    reports = [Item(f"relatorios/{p.name}", p) for p in sorted(final.glob("*_georref.*.json"))]
    manifests = [Path(m) for m in options["manifests"]]
    drawn = sorted(Path(options["mosaic"]).glob("*/previa.jpg")) if options.get("mosaic") else []
    text = json.dumps(rules.footprints(lot), ensure_ascii=False).encode("utf-8")
    pages = {part: [Item(name, final / name)] if (final / name).is_file() else []
             for part, name in PAGES.items()}  # fmt: skip
    numbered = _named([m.parent / f"{m.parent.name}.json" for m in manifests], "manifestos")
    return {
        **pages,
        "images": _images(final),
        "reports": reports,
        "points": _tree(final / "pontos", "pontos/"),
        "tables": [Item("fotos.csv", rules.table(lot)), Item("fotos.geojson", text)],
        "previews": _tree(Path(options["previews"]), "fotos/") if options.get("previews") else [],
        "mosaic": [Item(f"mosaico/{p.parent.name}.jpg", p) for p in drawn],
        "profiles": _named([Path(u) for u in options.get("used") or ()], "perfis"),
        "manifests": [Item(i.name, m) for i, m in zip(numbered, manifests, strict=True)],
        "provenance": [i for i in reports if i.name.endswith(".provenance.json")],
        "history": _tree(Path(options["cascade"]) / "relatorios", "historico/"),
    }


def _head(lot: Lot, options: Mapping[str, Any], profile_sha: str) -> dict[str, Any]:
    reports, _ = history.earlier(Path(options["cascade"]) / "relatorios")
    report = {"number": reports[-1][0]["number"], "sha256": reports[-1][1]} if reports else None
    documents = [inputs.read(Path(m)) for m in options["manifests"]]
    return {
        "schema_version": rules.VERSION,
        "lot_id": lot.lot_id,
        "created_at": history.now(),
        "report": report,
        "revision": options.get("revision"),
        "profile_sha256": profile_sha,
        "photos": len(lot.photos),
        "left_out": rules.left_out(documents, lot),
        "not_told": rules.not_told(lot),
    }


def _same(there: Mapping[str, Any] | None, head: Mapping[str, Any], items: list[Item]) -> bool:
    """The package there is came from the same report and holds the same names."""
    if there is None or head["report"] is None:
        return False
    keys = ("report", "profile_sha256", "left_out")
    names = [f["name"] for f in there.get("files", ())]
    return all(there.get(k) == head[k] for k in keys) and names == [i.name for i in items]


def _need(items: Sequence[Item], linked: bool) -> int:
    return sum(i.size for i in items if not (linked and i.link))


def _one(
    row: Mapping[str, Any], items: list[Item], head: Mapping[str, Any], options: Mapping[str, Any]
) -> dict[str, Any]:
    """Makes a package, or says why not. `options`: out, linked, reserve, most."""
    name = rules.folder_name(str(head["lot_id"]), row["id"])
    target = Path(options["out"]) / (name if row["form"] == "folder" else f"{name}.zip")
    told: dict[str, Any] = {"id": row["id"], "title": row["title"], "path": str(target)}
    if _same(packaging.read_document(target, name), head, items):
        return {**told, "status": "unchanged", "bytes": packaging.size_of(target), "why": None}
    need = _need(items, options["linked"] and row["form"] == "folder")
    room = shutil.disk_usage(options["out"]).free - options["reserve"]
    if need > room:
        short = f"{(need - room) / rules.GB:.1f}".replace(".", ",")
        why = f"faltam {short} GB no disco"
        return {**told, "status": "no_room", "bytes": need, "why": why}
    try:
        size, put = packaging.write(items, {**head, "package": row["id"]}, target, options["most"])
    except (OSError, ValueError) as error:
        packaging.clear(Path(options["out"]))
        return {
            **told,
            "status": "failed",
            "bytes": None,
            "why": f"{type(error).__name__}: {error}",
        }
    if put:
        return {**told, "status": "made", "bytes": size, "why": None}
    return {**told, "status": "too_big", "bytes": size, "why": "passa do tamanho pedido"}


def profile_of(options: Mapping[str, Any]) -> dict[str, Any]:
    return rules.parse_profile(inputs.read(Path(options["profile"])))


def _limits(profile: Mapping[str, Any], options: Mapping[str, Any]) -> tuple[int, int | None]:
    given, most = options.get("reserve_gb"), options.get("max_mb")
    reserve = float(profile["reserve_gb"] if given is None else given)
    if reserve < 0 or (most is not None and float(most) <= 0):
        raise ValueError("--reserve-gb a partir de 0 e --max-mb maior que 0")
    return int(reserve * rules.GB), None if most is None else int(float(most) * 1024**2)


def package_file(final: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: the ones of the lot-readme that tell of the lot, profile, out, package, previews,
    used, revision, reserve_gb, max_mb."""
    try:
        profile = profile_of(options)
        rows = rules.wanted(profile, options.get("package") or ())
        reserve, most = _limits(profile, options)
        lot, out = read_lot(final, options), Path(options["out"])
        out.mkdir(parents=True, exist_ok=True)
        packaging.clear(out)
        parts = _parts(final, lot, options)
        head = _head(lot, options, packaging.sha256_of(Path(options["profile"])))
        terms = Item("LICENCAS.txt", licences(lot))
        sample = next((i.source for i in parts["images"] if isinstance(i.source, Path)), None)
        ready = {"out": out, "linked": packaging.can_link(sample, out), "reserve": reserve,
                 "most": most}  # fmt: skip
        made = [_one(r, [*(i for p in r["parts"] for i in parts[p]), terms], head, ready)
                for r in rows]  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    ok = all(m["status"] in ("made", "unchanged") for m in made)
    told = {"ok": ok, "out": str(out), "linked": ready["linked"], "packages": made,
            "not_told": head["not_told"]}  # fmt: skip
    return told, OK if ok else PART
