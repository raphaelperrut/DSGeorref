"""`dsgeorref ops reference-plan BUSCA --request FILE --recipes FILE --catalogues FILE
--out DIR --acquisition-policy FILE [--by NOME] [--scenes DIR] [--speed-mb-s N]` (EPIC-059
Lote 6e, ADR-068 D18, the Owner's decision of 17/12/2026): before downloading, what a round
of the search needs and how long it takes.

- By source, the scenes to have: the chosen ones and those that may complete a photo they do
  not cover whole (the mosaic, D20: `possible`), each with its files (the recipe's bands),
  size (the catalogue's, the other bands estimated as the same), date, Landsat path and row,
  URL, and whether it is already in `--scenes` (`have`), can be downloaded here (`download`)
  or needs the operator's account at the provider (`account`, with the portal).
- The scenes the search ranked best but could not choose because the provider asks for an
  account (as the Landsat MSS at the USGS): at most `LOCKED` per source, `account`, with
  `indice-<fonte>.json`, the local index to save as `dsgeorref-scenes.json` beside the
  downloaded files so that the next search finds them in that folder (`--folder`).
- A source without a catalogue to list from (`none`, as the SPOT World Heritage): at least
  the areas of the photos still waiting for it, with the epoch and resolution that serve.
- The time: the bytes to download at `--speed-mb-s` (default 0.4, measured on the INPE in the
  AST-10 runs), per source and in all, apart for the scenes surely needed (chosen, behind an
  account) and those the mosaic may need (`possible`: downloaded one at a time, only while a
  photo is not covered whole; the Owner's run of 18/12/2026 was shown both as missing).
Writes `plano.json`, `plano.gpkg` (EPSG:4326; layers `areas`, the photos still to cover, and
`cenas`, the scenes, coloured by what to do) and `baixar-<fonte>.txt`, the URLs.

The acquisition policy (EPIC-060 Lote 2, ADR-069, acquiring.py) decides each scene shown:
`have` (a file here or the operator's folder, D7), `automatic` (free, authorised, of known
size, within the policy's limits, D4), `needs_consent`, `operator` (behind an account), or
`blocked` (paid or ambiguous, in every mode, D5) and `not_acquired` (mode `none`). The preview
is bound to the policy by `preview_sha256`; `aquisicao.json` starts the round's ledger.
Asked (D18, with a terminal, only when a scene needs consent): 1) download now, written as the
operator's consent (`consentimento.json`: by `--by` or asked, when, the preview's and the
policy's SHA-256 and the scenes); 2) the operator has (or will download) the scenes into a
folder. The answer, `decision` (`download` or `folder`) and `scenes`, goes into the report for
the AST-10 script to follow. Without a terminal, no consent: `folder` (D4, never silent);
only the scenes the policy downloads by itself go `download` unasked.
Exit 0 nothing missing or decided to download; 3 something left to the operator; 1 unusable.
"""

import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import Layer, write_geopackage
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import SceneError
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import (
    Recipes,
    parse_recipes,
    sibling,
)

from . import acquiring as acq
from . import alternative_mosaic as am
from .checking import load

OK, LEFT, UNUSABLE = 0, 3, 1
SPEED_MB_S = 0.4
LOCKED = 3
Ask = Callable[[str, str | None], str]
LANDSAT = re.compile(r"^L[A-Z]\d{2}_[A-Z0-9]{4}_(\d{3})(\d{3})_")
PORTALS = {  # where the operator gets a source's scenes with an account
    "landsat-mss": "USGS EarthExplorer, conjunto Landsat 1-5 MSS C2 L1 (com login)",
    "gls1975": "USGS EarthExplorer, conjunto Global Land Survey 1975 (com login)",
    "spot-pan": "SPOT World Heritage do CNES (REGARDS/GEODES), nível 1A (com conta)",
    "spot-xs": "SPOT World Heritage do CNES (REGARDS/GEODES), nível 1A, modo XS (com conta)",
}
COLOURS = {"have": "#2e9e44", "download": "#1f77b4", "account": "#f28e2b"}
SCENE_FIELDS = (
    *(("source_id", str), ("scene_id", str), ("date", str), ("path_row", str)),
    *(("role", str), ("action", str), ("mb", float), ("url", str)),
)
AREA_FIELDS = (("photo_id", str), ("sources", str), ("epoch", str), ("note", str))


def _files(scene: Mapping[str, Any], recipes: Recipes) -> list[str]:
    """The scene's files by name. A local path may be a Windows one (`E:\\SPOT\\x.TIF`, as the
    operator's folder index gives it): its name is the same on any machine, so the preview and
    its SHA-256 are too (EPIC-060 Lote 3)."""
    own = re.split(r"[\\/]", urlparse(str(scene["url"])).path)[-1]
    recipe = recipes.recipes[scene["source_id"]]
    return list(dict.fromkeys(sibling(own, band) for band in recipe.bands))


def _row(scene: Mapping[str, Any], role: str, recipes: Recipes, have: Path | None) -> Any:
    names = _files(scene, recipes)
    size = scene.get("size_bytes")
    local = urlparse(str(scene["url"])).scheme not in ("http", "https")
    present = local or (have is not None and all((have / n).is_file() for n in names))
    if present:
        action = "have"
    else:
        action = "download" if scene["availability"] == "available" else "account"
    found = LANDSAT.match(scene["scene_id"])
    folder = str(scene["url"]).rsplit("/", 1)[0]
    return {
        "source_id": scene["source_id"], "scene_id": scene["scene_id"],
        "date": str(scene["datetime"])[:10],
        "path_row": f"{found.group(1)}/{found.group(2)}" if found else "",
        "role": role, "action": action, "availability": scene["availability"],
        "files": [{"name": n, "url": None if local else f"{folder}/{n}"} for n in names],
        "bytes": None if size is None else int(size) * len(names),
        "footprint": scene["footprint"],
    }  # fmt: skip


def _scenes(document: Mapping[str, Any], request: Mapping[str, Any], recipes: Recipes,
            have: Path | None) -> list[dict[str, Any]]:  # fmt: skip
    """The chosen scenes and those that may complete them (D20), of sources with a recipe."""
    by_id = {s["scene_id"]: s for s in document["scenes"]}
    areas = {p["photo_id"]: p["area"]["bounds"] for p in request["photos"]
             if p["area"]["kind"] == "bbox"}  # fmt: skip
    rows: dict[str, dict[str, Any]] = {}
    for scene_id in document["chosen"]:
        scene = by_id[scene_id]
        if scene["source_id"] not in recipes.recipes:
            continue
        rows[scene_id] = _row(scene, "chosen", recipes, have)
        covered = [areas[p["photo_id"]] for p in document["photos"]
                   if scene_id in p["covered_by"] and p["photo_id"] in areas]  # fmt: skip
        for extra in am.candidates(scene, document["scenes"], covered, 100.0):
            if extra["scene_id"] not in rows:
                rows[extra["scene_id"]] = _row(extra, "possible", recipes, have)
    return list(rows.values())


def _locked(document: Mapping[str, Any], recipes: Recipes, have: Path | None) -> Any:
    """The best ranked scenes left for want of an account, by source (at most LOCKED)."""
    by_id = {s["scene_id"]: s for s in document["scenes"]}
    ranked = sorted((r for step in document["steps"] for r in step["ranked"]
                     if r.get("reason") == "requires_authorization"),
                    key=lambda r: (-r["score"], r["scene_id"]))  # fmt: skip
    rows: dict[str, dict[str, Any]] = {}
    count: dict[str, int] = {}
    for entry in ranked:
        scene = by_id.get(entry["scene_id"])
        if scene is None or scene["source_id"] not in recipes.recipes:
            continue
        source = scene["source_id"]
        if entry["scene_id"] in rows or count.get(source, 0) >= LOCKED:
            continue
        count[source] = count.get(source, 0) + 1
        rows[entry["scene_id"]] = _row(scene, "account", recipes, have)
    return list(rows.values())


def _indexes(rows: list[dict[str, Any]], out: Path) -> None:
    """For each source left to the operator's account, the local index of its scenes."""
    for source in sorted({r["source_id"] for r in rows if r["role"] == "account"}):
        scenes = [{"scene_id": r["scene_id"], "file": r["files"][0]["name"],
                   "datetime": r["date"], "cloud": None}
                  for r in rows if r["source_id"] == source and r["role"] == "account"]  # fmt: skip
        index = {"schema_version": "1.0.0", "source_id": source, "scenes": scenes}
        (out / f"indice-{source}.json").write_text(
            json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )


def _waiting(document: Mapping[str, Any], request: Mapping[str, Any],
             listless: Mapping[str, str]) -> list[dict[str, Any]]:  # fmt: skip
    """The photos still to cover, with the sources without a catalogue that may serve them."""
    status = {p["photo_id"]: p["status"] for p in document["photos"]}
    rows = []
    for photo in request["photos"]:
        if photo["area"]["kind"] != "bbox" or status.get(photo["photo_id"]) == "covered":
            continue
        sources = sorted(s for s in listless if s not in photo["exclude_sources"])
        if sources:
            rows.append({"photo_id": photo["photo_id"], "bounds": photo["area"]["bounds"],
                         "sources": sources, "epoch": request["epoch"],
                         "note": "sem catálogo: buscar pela área"})  # fmt: skip
    return rows


def _listless(catalogues: Mapping[str, Any], profile: Mapping[str, Any]) -> dict[str, str]:
    """Sources of the profile's steps without a catalogue to list from, with the reason."""
    stepped = {s for step in profile["steps"] for s in step["sources"]}
    return {c["source_id"]: c.get("reason", "") for c in catalogues["sources"]
            if c["kind"] == "none" and c["source_id"] in stepped}  # fmt: skip


def _summary(rows: list[dict[str, Any]], speed: float) -> dict[str, Any]:
    """The scenes surely needed (chosen, behind an account) and those that may be (the
    mosaic's, downloaded one by one and only while a photo is not covered whole)."""
    by: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = by.setdefault(row["source_id"], {"have": 0, "download": 0, "account": 0,
                                                 "bytes": 0, "possible_bytes": 0,
                                                 "unknown_size": 0})  # fmt: skip
        entry[row["action"]] += 1
        if row["action"] == "have":
            continue
        if row["bytes"] is None:
            entry["unknown_size"] += 1
        else:
            entry["possible_bytes" if row["role"] == "possible" else "bytes"] += row["bytes"]
    per_minute = speed * 1e6 * 60
    for entry in by.values():
        entry["minutes"] = round(entry["bytes"] / per_minute, 1)
        entry["possible_minutes"] = round(entry["possible_bytes"] / per_minute, 1)
    sure = sum(e["bytes"] for e in by.values())
    maybe = sum(e["possible_bytes"] for e in by.values())
    return {"by_source": by, "bytes": sure, "minutes": round(sure / per_minute, 1),
            "possible_bytes": maybe, "possible_minutes": round(maybe / per_minute, 1),
            "speed_mb_s": speed}  # fmt: skip


def _lists(out: Path, rows: list[dict[str, Any]]) -> None:
    for source in sorted({r["source_id"] for r in rows}):
        lines = [f["url"] if r["action"] == "download" else f"# {r['action']}: {f['url']}"
                 for r in rows if r["source_id"] == source and r["action"] != "have"
                 for f in r["files"]]  # fmt: skip
        if lines:
            (out / f"baixar-{source}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _scene_feature(row: Mapping[str, Any]) -> Any:
    keys = ("source_id", "scene_id", "date", "path_row", "role", "action")
    size = -1.0 if row["bytes"] is None else round(row["bytes"] / 1e6, 1)
    values = {k: row[k] for k in keys} | {"mb": size, "url": row["files"][0]["url"] or ""}
    return tuple((float(x), float(y)) for x, y in row["footprint"]), values


def _write(out: Path, report: Mapping[str, Any], rows: list[dict[str, Any]],
           waiting: list[dict[str, Any]]) -> None:  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    (out / "plano.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                    encoding="utf-8")  # fmt: skip
    _lists(out, rows)
    areas = []
    for w in waiting:
        west, south, east, north = w["bounds"]
        ring = ((west, south), (east, south), (east, north), (west, north), (west, south))
        values = {"photo_id": w["photo_id"], "sources": ", ".join(w["sources"]),
                  "epoch": "-".join(str(y) for y in w["epoch"]), "note": w["note"]}  # fmt: skip
        areas.append((ring, values))
    write_geopackage(out / "plano.gpkg", 4326, [
        Layer("areas", "POLYGON", AREA_FIELDS, tuple(areas)),
        Layer("cenas", "POLYGON", SCENE_FIELDS, tuple(_scene_feature(r) for r in rows),
              ("action", COLOURS)),
    ])  # fmt: skip


def _question(summary: Mapping[str, Any], sure: list[Any], maybe: list[Any]) -> str:
    must = any(r["action"] == "account" for r in sure)
    unknown = sum(r["bytes"] is None for r in sure)
    size = "tamanho desconhecido"
    if unknown < len(sure):
        size = (f"{summary['bytes'] / 1e6:.0f} MB, cerca de {summary['minutes']:.0f} min a "
                f"{summary['speed_mb_s']} MB/s")  # fmt: skip
    if 0 < unknown < len(sure):
        size += f" (mais {unknown} de tamanho desconhecido)"
    question = (f"Faltam {len(sure)} cenas, {size}"
                f"{' (algumas exigem login no provedor)' if must else ''}")  # fmt: skip
    if maybe:
        question += (f"; e até {len(maybe)} para completar o mosaico, "
                     f"{summary['possible_bytes'] / 1e6:.0f} MB, cerca de "
                     f"{summary['possible_minutes']:.0f} min, só se forem precisas")  # fmt: skip
    question += ". 1) baixar agora  2) já tenho ou vou baixar eu mesmo (plano.gpkg e baixar-*.txt)"
    return question


def _decide(summary: Mapping[str, Any], rows: list[dict[str, Any]], scenes: Path | None,
            ask: Ask) -> dict[str, Any]:  # fmt: skip
    """D18 under the policy (ADR-069 D4): asked only when a scene needs consent; the scenes
    the policy downloads by itself go unasked. `consent`: the scenes consented to."""
    folder = None if scenes is None else str(scenes)
    gets = [r for r in rows if r["acquisition"]["action"] in acq.GETS]
    needs = [r for r in gets if r["acquisition"]["action"] == "needs_consent"]
    if not needs:
        return {"decision": "download" if gets else "folder", "scenes": folder, "consent": []}
    sure = [r for r in needs if r["role"] != "possible"]
    question = _question(summary, sure, [r for r in needs if r["role"] == "possible"])
    answer = ask(question, "2").strip()  # never a silent consent (D4)
    if answer not in ("1", "2"):
        raise SceneError(f"resposta inválida: {answer} (1 ou 2)")
    if answer == "1":
        consent = [r["scene_id"] for r in needs]
        return {"decision": "download", "scenes": folder, "consent": consent}
    given = ask("Pasta das cenas", folder or "").strip() or None
    return {"decision": "folder", "scenes": given, "consent": []}


def _read(search: Path, options: Mapping[str, Any]) -> Any:
    document = load(search / "reference-search.json" if search.is_dir() else search, "busca")
    request = load(Path(options["request"]), "pedido")
    recipes = parse_recipes(load(Path(options["recipes"]), "receitas"))
    listless = _listless(load(Path(options["catalogues"]), "catálogos"),
                         load(Path(options["profile"]), "perfil da busca"))  # fmt: skip
    out = Path(options["out"])
    if out.exists() and any(out.iterdir()):
        raise SceneError(f"pasta de saída não vazia: {out}")
    speed = float(options.get("speed_mb_s") or SPEED_MB_S)
    if speed <= 0:
        raise SceneError("--speed-mb-s deve ser positivo")
    have = None if options.get("scenes") is None else Path(options["scenes"])
    if not options.get("acquisition_policy"):
        raise SceneError("falta --acquisition-policy (a política de aquisição, ADR-069)")
    policy = acq.read_policy(Path(options["acquisition_policy"]))
    return document, request, recipes, listless, out, speed, have, policy


def plan_file(search: Path, options: Mapping[str, Any], ask: Ask) -> tuple[dict[str, Any], int]:
    """`options`: request, recipes, catalogues, profile, out, scenes, speed_mb_s,
    acquisition_policy, by."""
    try:
        document, request, recipes, listless, out, speed, have, policy = _read(search, options)
        rows = _scenes(document, request, recipes, have)
        known = {r["scene_id"] for r in rows}
        rows += [r for r in _locked(document, recipes, have) if r["scene_id"] not in known]
        acq.decide_rows(rows, policy[0])
        waiting = _waiting(document, request, listless)
        summary = _summary(rows, speed)
        head = acq.plan_head(request, document, policy[1], rows)
        decision = _decide(summary, rows, have, ask)
        by = acq.who(options.get("by"), ask, bool(decision["consent"]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    accounts = {r["source_id"] for r in rows if r["action"] == "account"}
    report = {"ok": True, "search_id": document.get("search_id"),
              **{k: v for k, v in decision.items() if k != "consent"},
              "acquisition": acq.plan_note(policy[0], head, by),
              "summary": summary,
              "portals": {s: PORTALS.get(s, "") for s in sorted({*listless, *accounts})},
              "scenes_needed": [{k: v for k, v in r.items() if k != "footprint"} for r in rows],
              "areas_without_catalogue": waiting,
              "files": ["plano.json", "plano.gpkg", "baixar-<fonte>.txt",
                        "indice-<fonte>.json"]}  # fmt: skip
    _write(out, report, rows, waiting)
    _indexes(rows, out)
    report["acquisition"]["states"] = acq.close_plan(out, head, rows, decision, by)
    left = decision["decision"] == "folder" and any(r["action"] != "have" for r in rows)
    return report, LEFT if left or waiting else OK


def no_terminal(question: str, default: str | None) -> str:
    """Without a terminal, a question with a default takes it (download); one without stops."""
    if default is None:
        raise SceneError(f"falta responder: {question}")
    return default
