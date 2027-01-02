"""`dsgeorref ops lot-package FINAL --cascade DIR --manifest FILE ... --profile FILE --out DIR
[--package ID ...] [--mosaic DIR] [--used FILE ...] [--revision SHA] [--info FILE] [--reserve-gb GB]
[--max-mb MB] [--title TEXT] [--photos DIR] [--root DIR]
[--folder-name NAME] [--review FILE]` (EPIC-102 Lote 2, ADR-078 D4, REQ-RMR-003; EPIC-113
Lote 6, ADR-084): the packages of a delivered lot.

`entrega` is the whole delivery as a folder: the GeoTIFFs in EPSG:4674, every photo with the
address of its original (--photos, or --root and the manifests), why the others have no file, and
the label of the box of photographs, called by --title (EPIC-034, ADR-085), and the heat map, when
`lot-heat` measured the photos (EPIC-038, ADR-094). With --review, what
people decided (`lot-review` 1.0.0): the refused photos go to a folder of their own (EPIC-035);
`resumo`, `tecnico`, `visualizacao` and `reproducao` are zips with a part of it. Every one has
LICENCAS.txt and `pacote.json` (`lot-package`): its files with their SHA-256, the report of
the lot it comes from, and the photographs and scenes that are not in it. --used are the profiles
the lot ran with. There is no limit of size but the room on the disk, less the reserve; --max-mb
sets one. A package that says the same as the one there is not made again. Nothing in FINAL
changes. One made again says which came before it, with its SHA-256, and keeps its `pacote.json` in
`historico/entregas`; one that this version of the system does not open stays as it is (EPIC-105).
Exit 0 every package is there; 3 one is not (no room, over --max-mb, or it failed); 1 unusable.
"""

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.adapters.provenance.tracing import beside
from dsgeorref.contexts.result_reporting.adapters.lot import history, inputs, packaging, superseded
from dsgeorref.contexts.result_reporting.adapters.lot.heat import heat_map
from dsgeorref.contexts.result_reporting.adapters.lot.originals import originals
from dsgeorref.contexts.result_reporting.adapters.lot.packaging import Item
from dsgeorref.contexts.result_reporting.adapters.lot.readme import END, read_lot
from dsgeorref.contexts.result_reporting.domain.lot import packages as rules
from dsgeorref.contexts.result_reporting.domain.lot import photos
from dsgeorref.contexts.result_reporting.domain.lot.photos import IMAGES
from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot, licences
from dsgeorref.contexts.result_reporting.domain.lot.review import REFUSED, REVIEW, Review

OK, PART, UNUSABLE = 0, 3, 1
GEOGRAPHIC = "_georref_epsg_4674"
OUTLINE = "contorno.geojson"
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


def _images(final: Path, review: Review) -> list[Item]:
    """The GeoTIFFs of the delivery, in EPSG:4674; one that is told of and is not there stops the
    packages. The ones in metres are only of the work."""
    declared = _declared(final)
    there = {p.name: p for p in sorted(final.glob(f"*{GEOGRAPHIC}*.tif"))}
    images = [
        Item(f"{REFUSED if review.refused(n.split(GEOGRAPHIC)[0]) else IMAGES}/{n}", p,
             declared.get(n), True)
        for n, p in there.items()
    ]  # fmt: skip
    missing = sorted({n for n in declared if GEOGRAPHIC in n} - set(there))
    if missing:
        raise ValueError(f"GeoTIFF que não está na entrega: {', '.join(missing[:5])}")
    return images


def _listing(
    lot: Lot, options: Mapping[str, Any], home: Path, review: Review
) -> tuple[list[Item], list[Item]]:
    """The table of all the photos, and a document for each one without a file."""
    cascade, delivered = Path(options["cascade"]), {p.name for p in lot.photos}
    began = originals(cascade, delivered, options)
    rows, known = photos.rows(lot, began, str(home), os.sep, review), {o.name: o for o in began}

    def item(name: str, document: Mapping[str, Any]) -> Item:
        text = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
        return Item(name, text.encode("utf-8"))

    alone = [
        item(f"{photos.UNDELIVERED}/{r['name']}.json", photos.undelivered(r, known[r["name"]]))
        for r in rows
        if r["georeferenced"] is None
    ]
    listed = [
        Item("fotos.csv", photos.table(lot, rows, review)),
        item("fotos.json", photos.document(lot, rows)),
    ]
    if review.decisions:
        listed.append(Item(REVIEW, Path(options["review"])))
    return listed, alone


def _label(options: Mapping[str, Any]) -> list[Item]:
    """The page to stick on the box of photographs, beside the images, and the outline of the lot;
    drawn on the geo side."""
    drawn = options.get("label")
    pages = sorted(Path(drawn).glob("*.pdf")) if drawn else []
    outline = [Item(OUTLINE, Path(drawn) / OUTLINE)] if drawn and pages else []
    return [*(Item(f"{IMAGES}/{p.name}", p) for p in pages), *outline]


def _pages(final: Path, review: Review) -> dict[str, list[Item]]:
    """The LEIA-ME was written before anyone looked: what was decided comes at its end."""
    pages = {part: [Item(name, final / name)] if (final / name).is_file() else []
             for part, name in PAGES.items()}  # fmt: skip
    if review.decisions and pages["readme"]:
        name = PAGES["readme"]
        told = (final / name).read_bytes() + review.lines().encode("utf-8")
        pages["readme"] = [Item(name, told)]
    return pages


def _parts(
    final: Path, lot: Lot, options: Mapping[str, Any], home: Path, review: Review
) -> dict[str, list[Item]]:
    """Every part there may be, and its files. `home`: where the delivery will be."""
    listed, alone = _listing(lot, options, home, review)
    reports = [Item(f"relatorios/{p.name}", p) for p in sorted(final.glob("*_georref.*.json"))]
    # how the points of each were found, too: the cascade may be deleted (EPIC-049, ADR-090 D1)
    reports += [Item(f"relatorios/{n}", p) for n, p in beside(final, Path(options["cascade"]))]
    manifests = [Path(m) for m in options["manifests"]]
    drawn = sorted(Path(options["mosaic"]).glob("*/previa.jpg")) if options.get("mosaic") else []
    text = json.dumps(rules.footprints(lot, review), ensure_ascii=False).encode("utf-8")
    numbered = _named([m.parent / f"{m.parent.name}.json" for m in manifests], "manifestos")
    return {
        **_pages(final, review),
        "images": _images(final, review),
        "reports": reports,
        "points": _tree(final / "pontos", "pontos/"),
        "tables": [*listed, Item("fotos.geojson", text)],
        "undelivered": alone,
        "label": _label(options),
        "heat": heat_map(final, lot, review),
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
        "review_sha256": packaging.sha256_of(Path(options["review"]))
        if options.get("review")
        else None,
        "photos": len(lot.photos),
        "left_out": rules.left_out(documents, lot),
        "not_told": rules.not_told(lot),
    }


def _same(there: Mapping[str, Any] | None, head: Mapping[str, Any], items: list[Item]) -> bool:
    """The package there is came from the same report and holds the same names."""
    if there is None or head["report"] is None:
        return False
    keys = ("report", "profile_sha256", "review_sha256", "left_out")
    names = [f["name"] for f in there.get("files", ())
             if not f["name"].startswith(f"{superseded.KEPT}/")]  # fmt: skip
    return all(there.get(k) == head[k] for k in keys) and names == [i.name for i in items]


def _need(items: Sequence[Item], linked: bool) -> int:
    return sum(i.size for i in items if not (linked and i.link))


def _target(row: Mapping[str, Any], lot_id: str, options: Mapping[str, Any]) -> Path:
    """`folder_name` is how the person wants the folder of the delivery to be called."""
    name = rules.folder_name(lot_id, row["id"])
    if row["form"] == "folder":
        return Path(options["out"]) / str(options.get("folder_name") or name)
    return Path(options["out"]) / f"{name}.zip"


def _one(
    row: Mapping[str, Any], items: list[Item], head: Mapping[str, Any], options: Mapping[str, Any]
) -> dict[str, Any]:
    """Makes a package, or says why not. `options`: out, linked, reserve, most."""
    target = _target(row, str(head["lot_id"]), options)
    name = target.stem if target.suffix == ".zip" else target.name
    told: dict[str, Any] = {"id": row["id"], "title": row["title"], "path": str(target)}
    if _same(packaging.read_document(target, name), head, items):
        return {**told, "status": "unchanged", "bytes": packaging.size_of(target), "why": None}
    try:
        previous, history_of = superseded.after(target, name)
    except (ValueError, KeyError, TypeError) as error:
        return {**told, "status": "failed", "bytes": None, "why": str(error)}
    items = [*items, *history_of]
    need = _need(items, options["linked"] and row["form"] == "folder")
    room = shutil.disk_usage(options["out"]).free - options["reserve"]
    if need > room:
        short = f"{(need - room) / rules.GB:.1f}".replace(".", ",")
        why = f"faltam {short} GB no disco"
        return {**told, "status": "no_room", "bytes": need, "why": why}
    try:
        whole = {**head, "package": row["id"], "previous": previous}
        size, put = packaging.write(items, whole, target, options["most"])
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
        whole = next((r for r in rows if "images" in r["parts"]), None)
        home = _target(whole, lot.lot_id, options) if whole else final
        parts = _parts(
            final, lot, options, home.resolve(), inputs.review(final, options.get("review"))
        )
        head = _head(lot, options, packaging.sha256_of(Path(options["profile"])))
        terms = Item("LICENCAS.txt", licences(lot))
        sample = next((i.source for i in parts["images"] if isinstance(i.source, Path)), None)
        ready = {"out": out, "linked": packaging.can_link(sample, out), "reserve": reserve,
                 "most": most, "folder_name": options.get("folder_name")}  # fmt: skip
        made = [_one(r, [*(i for p in r["parts"] for i in parts[p]), terms], head, ready)
                for r in rows]  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error!r}"]}, UNUSABLE
    ok = all(m["status"] in ("made", "unchanged") for m in made)
    told = {"ok": ok, "out": str(out), "linked": ready["linked"], "packages": made,
            "not_told": head["not_told"]}  # fmt: skip
    return told, OK if ok else PART
