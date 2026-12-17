"""`dsgeorref ops reference-prepare BUSCA --request FILE --profile FILE --manifest FILE
--recipes FILE --out DIR [--root DIR] [--scenes DIR] [--download --catalogues FILE --policy FILE
[--audit FILE]]` (EPIC-059 Lote 3, ADR-068 D7, D9; download, Lote 5a).

Makes the scenes a search chose (`reference-search` 1.0.0 in BUSCA, checked against its
request and profile) the references of the photos they cover, by each source's recipe
(`reference-recipes` 1.0.0), and writes the corpus manifest that matches those photos
against them (alternative_manifest.py), so that `georef-run --pair` runs only the new pairs.
- The scene's files: a local folder's scene is its own path; a catalogue scene is the file
  named as its URL in `--scenes` (downloaded from `urls.txt`, or by `--download`: the
  missing files through the EPIC-058 gateway, under the policy, with progress); the
  recipe's other bands are its sibling files. A scene not `available`, of a source
  without a recipe (the CBERS-4A, already the lot's reference), or whose files are missing
  or refused, is left out with the reason.
- The area kept is the union of the covered photos' areas, grown by the recipe's margin and
  each photo's uncertainty; the reference stays in the scene's CRS and resolution.
- The photos are matched by the request's `photo_id`: a target asset or a pair of the
  manifest; their positive pairs get the new reference.
`--out` is a new folder inside the corpus root: `referencias/`, `gabaritos/` (the ground
truth carried to the scene's CRS), `manifest.json` and `prepared.json`. A matching profile
whose `working_gsd_m` is not finer than the reference's resolution fits it (README).
Exit 0 every chosen alternative scene prepared; 3 some left out (written); 1 unusable input
(nothing left in --out, even when the derived manifest is refused after the references).
"""

import json
import math
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pyproj
import rasterio

from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.downloading import (
    SceneDownloads,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.positioning import (
    position as scene_position,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.preparing import prepare
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import (
    SceneError,
    parse_reference_search,
    parse_source_profile,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import (
    Recipes,
    parse_recipes,
    sibling,
)

from ...domain import corpus, sgv
from .alternative_bridge import BridgeSettings, Cbers, bridge_scene
from .alternative_manifest import Derived, Reference, asset_id, file_digest
from .checking import corpus_root, load

OK, PARTIAL, UNUSABLE = 0, 3, 1
METRES_PER_DEGREE = 111_320.0


def _grown(bounds: list[float], metres: float) -> tuple[float, float, float, float]:
    west, south, east, north = bounds
    dy = metres / METRES_PER_DEGREE
    dx = dy / max(math.cos(math.radians((south + north) / 2)), 0.01)
    return (west - dx, south - dy, east + dx, north + dy)


def _box(photos: list[Mapping[str, Any]], margin: float) -> tuple[float, float, float, float]:
    boxes = [_grown(p["area"]["bounds"], margin + p["uncertainty_m"]) for p in photos]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _files(scene: Mapping[str, Any], inputs: Mapping[str, Any]) -> list[Path]:
    url, scenes = str(scene["url"]), inputs["scenes"]
    own = Path(url)
    if urlparse(url).scheme in ("http", "https"):
        if scenes is None:
            raise SceneError("cena de catálogo: baixe a URL (urls.txt) para --scenes")
        own = scenes / Path(urlparse(url).path).name
    recipe = inputs["recipes"].recipes[scene["source_id"]]
    paths = [own.with_name(sibling(own.name, band)) for band in recipe.bands]
    if inputs["downloads"] is not None and urlparse(url).scheme in ("http", "https"):
        inputs["downloads"].fetch(scene, list(dict.fromkeys(p.name for p in paths)))
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        raise SceneError(f"arquivo ausente: {', '.join(missing)}")
    return paths


def _skip(scene: Mapping[str, Any], recipes: Recipes) -> str | None:
    if scene["source_id"] not in recipes.recipes:
        return "fonte sem receita (a referência principal do lote)"
    if scene["availability"] != "available":
        return f"cena não disponível: {scene['availability']}"
    return None


def _pairs(manifest: Mapping[str, Any], photo_id: str) -> list[Mapping[str, Any]]:
    return [
        p
        for p in manifest["pairs"]
        if p["kind"] == "positive" and photo_id in (p["target_asset_id"], p["pair_id"])
    ]


def _cbers(areas: list[Mapping[str, Any]], derived: Derived) -> Cbers:
    """The lot's reference of the first covered photo: where its positive pair looks."""
    pairs = [q for p in areas for q in _pairs(derived.document, p["id"])]
    if not pairs:
        raise SceneError("nenhum par positivo das fotos cobertas: sem CBERS-4A para a ponte")
    asset = next(a for a in derived.document["assets"]
                 if a["asset_id"] == pairs[0]["reference_asset_id"])  # fmt: skip
    return Cbers(asset["asset_id"], derived.root / asset["path"], asset["sha256"], asset["crs"])


def _made(scene: Mapping[str, Any], area: Any, inputs: Mapping[str, Any], derived: Derived) -> Any:
    """(Prepared, Bridge | None): bridged to the CBERS-4A (D11), or as it is (--no-bridge)."""
    out = derived.root / derived.folder
    if inputs["bridge"] is not None:
        position = scene_position(scene["paths"][0])
        cbers = _cbers(inputs["covered"], derived)
        bridged, made = bridge_scene({**scene, "position": position}, area, cbers,
                                     inputs["bridge"], out)  # fmt: skip
        if made is None:
            raise SceneError(f"{bridged.reason} (registro em pontes/{scene['asset']}.json)")
        return made, bridged
    if scene_position(scene["paths"][0]).kind == "gcps":
        raise SceneError("cena sem grade (só pontos de controle): precisa da ponte")
    path = out / "referencias" / f"{scene['asset']}.tif"
    return prepare(list(scene["paths"]), scene["recipe"], area, path), None


def _coverage(path: Path, bounds: Sequence[float]) -> float:
    """The share of a photo's area (degrees) the reference covers with valid pixels."""
    with rasterio.open(path) as src:
        to_ref = pyproj.Transformer.from_crs("EPSG:4326", src.crs.to_wkt(), always_xy=True)
        west, south, east, north = bounds
        box = to_ref.transform_bounds(west, south, east, north, densify_pts=21)
        window = rasterio.windows.from_bounds(*box, transform=src.transform)
        data = src.read(1, window=window, boundless=True, fill_value=0)
    return float((data > 0).mean()) if data.size else 0.0


def _one(scene: Mapping[str, Any], inputs: Mapping[str, Any], derived: Derived) -> dict[str, Any]:
    """Prepares one chosen scene and adds its pairs (raises SceneError to leave it out)."""
    recipes: Recipes = inputs["recipes"]
    photos = [p for p in inputs["photos"] if scene["scene_id"] in p["covered_by"]]
    areas = [inputs["areas"][p["photo_id"]] for p in photos if p["photo_id"] in inputs["areas"]]
    if not areas:
        raise SceneError("nenhuma foto com área coberta pela cena")
    inputs = {**inputs, "covered": areas}
    paths = _files(scene, inputs)
    name = asset_id(scene["scene_id"])
    path = f"{derived.folder}/referencias/{name}.tif"
    recipe = recipes.recipes[scene["source_id"]]
    made, bridged = _made({**scene, "paths": paths, "recipe": recipe, "asset": name},
                          _box(areas, recipes.margin_m), inputs, derived)  # fmt: skip
    coverage = {p["id"]: _coverage(derived.root / path, p["area"]["bounds"]) for p in areas}
    kept = [p for p in areas if coverage[p["id"]] >= inputs["min_coverage"]]
    if not kept:
        (derived.root / path).unlink(missing_ok=True)
        worst = ", ".join(f"{k} {v:.0%}" for k, v in coverage.items())
        raise SceneError(f"cobertura válida abaixo de {inputs['min_coverage']:.0%}: {worst}")
    ref = Reference(
        name,
        scene["source_id"],
        path,
        file_digest(derived.root / path),
        (derived.root / path).stat().st_size,
        made.crs,
        made.gsd_m,
        str(scene["datetime"])[:10],
        made.bounds,
    )
    derived.add_source(ref.source_id, recipe.source)
    derived.add_reference(ref)
    pairs = [
        derived.add_pair(pair, ref) for p in kept for pair in _pairs(derived.document, p["id"])
    ]
    return {
        "scene_id": scene["scene_id"],
        "source_id": ref.source_id,
        "asset_id": name,
        "crs": made.crs,
        "gsd_m": made.gsd_m,
        "valid_fraction": round(made.valid_fraction, 4),
        "photos": [p["photo_id"] for p in photos],
        "coverage": {k: round(v, 4) for k, v in coverage.items()},
        "pairs": pairs,
        "bridge": None if bridged is None else {
            "verdict": bridged.verdict, "shift_m": bridged.shift_m,
            "record": f"pontes/{name}.json"},
    }  # fmt: skip


def _bridge_settings(options: Mapping[str, Any], recipes: Recipes) -> BridgeSettings:
    """The bridge's matching and SGV profiles (D11: the default; --no-bridge to compare)."""
    if not options.get("bridge_profile") or not options.get("sgv_profile"):
        raise SceneError("a ponte exige --bridge-profile e --sgv-profile (ou --no-bridge)")
    if any(r.bridge_buffer_m is None for r in recipes.recipes.values()):
        raise SceneError("receitas sem bridge.buffer_m (1.0.0): use as 1.1.0 ou --no-bridge")
    return BridgeSettings(
        homography.parse_profile(load(Path(options["bridge_profile"]), "perfil da ponte")),
        sgv.parse_sgv_profile(load(Path(options["sgv_profile"]), "perfil do SGV da ponte")),
    )


def _inputs(search: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], Derived]:
    request = load(Path(options["request"]), "pedido da busca")
    document = load(search / "reference-search.json", "reference-search.json")
    parse_reference_search(document, request, load(Path(options["profile"]), "perfil da busca"))
    manifest_doc = load(Path(options["manifest"]), "manifesto")
    manifest = corpus.validate(corpus.parse(manifest_doc))
    root = corpus_root(manifest, options.get("root"), options.get("env", {}))
    if root is None:
        raise corpus.CorpusError(f"raiz do corpus indisponível: use --root ou {manifest.root_env}")
    out = Path(options["out"]).resolve()
    if root.resolve() not in out.parents:
        raise corpus.CorpusError("--out precisa ficar dentro da raiz do corpus")
    if out.exists() and any(out.iterdir()):
        raise corpus.CorpusError(f"pasta de saída não vazia: {out}")
    areas = {
        p["photo_id"]: {"id": p["photo_id"], **p}
        for p in request["photos"]
        if p["area"]["kind"] == "bbox"
    }
    scenes = None if options.get("scenes") is None else Path(options["scenes"])
    downloads = None
    if options.get("download"):
        if scenes is None or not options.get("catalogues") or not options.get("policy"):
            raise SceneError("--download exige --scenes, --catalogues e --policy")
        profile = load(Path(options["profile"]), "perfil da busca")
        downloads = SceneDownloads(
            Path(options["catalogues"]), profile, Path(options["policy"]), scenes, options
        )
    recipes = parse_recipes(load(Path(options["recipes"]), "receitas"))
    search_profile = parse_source_profile(load(Path(options["profile"]), "perfil da busca"))
    inputs = {
        "document": document,
        "downloads": downloads,
        "bridge": None if options.get("no_bridge") else _bridge_settings(options, recipes),
        "min_coverage": search_profile.min_coverage,
        "photos": document["photos"],
        "areas": areas,
        "recipes": recipes,
        "scenes": scenes,
    }
    folder = out.relative_to(root.resolve()).as_posix()
    return inputs, Derived(manifest_doc, root.resolve(), folder)


def prepare_file(search: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: request, profile, manifest, recipes, out, root, scenes, env; download,
    catalogues, policy, audit (and resolver, in tests)."""
    try:
        inputs, derived = _inputs(search, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    by_id = {s["scene_id"]: s for s in inputs["document"]["scenes"]}
    prepared, left = [], []
    for scene_id in inputs["document"]["chosen"]:
        scene = by_id[scene_id]
        if reason := _skip(scene, inputs["recipes"]):
            left.append({"scene_id": scene_id, "source_id": scene["source_id"], "reason": reason})
            continue
        try:
            prepared.append(_one(scene, inputs, derived))
        except (SceneError, corpus.CorpusError, OSError, ValueError) as error:
            left.append({"scene_id": scene_id, "source_id": scene["source_id"],
                         "reason": str(error)})  # fmt: skip
    out = derived.root / derived.folder
    try:
        document = derived.checked()
    except corpus.CorpusError as error:
        shutil.rmtree(out, ignore_errors=True)  # new and empty before: nothing half written
        return {"ok": False, "problems": [f"manifesto derivado inválido: {error}"]}, UNUSABLE
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    (out / "manifest.json").write_text(text, encoding="utf-8")
    report = {
        "ok": True,
        "search_id": inputs["document"]["search_id"],
        "recipes_id": inputs["recipes"].recipes_id,
        "prepared": prepared,
        "left_out": left,
        "pairs": [p for r in prepared for p in r["pairs"]],
        "downloaded": [] if inputs["downloads"] is None else inputs["downloads"].done,
        "files": ["manifest.json", "prepared.json", "referencias/", "gabaritos/"],
    }
    (out / "prepared.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    failed = [e for e in left if e["source_id"] in inputs["recipes"].recipes]
    return report, PARTIAL if failed else OK
