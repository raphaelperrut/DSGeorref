"""`ops provisional-components-preview DIR --manifest FILE --out DIR [--run DIR] [--root DIR]`
and `ops provisional-components-correct DIR --correct FILE --out DIR` (EPIC-054 Lote 3,
ADR-064, D6 and D7).

The preview of a version of the provisional components, for a person to judge it:
- `componentes.gpkg`, with the run (--run): layer `componentes`, each photo's probable area
  coloured by its component, and layer `ligacoes`, a line between the areas of each pair
  with clues (joins, does not join, conflict), both styled for QGIS;
- with the corpus root, `folhas/`: a contact sheet per component (the photos alone share
  `sozinhas`), 36 photos at most per sheet, in the order of their names;
- `preview.json`: the components with their photos, colour and weakest join, the
  conflicts, the photos not drawn and the problems.
The correction applies a `provisional-corrections` 1.0.0 file to a version and writes a new
one in --out, with `previous` naming the one corrected; nothing is recomputed. Exit 0;
3 with something set aside (a photo unreadable or not drawn); 1 unusable inputs.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.contact_sheets import contact_sheet
from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import Layer, write_geopackage
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from ...domain import corpus
from .checking import corpus_root, load
from .filesystem import LocalCorpusFiles
from .provisioning import DOCUMENT, photos_of, targets

OK, PROBLEMS, UNUSABLE = 0, 3, 1
PALETTE: tuple[str, ...] = ("#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46f0f0")
PALETTE += ("#f032e6", "#bcf60c", "#008080", "#9a6324", "#800000", "#000075")
ALONE, PER_SHEET, TILE = "#9e9e9e", 36, 192
STATES = {"junta": "#2e7d32", "não junta": "#ef6c00", "conflito": "#c62828"}


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _colours(groups: Sequence[pc.Group]) -> dict[str, str]:
    shared = [g for g in groups if len(g.nodes) > 1]
    found = {g.component_id: PALETTE[i % len(PALETTE)] for i, g in enumerate(shared)}
    return found | {g.component_id: ALONE for g in groups if len(g.nodes) == 1}


def _state(link: pc.Link, profile: pc.ComponentsProfile) -> str:
    return "conflito" if link.conflict else "junta" if profile.joins(link) else "não junta"


AREA_FIELDS: tuple[tuple[str, type], ...] = (("node_id", str), ("name", str))
AREA_FIELDS += (("component_id", str), ("size", int), ("color", str))
LINK_FIELDS = (("a", str), ("b", str), ("score", float), ("estado", str), ("fontes", str))


def _area_fields(
    node: str, name: str, group: pc.Group, colours: Mapping[str, str]
) -> dict[str, object]:
    return {
        "node_id": node,
        "name": name,
        "component_id": group.component_id,
        "size": len(group.nodes),
        "color": colours[group.component_id],
    }


def _link_fields(link: pc.Link, profile: pc.ComponentsProfile) -> dict[str, object]:
    return {
        "a": link.a,
        "b": link.b,
        "score": profile.score(link),
        "estado": _state(link, profile),
        "fontes": ",".join(c.source for c in link.clues),
    }


def _box(box: pc.clues.Box) -> tuple[tuple[float, float], ...]:
    x0, y0, x1, y1 = box
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))


def _centre(box: pc.clues.Box) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _geopackage(
    read: pc.ProvisionalComponents, areas: Mapping[str, Any], out: Path, colours: Mapping[str, str]
) -> tuple[str | None, list[str]]:
    """The layers in the most common CRS of the areas; returns it and the photos not drawn."""
    crs, drawn = _drawn(areas)
    missing = [p.node_id for p in read.photos if p.node_id not in drawn]
    if crs is None:
        return None, [p.node_id for p in read.photos]
    group = {n: g for g in read.components for n in g.nodes}
    names = {p.node_id: p.name for p in read.photos}
    polygons = tuple(
        (_box(box), _area_fields(n, names[n], group[n], colours))
        for n, box in sorted(drawn.items())
    )
    lines = tuple(
        ((_centre(drawn[k.a]), _centre(drawn[k.b])), _link_fields(k, read.profile))
        for k in read.links
        if k.a in drawn and k.b in drawn
    )
    layers = [
        Layer("componentes", "POLYGON", AREA_FIELDS, polygons, ("component_id", dict(colours))),
        Layer("ligacoes", "LINESTRING", LINK_FIELDS, lines, ("estado", STATES)),
    ]
    write_geopackage(out / "componentes.gpkg", int(crs.split(":")[1]), layers)
    return crs, missing


def _drawn(areas: Mapping[str, Any]) -> tuple[str | None, dict[str, pc.clues.Box]]:
    """The most common CRS of the areas (an EPSG code) and the areas in it."""
    common = Counter(a[0] for a in areas.values()).most_common(1)
    if not common or not common[0][0].upper().startswith("EPSG:"):
        return None, {}
    return common[0][0], {n: a[1] for n, a in areas.items() if a[0] == common[0][0]}


def _sheets(
    read: pc.ProvisionalComponents, files: Mapping[str, Path], out: Path
) -> tuple[list[str], list[str]]:
    """The contact sheets; returns their names and the photos unreadable."""
    folder = out / "folhas"
    folder.mkdir()
    names = {p.node_id: p.name for p in read.photos}
    alone = [n for g in read.components if len(g.nodes) == 1 for n in g.nodes]
    groups = [(g.component_id, list(g.nodes)) for g in read.components if len(g.nodes) > 1]
    made, unreadable = [], []
    for stem, nodes in [*groups, ("sozinhas", alone)]:
        ordered = sorted(nodes, key=lambda n: names[n])
        chunks = [ordered[i : i + PER_SHEET] for i in range(0, len(ordered), PER_SHEET)]
        for i, chunk in enumerate(chunks, 1):
            name = f"{stem}.png" if len(chunks) == 1 else f"{stem}-{i:02d}.png"
            photos = [(names[n], files[n]) for n in chunk]
            unreadable += contact_sheet(photos, TILE, folder / name)
            made.append(f"folhas/{name}")
    return made, unreadable


def _report(
    read: pc.ProvisionalComponents, colours: Mapping[str, str], sha256: str
) -> dict[str, Any]:
    names = {p.node_id: p.name for p in read.photos}
    group = {n: g.component_id for g in read.components for n in g.nodes}
    joins = [k for k in read.links if read.profile.joins(k) and group[k.a] == group[k.b]]
    weakest: dict[str, float] = {}
    for k in joins:
        weakest[group[k.a]] = min(weakest.get(group[k.a], 1.0), read.profile.score(k))
    return {
        "components_id": read.components_id,
        "components_sha256": sha256,
        "components": [
            {
                "component_id": g.component_id,
                "size": len(g.nodes),
                "color": colours[g.component_id],
                "photos": [{"node_id": n, "name": names[n]} for n in g.nodes],
                "weakest_join": weakest.get(g.component_id),
            }
            for g in read.components
        ],
        "conflicts": [
            {"a": k.a, "b": k.b, "detail": next(c.detail for c in k.clues if c.conflict)}
            for k in read.links
            if k.conflict
        ],
    }


def _read(folder: Path) -> tuple[pc.ProvisionalComponents, dict[str, Any], str]:
    path = folder / DOCUMENT
    document = load(path, "componentes provisórios")
    return pc.parse_components(document), document, hashlib.sha256(path.read_bytes()).hexdigest()


def _preview_inputs(
    folder: Path, manifest_path: Path, out: Path, run: Path | None
) -> tuple[pc.ProvisionalComponents, str, Any, dict[str, Any], dict[str, Any]]:
    read, _, sha256 = _read(folder)
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    assets = {a.asset_id: a for a in manifest.assets}
    if any(p.node_id not in assets for p in read.photos):
        raise corpus.CorpusError("os componentes são de fotos fora deste manifesto")
    areas = {} if run is None else photos_of(manifest, targets(manifest, run)[0], run)[1]
    out.mkdir(parents=True, exist_ok=True)
    if (out / "preview.json").exists():
        raise corpus.CorpusError("preview.json já existe em --out")
    return read, sha256, manifest, assets, areas


def preview_file(
    folder: Path, manifest_path: Path, out: Path, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: run (the georef-run folder, for the probable areas), root, env."""
    try:
        read, sha256, manifest, assets, areas = _preview_inputs(
            folder, manifest_path, out, options.get("run")
        )
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    colours = _colours(read.components)
    report = _report(read, colours, sha256)
    problems: list[str] = []
    crs, missing = _geopackage(read, areas, out, colours) if areas else (None, [])
    if areas and missing:
        problems.append(f"{len(missing)} foto(s) sem área provável fora do GPKG")
    base = corpus_root(manifest, options.get("root"), options.get("env", {}))
    sheets: list[str] = []
    if base is not None:
        files = LocalCorpusFiles(base)
        located = {p.node_id: files.locate(assets[p.node_id].path) for p in read.photos}
        sheets, unreadable = _sheets(read, located, out)
        problems += [f"foto ilegível na folha de contato: {n}" for n in unreadable]
    report |= {"gpkg": "componentes.gpkg" if crs else None, "crs": crs, "not_drawn": missing}
    report |= {"sheets": sheets, "ok": not problems, "problems": problems}
    _write(out / "preview.json", report)
    return report, OK if not problems else PROBLEMS


def correct_file(folder: Path, corrections: Path, out: Path) -> tuple[dict[str, Any], int]:
    """A new version of the components in `folder`, with the corrections asked."""
    try:
        read, previous, sha256 = _read(folder)
        now = datetime.now(UTC)
        fixes = pc.parse_corrections(
            load(corrections, "correções"), now.isoformat(timespec="seconds")
        )
        base = read.components_id.split("-corrigido-")[0]
        head = {
            "components_id": f"{base}-corrigido-{now:%Y%m%dT%H%M%SZ}",
            "created_at": now.isoformat(timespec="seconds"),
        }
        document = pc.corrected_document(previous, sha256, fixes, head)
        if (out / DOCUMENT).exists():
            raise corpus.CorpusError(f"{DOCUMENT} já existe em --out (versões são imutáveis)")
    except (ValueError, KeyError, TypeError, OSError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    out.mkdir(parents=True, exist_ok=True)
    _write(out / DOCUMENT, document)
    before = {tuple(g.nodes) for g in read.components}
    after = [c["nodes"] for c in document["components"]]
    return {
        "ok": True,
        "components_id": document["components_id"],
        "previous": document["previous"],
        "corrections": len(fixes),
        "changed": {
            "before": [list(g) for g in sorted(before - {tuple(a) for a in after})],
            "after": [a for a in after if tuple(a) not in before],
        },
    }, OK
