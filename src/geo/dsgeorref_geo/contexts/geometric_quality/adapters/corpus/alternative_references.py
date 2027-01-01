"""`dsgeorref ops reference-prepare BUSCA --request FILE --profile FILE --manifest FILE
--recipes FILE --out DIR [--root DIR] [--scenes DIR] [--download --catalogues FILE --policy FILE
--plan DIR --acquisition-policy FILE [--audit FILE]]` (EPIC-059 Lote 3, ADR-068 D7, D9;
download, Lote 5a; under the acquisition policy, EPIC-060 Lote 2, ADR-069).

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
- `--download` takes only what the round's plan (`reference-plan`, `--plan`) shows and the
  acquisition policy allows: by itself (`automatic`), or with the operator's consent to that
  very preview (`consentimento.json`); a paid or ambiguous scene never (acquiring.py). With
  `--plan`, the round's ledger goes on in `aquisicao.json`: downloaded, or provided by the
  operator's folder, then used.
- Every scene is compared with the CBERS-4A and corrected only when needed (Lote 6d, D21,
  alternative_bridge.py), unless `--no-bridge`.
- A photo the scene does not cover whole is completed by more scenes of its source, joined on
  the scene's grid (Lote 6d, D20, alternative_mosaic.py; the pieces in `pecas/`); a photo
  still covered below the search profile's minimum gets no pair.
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
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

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
from . import alternative_mosaic as am
from .acquiring import permits_for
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
        lacking = [p for p in paths if not p.is_file()]
        refusal = inputs["permits"].refusal(scene["scene_id"]) if lacking else None
        if refusal:
            raise SceneError(refusal)
        inputs["downloads"].fetch(scene, list(dict.fromkeys(p.name for p in paths)))
    if inputs["permits"] is not None:
        inputs["permits"].files[scene["scene_id"]] = paths[0]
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
    """The photo's positive pairs against the lot's reference (never a derived one)."""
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


def _made(
    scene: Mapping[str, Any], area: Any, inputs: Mapping[str, Any], derived: Derived, path: Path
) -> Any:
    """(Prepared, Bridge | None), written to `path`: compared with the CBERS-4A (D11) and
    corrected only when needed (D21), or as it is (--no-bridge)."""
    position = scene_position(scene["paths"][0])
    bridged = None
    if inputs["bridge"] is not None:
        cbers = _cbers(inputs["covered"], derived)
        out = derived.root / derived.folder
        bridged, made = bridge_scene({**scene, "position": position}, area, cbers,
                                     inputs["bridge"], out, path)  # fmt: skip
        if not bridged.used:
            raise SceneError(f"{bridged.correction} (registro em pontes/{scene['asset']}.json)")
        if made is not None:
            return made, bridged
    elif position.kind == "gcps":
        raise SceneError("cena sem grade (só pontos de controle): precisa da ponte")
    return prepare(list(scene["paths"]), scene["recipe"], area, path), bridged


def _bridge_note(bridged: Any, name: str) -> dict[str, Any] | None:
    if bridged is None:
        return None
    return {"verdict": bridged.verdict, "shift_m": bridged.shift_m, "applied": bridged.applied,
            "correction": bridged.correction, "record": f"pontes/{name}.json"}  # fmt: skip


def _complete(
    scene: Mapping[str, Any], made: Any, inputs: Mapping[str, Any], derived: Derived, path: Path
) -> tuple[Any, dict[str, float], list[dict[str, Any]]]:
    """D20: (what stands, coverage by photo, the scenes tried to complete it)."""
    areas, box = inputs["covered"], inputs["box"]
    coverage = {p["id"]: am.coverage(path, p["area"]["bounds"]) for p in areas}
    lacking = [p["area"]["bounds"] for p in areas if coverage[p["id"]] < am.FULL]
    if not lacking:
        return made, coverage, []
    cloud = inputs["max_cloud"].get(scene["source_id"], 100.0)
    tried: list[dict[str, Any]] = []
    pieces = [path.parent.parent / "pecas" / path.name]
    pieces[0].parent.mkdir(parents=True, exist_ok=True)
    path.replace(pieces[0])
    for extra in am.candidates(scene, inputs["document"]["scenes"], lacking, cloud):
        name = asset_id(extra["scene_id"])
        piece = pieces[0].parent / f"{name}.tif"
        try:
            more = {**extra, "paths": _files(extra, inputs), "recipe": scene["recipe"],
                    "asset": name}  # fmt: skip
            _, bridged = _made(more, box, inputs, derived, piece)
        except (SceneError, OSError, ValueError) as error:
            tried.append({"scene_id": extra["scene_id"], "used": False, "reason": str(error)})
            continue
        pieces.append(piece)
        tried.append({"scene_id": extra["scene_id"], "used": True,
                      "bridge": _bridge_note(bridged, name)})  # fmt: skip
        made = am.mosaic(pieces, box, path)
        coverage = {p["id"]: am.coverage(path, p["area"]["bounds"]) for p in areas}
        if all(v >= am.FULL for v in coverage.values()):
            break
    if len(pieces) == 1:
        pieces[0].replace(path)
    return made, coverage, tried


def _covered(scene: Mapping[str, Any], inputs: Mapping[str, Any]) -> Any:
    """(the photos the scene covers, the areas of those still without a reference of its
    source, that source's paired photos)."""
    photos = [p for p in inputs["photos"] if scene["scene_id"] in p["covered_by"]]
    done = inputs["paired"].setdefault(scene["source_id"], set())
    areas = [inputs["areas"][p["photo_id"]] for p in photos
             if p["photo_id"] in inputs["areas"] and p["photo_id"] not in done]  # fmt: skip
    if not areas:
        raise SceneError("nenhuma foto com área coberta pela cena")
    return photos, areas, done


def _one(scene: Mapping[str, Any], inputs: Mapping[str, Any], derived: Derived) -> dict[str, Any]:
    """Prepares one chosen scene, completed by more of its source when it does not cover a
    photo whole (D20), and adds its pairs (raises SceneError to leave it out)."""
    recipes: Recipes = inputs["recipes"]
    photos, areas, done = _covered(scene, inputs)
    inputs = {**inputs, "covered": areas, "box": _box(areas, recipes.margin_m)}
    name = asset_id(scene["scene_id"])
    path = f"{derived.folder}/referencias/{name}.tif"
    own = {**scene, "paths": _files(scene, inputs), "asset": name,
           "recipe": recipes.recipes[scene["source_id"]]}  # fmt: skip
    made, bridged = _made(own, inputs["box"], inputs, derived, derived.root / path)
    made, coverage, tried = _complete(own, made, inputs, derived, derived.root / path)
    kept = [p for p in areas if coverage[p["id"]] >= inputs["min_coverage"]]
    if not kept:
        (derived.root / path).unlink(missing_ok=True)
        worst = ", ".join(f"{k} {v:.0%}" for k, v in coverage.items())
        raise SceneError(f"cobertura válida abaixo de {inputs['min_coverage']:.0%}: {worst}")
    ref = Reference(name, scene["source_id"], path, file_digest(derived.root / path),
                    (derived.root / path).stat().st_size, made.crs, made.gsd_m,
                    str(scene["datetime"])[:10], made.bounds)  # fmt: skip
    derived.add_source(ref.source_id, own["recipe"].source)
    derived.add_reference(ref)
    pairs = [derived.add_pair(pair, ref) for p in kept
             for pair in _pairs(inputs["original"], p["id"])]  # fmt: skip
    done.update(p["id"] for p in kept)
    return {
        "scene_id": scene["scene_id"], "source_id": ref.source_id, "asset_id": name,
        "crs": made.crs, "gsd_m": made.gsd_m, "valid_fraction": round(made.valid_fraction, 4),
        "photos": [p["photo_id"] for p in photos],
        "coverage": {k: round(v, 4) for k, v in coverage.items()},
        "left": [p["id"] for p in areas if p not in kept],
        "pairs": pairs, "bridge": _bridge_note(bridged, name), "mosaic": tried,
    }  # fmt: skip


def _already(scene: Mapping[str, Any], inputs: Mapping[str, Any]) -> bool:
    """Every photo the scene covers already has a reference of its source (D20: a photo is
    paired once per source; the scene may be a piece of that reference)."""
    done = inputs["paired"].get(scene["source_id"], set())
    covered = [p["photo_id"] for p in inputs["photos"] if scene["scene_id"] in p["covered_by"]]
    return bool(covered) and all(c in done for c in covered)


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
    permits = permits_for(options)  # --download never without the round's plan (ADR-069)
    recipes = parse_recipes(load(Path(options["recipes"]), "receitas"))
    search_profile = parse_source_profile(load(Path(options["profile"]), "perfil da busca"))
    inputs = {
        "document": document,
        "downloads": downloads,
        "permits": permits,
        "bridge": None if options.get("no_bridge") else _bridge_settings(options, recipes),
        "min_coverage": search_profile.min_coverage,
        "max_cloud": am.max_cloud(search_profile),
        "photos": document["photos"],
        "areas": areas,
        "recipes": recipes,
        "scenes": scenes,
        "original": manifest_doc,
        "paired": {},  # source -> photos with a reference of it: a photo is paired once
    }
    folder = out.relative_to(root.resolve()).as_posix()
    return inputs, Derived(manifest_doc, root.resolve(), folder)


def _each(scene: Mapping[str, Any], inputs: Mapping[str, Any], derived: Derived,
          into: tuple[list[Any], list[Any], list[Any]]) -> None:  # fmt: skip
    """One chosen scene: prepared, left out with the reason, or already covered (D20)."""
    prepared, left, joined = into
    where = {"scene_id": scene["scene_id"], "source_id": scene["source_id"]}
    if reason := _skip(scene, inputs["recipes"]):
        left.append(where | {"reason": reason})
        return
    if _already(scene, inputs):
        joined.append(scene["scene_id"])  # its photos have this source's reference (mosaic)
        return
    try:
        prepared.append(_one(scene, inputs, derived))
    except (SceneError, corpus.CorpusError, OSError, ValueError) as error:
        left.append(where | {"reason": str(error)})
    except (KeyError, TypeError) as error:  # one scene never stops the lot
        left.append(where | {"reason": f"erro interno ({type(error).__name__}: {error})"})


def prepare_file(search: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: request, profile, manifest, recipes, out, root, scenes, env; download,
    catalogues, policy, audit (and resolver, in tests)."""
    try:
        inputs, derived = _inputs(search, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    by_id = {s["scene_id"]: s for s in inputs["document"]["scenes"]}
    prepared: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    joined: list[str] = []
    for scene_id in inputs["document"]["chosen"]:
        _each(by_id[scene_id], inputs, derived, (prepared, left, joined))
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
        "already_covered": joined,
        "pairs": [p for r in prepared for p in r["pairs"]],
        "downloaded": [] if inputs["downloads"] is None else inputs["downloads"].done,
        "reused": [] if inputs["downloads"] is None else inputs["downloads"].reused,
        "acquisition": None,
        "files": [
            "manifest.json",
            "prepared.json",
            "referencias/",
            "gabaritos/",
            "pontes/",
            "pecas/",
        ],
    }
    if inputs["permits"] is not None:  # the ledger goes on (ADR-069 D2)
        report["acquisition"] = inputs["permits"].report(out, prepared, report)
    (out / "prepared.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    failed = [e for e in left if e["source_id"] in inputs["recipes"].recipes]
    return report, PARTIAL if failed else OK
