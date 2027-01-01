"""`dsgeorref ops lot-references POSITIONS --decade N --profile FILE --catalogues FILE --policy
FILE --acquisition-policy FILE --out DIR [--photo-km K] [--months FIRST LAST] [--parallel N]
[--tries N]` (EPIC-101, ADR-075): the first reference scenes of a lot nobody gave scenes for.

From where the photos fall (`lot-location` or `photo-positions`), the scenes that cover them
are searched on the catalogue, chosen and downloaded: what the operator used to do by hand
before the cascade. Under --out: `pedido.json` and `busca/` (as `ops reference-search` writes
them), `aquisicao.json` (the ledger, ADR-069) and `cenas/SCENE/` with the files.

Nobody is there to answer, so only what the acquisition policy gets by itself is downloaded
(mode `automatic`): free, authorised, of known size, within its limits. --months keeps the
scenes of those months: even with the cloud of each scene told (ADR-075 D19), the CBERS-4A is
better searched in the dry season. A download that fails is tried again; a scene that cannot be
had is left out, never the lot. Called again, it keeps the choice and what is already there.
One that another lot downloaded comes from the store (EPIC-061), and the ledger says `provided`.
Exit 0 every scene here and every photo under one; 3 something is missing (`references` lists
what there is, maybe nothing); 1 unusable input.
"""

import json
import math
import shutil
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import command as scenes
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.downloading import (
    SceneDownloads,
)
from dsgeorref_geo.contexts.reference_discovery.domain.acquisition import AcquisitionError

from . import acquiring as acq
from .alternative_manifest import file_digest
from .lot_manifest import slug
from .scene_request import lot_slug

OK, SOME, UNUSABLE = 0, 3, 1
KM_PER_DEGREE = 111.32


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _request(positions: Mapping[str, Any], options: Mapping[str, Any]) -> dict[str, Any]:
    """Each photo as a square of --photo-km around its position."""
    if not positions["photos"]:
        raise ValueError("nenhuma foto com posição")
    half = float(options.get("photo_km") or 16.0) / 2 / KM_PER_DEGREE
    photos = []
    for photo in positions["photos"]:
        x, y = float(photo["longitude"]), float(photo["latitude"])
        wide = half / math.cos(math.radians(y))
        bounds = [round(v, 6) for v in (x - wide, y - half, x + wide, y + half)]
        photos.append({"photo_id": slug(photo["name"]), "area": {"kind": "bbox", "bounds": bounds},
                       "uncertainty_m": 0.0, "exclude_sources": []})  # fmt: skip
    decade = int(options["decade"])
    return {"schema_version": "1.0.0", "lot_id": lot_slug(str(options.get("lot_id") or "lote")),
            "epoch": [decade, decade + 9], "photos": photos}  # fmt: skip


def _searched(out: Path, request: dict[str, Any], options: Mapping[str, Any]) -> dict[str, Any]:
    """The search: the one already here when it answers the same request with some scene."""
    asked, folder = out / "pedido.json", out / "busca"
    done = folder / scenes.FILES[0]
    if asked.is_file() and done.is_file() and _read(asked) == request:
        document: dict[str, Any] = _read(done)
        if document["chosen"]:
            return document
    if folder.exists():
        shutil.rmtree(folder)
    _write(asked, request)
    wanted = {k: options[k] for k in ("profile", "catalogues", "policy", "months")}
    report, code = scenes.reference_search_file(asked, {**wanted, "out": str(folder)})
    if code == UNUSABLE:
        raise ValueError("; ".join(report["problems"]))
    found: dict[str, Any] = _read(done)
    return found | {"problems": [p for s in report["sources"].values() for p in s["problems"]]}


def _rows(document: Mapping[str, Any], out: Path) -> list[dict[str, Any]]:
    by_id = {s["scene_id"]: s for s in document["scenes"]}
    rows = []
    for scene in (by_id[k] for k in document["chosen"]):
        name = str(scene["url"]).rsplit("/", 1)[1]
        here = (out / "cenas" / scene["scene_id"] / name).is_file()
        rows.append({"scene_id": scene["scene_id"], "source_id": scene["source_id"],
                     "role": "chosen", "action": "have" if here else "download",
                     "availability": scene["availability"], "bytes": scene["size_bytes"],
                     "files": [{"name": name, "url": scene["url"]}], "scene": scene})  # fmt: skip
    return rows


def _clean(out: Path, problems: Mapping[str, str]) -> None:
    """The remains of downloads that were closed, or that went on at another address. Those of
    a scene that did not come stay: the next run goes on from its pieces."""
    for left in (out / "cenas").glob("*/.quarentena/.p*"):
        if left.name.startswith((".parte-", ".pedacos-")) and left.parts[-3] not in problems:
            with suppress(OSError):  # one still open is not removed
                left.unlink()


def _fetched(row: dict[str, Any], out: Path, options: Mapping[str, Any]) -> str | None:
    """Downloads the scene of a row; why not, when it could not."""
    if row["action"] == "have":
        return None
    if row["acquisition"]["action"] != "automatic":
        return f"a política não baixa sozinha: {row['acquisition']['reason']}"
    problem = None
    for _ in range(int(options.get("tries") or 3)):
        try:
            here = SceneDownloads(
                Path(options["catalogues"]), _read(Path(options["profile"])),
                Path(options["policy"]), out / "cenas" / row["scene_id"], {},
            )  # fmt: skip
            here.fetch(row["scene"], [row["files"][0]["name"]])
            row["kept"] = bool(here.reused)  # another lot had downloaded it (EPIC-061)
        except (OSError, ValueError) as error:
            problem = f"{type(error).__name__}: {error}"
        else:
            return None
    return problem


def _ledger(
    out: Path, request: Mapping[str, Any], document: Mapping[str, Any],
    policy_sha: str, rows: list[dict[str, Any]], problems: Mapping[str, str],
) -> None:  # fmt: skip
    head = acq.plan_head(request, document, policy_sha, rows)
    ledger = acq.plan_ledger(head, rows, None, "download")
    for row in rows:
        if row["scene_id"] in problems:
            continue
        path = out / "cenas" / row["scene_id"] / row["files"][0]["name"]
        if row["action"] == "have" or row.get("kept"):
            ledger.add(row, "provided", {"sha256": file_digest(path)})
        else:
            evidence = {"sha256": file_digest(path), "availability": row["availability"]}
            ledger.add(row, "downloaded", evidence | {"automatic": True})
    ledger.write(out)


def references_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: decade, profile, catalogues, policy, acquisition_policy, out, lot_id,
    photo_km, months, parallel, tries."""
    out = Path(options["out"])
    try:
        policy, policy_sha = acq.read_policy(Path(options["acquisition_policy"]))
        request = _request(_read(path), options)
        document = _searched(out, request, options)
        rows = _rows(document, out)
        acq.decide_rows(rows, policy)
        with ThreadPoolExecutor(int(options.get("parallel") or 3)) as pool:
            answers = list(pool.map(lambda r: _fetched(r, out, options), rows))
        problems = {r["scene_id"]: a for r, a in zip(rows, answers, strict=True) if a}
        _clean(out, problems)
        _ledger(out, request, document, policy_sha, rows, problems)
    except (OSError, ValueError, KeyError, TypeError, AcquisitionError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    got = [r for r in rows if r["scene_id"] not in problems]
    here = {r["scene_id"] for r in got}
    bare = [p["photo_id"] for p in document["photos"] if not here & set(p["covered_by"])]
    report = {
        "ok": bool(got) and not problems and not bare,
        "references": [str(out / "cenas" / r["scene_id"] / r["files"][0]["name"]) for r in got],
        "scenes": [{"scene_id": r["scene_id"], "datetime": r["scene"]["datetime"],
                    "bytes": r["bytes"]} for r in got],
        "problems": [f"{k}: {v}" for k, v in problems.items()] + list(document.get("problems", [])),
        "photos_without_scene": bare,
    }  # fmt: skip
    return report, OK if report["ok"] else SOME
