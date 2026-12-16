"""What the geo side knows of each photo of a lot, for `ops lot-results` (EPIC-057 Lote 2,
ADR-067 D1, D2, D6).

`gather` reads, for the positive pairs of the run:
- the reference graph (refreshed and audited as `reference-graph-check` does): each photo's
  resolution (seed, dependent with the photo it leans on, unresolved with the reason),
  whether the Owner approved it, and its graph component;
- the provisional components (EPIC-054; a file, or the folder that holds one): the component
  of each photo, by its target asset;
- the product the project's rule gives each photo that could be usable (a graph seed or
  dependent, or a photo the SGV accepted): orthophoto or homography; without a project,
  homography, as georef-render does;
- the probable area of each photo (its own candidate's footprint).
It returns plain data, keyed by pair (`photos`, `products`) and by asset (`areas`); the lot
result itself is built on the backend side (BC-012). `geopackage` draws that result: the
layers `componentes` and `fotos`, coloured by state, in the most common CRS of the areas; a
photo with no area of its own is drawn with its component's.
"""

import hashlib
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import Layer, write_geopackage
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from ...domain import corpus
from .checking import load
from .graph_candidates import COMPONENTS
from .graph_maintenance import load_graph, refreshed
from .provisioning import photos_of

Box = tuple[float, float, float, float]
COMPONENT_COLOURS = {"resolved": "#2e7d32", "partial": "#ef6c00", "unresolved": "#c62828"}
PHOTO_COLOURS = {"direct": "#2e7d32", "approved": "#00897b", "graph": "#1565c0"}
PHOTO_COLOURS["unusable"] = "#c62828"
COMPONENT_FIELDS: tuple[tuple[str, type], ...] = (
    ("component_id", str), ("status", str), ("usable", int), ("unusable", int),
    ("next_steps", str),
)  # fmt: skip
PHOTO_FIELDS: tuple[tuple[str, type], ...] = (
    ("image_id", str), ("name", str), ("component_id", str), ("situation", str),
    ("product", str), ("reason", str), ("next_steps", str), ("area", str),
)  # fmt: skip


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _graph(folder: Path, folders: tuple[Path, Path]) -> tuple[dict[str, Any], dict[str, Any]]:
    graph, _, sha = load_graph(folder)
    edges, _ = refreshed(graph, folders, audited=folder)
    resolution = g.resolve(graph.nodes, edges, graph.diagnostics, graph.searches)
    where = {n: c.component_id for c in g.components(graph.nodes, edges) for n in c.nodes}
    chosen = {e.source: e.edge_id for e in edges if e.kind == "intra" and e.chosen and e.verified}
    photos = {}
    for node in graph.nodes:
        found = resolution[node.node_id]
        photos[node.node_id] = {
            "graph": found["status"],
            "approved": node.approval is not None,
            "via": found["via"],
            "graph_reason": found["reason"] if found["status"] == "unresolved" else None,
            "graph_component": where.get(node.node_id),
            "attempt_of_graph": chosen.get(node.node_id),
        }
    return {"graph_id": graph.graph_id, "sha256": sha}, photos


def _components(path: Path, assets: Collection[str]) -> tuple[dict[str, Any], dict[str, str]]:
    file = path / COMPONENTS if path.is_dir() else path
    found = pc.parse_components(load(file, "componentes provisórios"))
    if unknown := sorted({p.asset_id for p in found.photos} - set(assets)):
        raise pc.ComponentsError(f"componentes de outro corpus: {', '.join(unknown[:3])}")
    return {"sha256": _sha(file)}, {a: c.component_id for c in found.components for a in c.nodes}


def _product(chooser: Any, where: tuple[Path, str], accepted: bool) -> str:
    if chooser is None:
        return "homography"
    return str(chooser.choose(where[0], where[1], accepted=accepted).product)


def gather(
    manifest_path: Path,
    folders: tuple[Path, Path],
    options: Mapping[str, Any],
    accepted: Collection[str],
) -> dict[str, Any]:
    """`folders`: candidates and verdicts of the run; `options`: graph (a folder or None),
    components (a file or folder, or None), chooser (a ProductChooser or None); `accepted`:
    the pairs the SGV accepted (their ImageResult)."""
    manifest = corpus.validate(corpus.parse(load(manifest_path, "manifesto")))
    positive = {p.pair_id: p.target_asset_id for p in manifest.pairs if p.kind == "positive"}
    graph, photos = (
        (None, {}) if options.get("graph") is None else _graph(options["graph"], folders)
    )
    if unknown := sorted(set(photos) - set(positive)):
        raise corpus.CorpusError(f"o grafo é de outra rodada: {', '.join(unknown[:3])}")
    components: dict[str, Any] | None = None
    by_asset: dict[str, str] = {}
    if options.get("components") is not None:
        components, by_asset = _components(options["components"], set(positive.values()))
    products = {}
    for pair_id in sorted(positive):
        mine = photos.get(pair_id, {})
        if mine.get("graph") == "dependent":
            where = (options["graph"] / "tentativas", mine["attempt_of_graph"])
            products[pair_id] = _product(options.get("chooser"), where, True)
        elif mine.get("graph") == "seed" or pair_id in accepted:
            accept = not mine.get("approved", False)
            products[pair_id] = _product(options.get("chooser"), (folders[0], pair_id), accept)
    areas = photos_of(manifest, sorted(positive), folders[0])[1]
    return {
        "graph": graph,
        "components": components,
        "photos": {k: {**v, "component": by_asset.get(positive[k])} for k, v in photos.items()},
        "component_of": {k: by_asset.get(a) for k, a in positive.items()},
        "products": products,
        "areas": {a: [crs, list(box)] for a, (crs, box) in areas.items()},
    }


def _ring(box: Sequence[float]) -> tuple[tuple[float, float], ...]:
    x0, y0, x1, y1 = box
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))


def _union(boxes: Sequence[Sequence[float]]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip


def _photo_features(
    rows: Sequence[Mapping[str, Any]], own: Mapping[str, Any], shapes: Mapping[str, Box]
) -> tuple[Any, ...]:
    """Each photo with its own area, or its component's."""
    found = []
    for row in rows:
        box = own.get(row["image_id"]) or shapes.get(row["component_id"])
        if box is None:
            continue
        fields = {
            "image_id": row["image_id"],
            "name": row["name"],
            "component_id": row["component_id"],
            "situation": row["origin"] or "unusable",
            "product": row["product"] or "",
            "reason": row["reason"] or "",
            "next_steps": "; ".join(row["next_steps"]),
            "area": "own" if row["image_id"] in own else "component",
        }
        found.append((_ring(box), fields))
    return tuple(found)


def _component_features(
    components: Sequence[Mapping[str, Any]], shapes: Mapping[str, Box]
) -> tuple[Any, ...]:
    return tuple(
        (
            _ring(shapes[c["component_id"]]),
            {
                "component_id": c["component_id"],
                "status": c["status"],
                "usable": c["usable"],
                "unusable": c["unusable"],
                "next_steps": "; ".join(s["action"] for s in c["next_steps"]),
            },
        )
        for c in components
        if c["component_id"] in shapes
    )


def geopackage(document: Mapping[str, Any], view: Mapping[str, Any], path: Path) -> str | None:
    """The lot result as layers; returns the CRS, or None when no photo has an area."""
    common = Counter(crs for crs, _ in view["areas"].values()).most_common(1)
    if not common or not common[0][0].upper().startswith("EPSG:"):
        return None
    crs = str(common[0][0])
    own = {a: box for a, (c, box) in view["areas"].items() if c == crs}
    boxes: dict[str, list[Sequence[float]]] = {}
    for row in document["photos"]:
        if row["image_id"] in own:
            boxes.setdefault(row["component_id"], []).append(own[row["image_id"]])
    shapes = {cid: _union(found) for cid, found in boxes.items()}
    layers = [
        Layer("componentes", "POLYGON", COMPONENT_FIELDS,
              _component_features(document["components"], shapes),
              ("status", COMPONENT_COLOURS)),
        Layer("fotos", "POLYGON", PHOTO_FIELDS, _photo_features(document["photos"], own, shapes),
              ("situation", PHOTO_COLOURS)),
    ]  # fmt: skip
    write_geopackage(path, int(crs.split(":")[1]), layers)
    return crs
