"""`dsgeorref ops reference-search REQUEST --profile FILE --catalogues FILE --policy FILE
--out DIR [--folder SOURCE=DIR ...] [--search-id ID] [--audit FILE]` (EPIC-059 Lote 2,
ADR-068, REQ-SRC-004).

Searches the reference scenes of a lot (`scene-search-request` 1.0.0) with the profile
(`source-search-profile` 1.0.0) on the catalogues (`scene-catalogues` 1.0.0; `--folder`
searches a source in a local folder, `local-scenes` 1.0.0, in place of its catalogue)
under the egress policy (EPIC-058: offline searches nothing). The result is searched again
from its recorded answers before it is written (the same scenes, ranking and choice) and
written to a new folder: `reference-search.json` (1.0.0), `reference-search.gpkg` and
`urls.txt` (view.py). Nothing is downloaded. Prints the stop, the photos by status, the
scenes chosen and what each source did.
Exit 0 every photo with an area covered; 3 some not covered (written); 1 unusable input
(nothing written).
"""

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain.scenes import (
    SceneError,
    parse_reference_search,
    parse_source_profile,
    result_document,
)
from ...domain.scenes.catalogues import LOCAL_INDEX, parse_catalogues, parse_local_scenes
from ...domain.sources import parse_policy, parse_stac_config
from ..sources.commands import extras
from .catalogue import CatalogueFetch
from .view import geopackage, urls

OK, PARTIAL, UNUSABLE = 0, 3, 1
FILES = ("reference-search.json", "reference-search.gpkg", "urls.txt")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _folders(given: list[str], sources: set[str]) -> dict[str, Any]:
    found = {}
    for entry in given:
        source_id, _, folder = entry.partition("=")
        if source_id not in sources or not folder:
            raise SceneError(f"--folder deve ser FONTE=PASTA, com uma fonte do perfil: {entry}")
        path = Path(folder)
        found[source_id] = (path, parse_local_scenes(_read(path / LOCAL_INDEX), source_id))
    return found


def _fetch(profile_raw: Any, options: dict[str, Any], quarantine: Path) -> CatalogueFetch:
    profile = parse_source_profile(profile_raw)
    catalogues_path = Path(options["catalogues"])
    catalogues = parse_catalogues(_read(catalogues_path), profile)
    configs = {
        source_id: parse_stac_config(_read(catalogues_path.parent / str(c.provider)))
        for source_id, c in catalogues.items()
        if c.kind == "stac"
    }
    folders = _folders(options.get("folders") or [], {s.source_id for s in profile.sources})
    policy = parse_policy(_read(Path(options["policy"])))
    return CatalogueFetch(catalogues, configs, folders, policy, quarantine, **extras(options))


def _summary(document: dict[str, Any], fetch: CatalogueFetch) -> dict[str, Any]:
    statuses: dict[str, int] = {}
    for photo in document["photos"]:
        statuses[photo["status"]] = statuses.get(photo["status"], 0) + 1
    by_id = {s["scene_id"]: s for s in document["scenes"]}
    return {
        "ok": True,
        "search_id": document["search_id"],
        "stop": document["stop"],
        "photos": statuses,
        "chosen": [
            {
                "scene_id": scene_id,
                "source_id": by_id[scene_id]["source_id"],
                "datetime": by_id[scene_id]["datetime"],
                "availability": by_id[scene_id]["availability"],
            }
            for scene_id in document["chosen"]
        ],
        "used": document["used"],
        "sources": {k: v.document() for k, v in sorted(fetch.notes.items())},
    }


def _in_season(fetch: CatalogueFetch, options: dict[str, Any]) -> Any:
    """Only the scenes of `months` (first, last, both in): the dry season, for a catalogue that
    does not say how cloudy its scenes are (EPIC-101). None: every month."""
    if not options.get("months"):
        return fetch
    first, last = (int(m) for m in options["months"])
    if not 1 <= first <= last <= 12:
        raise SceneError("--months: do primeiro ao último mês, de 1 a 12")
    return lambda *asked: [s for s in fetch(*asked) if first <= int(s.datetime[5:7]) <= last]


def _search(request_path: Path, options: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    request, profile = _read(request_path), _read(Path(options["profile"]))
    out = Path(options["out"])
    head = {
        "search_id": options.get("search_id") or out.name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with tempfile.TemporaryDirectory() as quarantine:
        fetch = _fetch(profile, options, Path(quarantine))
        document = result_document(head, request, profile, _in_season(fetch, options))
    parse_reference_search(document, request, profile)  # the same from what it recorded
    return {"document": document, "request": request}, fetch


def reference_search_file(
    request_path: Path, options: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: profile, catalogues, policy, out, folders, search_id, audit, months (and
    resolver, in tests)."""
    out = Path(options["out"])
    if out.exists() and any(out.iterdir()):
        return {"ok": False, "problems": [f"pasta de saída não vazia: {out}"]}, UNUSABLE
    try:
        found, fetch = _search(request_path, options)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    document = found["document"]
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    (out / FILES[0]).write_text(text, encoding="utf-8")
    geopackage(document, found["request"], out / FILES[1])
    (out / FILES[2]).write_text(urls(document), encoding="utf-8")
    report = _summary(document, fetch) | {"files": list(FILES)}
    covered = all(p["status"] in ("covered", "refused") for p in document["photos"])
    return report, OK if covered else PARTIAL
