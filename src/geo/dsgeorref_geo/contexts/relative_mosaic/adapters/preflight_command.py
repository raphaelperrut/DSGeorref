"""`dsgeorref ops lot-preflight PHOTOS --profile FILE [--search DIR] [--analysis DIR]
[--scenes DIR] [--cascade DIR] [--positions FILE] [--store DIR] [--gsd-m M]
[--reserve-gb GB] [--out FILE]`
(EPIC-103 Lote 1, ADR-077 D1, REQ-RMQ-001): does the lot fit, before anything is made.

PHOTOS is the folder of the photos; only their headers are read. Each folder given is a stage
that will run and where it will write: none has to exist, and what is in it already is not
asked again. The folders may be on different disks; each disk is judged alone. With --positions
only the placed photos count, and the scenes are counted over them; without it, --gsd-m says
how much ground the photos cover. With --positions and --store (EPIC-061), a photo over a scene
that is kept there does not ask for another, in the likely estimate only. --reserve-gb is what
must stay free on each disk.

Writes `lot-preflight` 1.0.0 to --out, if given. It only admits or refuses: it changes nothing
of how the lot is processed. Exit 0 it fits, or fits by the likely estimate (`tight`); 3 it does
not fit; 1 unusable input.
"""

import json
import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import rasterio

from ..domain.budget import (
    GB,
    Need,
    disk_verdict,
    ground_km2,
    memory_verdict,
    need,
    parse_budget_profile,
    peaks,
    scenes_for,
    scenes_over,
    worst,
)
from ..domain.profile import MosaicError
from .building import sha256_of, write_json

OK, SHORT, UNUSABLE = 0, 3, 1
PREFLIGHT_VERSION = "1.0.0"
PLACES = ("search", "analysis", "scenes", "cascade")


def _windows_memory() -> tuple[int, int]:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong)
            for name in ("total", "available", "a", "b", "c", "d", "e")
        ]  # fmt: skip

    status = Status()
    status.length = ctypes.sizeof(Status)
    library: Any = getattr(ctypes, "windll").kernel32  # noqa: B009 - only there on Windows
    if not library.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("o Windows não disse quanta memória tem")
    return int(status.total), int(status.available)


def memory() -> tuple[int, int]:
    """The memory of the computer and what of it is free now, in bytes."""
    if sys.platform == "win32":
        return _windows_memory()
    lines = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
    found = {k: int(v.split()[0]) * 1024 for k, _, v in (line.partition(":") for line in lines)}
    return found["MemTotal"], found.get("MemAvailable", found["MemFree"])


def _standing(folder: Path) -> Path:
    """The folder itself or the nearest one above it that exists."""
    folder = folder.absolute()
    for here in (folder, *folder.parents):
        if here.is_dir():
            return here
    raise MosaicError(f"disco não encontrado: {folder}")


def _size(folder: Path) -> int:
    return sum(
        os.stat(Path(root) / name).st_size for root, _, names in os.walk(folder) for name in names
    )


def _photos(folder: Path, names: set[str] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """The size of each photo, from its header, and the ones that do not open."""
    rows, unread = [], []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".tif", ".tiff"):
            continue
        if names is not None and path.stem not in names:
            continue
        try:
            with rasterio.open(path) as src:
                row = {"width": src.width, "height": src.height, "bands": src.count}
        except rasterio.errors.RasterioIOError:
            unread.append(path.name)
            continue
        rows.append(row)
    if not rows:
        raise MosaicError(f"nenhuma foto .tif legível em {folder}")
    return rows, unread


def _placed(path: str | None) -> dict[str, tuple[float, float]] | None:
    if not path:
        return None
    rows = json.loads(Path(path).read_text(encoding="utf-8-sig"))["photos"]
    return {str(r["name"]): (float(r["longitude"]), float(r["latitude"])) for r in rows}


def _scenes(
    rows: list[dict[str, Any]], placed: Mapping[str, tuple[float, float]] | None,
    options: Mapping[str, Any], side_km: float,
) -> int:  # fmt: skip
    if not options.get("scenes"):
        return 0
    if placed:
        return scenes_over(placed.values(), side_km)
    if not options.get("gsd_m"):
        raise MosaicError("--scenes precisa de --positions ou de --gsd-m")
    ground = ground_km2([(r["width"], r["height"]) for r in rows], float(options["gsd_m"]))
    return scenes_for(ground, side_km)


def _kept(
    placed: Mapping[str, tuple[float, float]] | None, options: Mapping[str, Any], side_km: float
) -> int:
    """How many scenes fewer the photos ask for, with the ones already kept (`grounds`)."""
    boxes = options.get("grounds") or []
    if not placed or not boxes or not options.get("scenes"):
        return 0
    left = [(x, y) for x, y in placed.values()
            if not any(w <= x <= e and s <= y <= n for w, s, e, n in boxes)]  # fmt: skip
    return max(0, scenes_over(placed.values(), side_km) - scenes_over(left, side_km))


def _have(row: Mapping[str, Any], place: Path) -> int:
    """The bytes of an item already there; below 0 when what says it is finished is there."""
    if row.get("done") and (place / row["done"]).is_file():
        return -1
    folder = place / row["folder"]
    return _size(folder) if folder.is_dir() else 0


def _needs(
    profile: Mapping[str, Any], places: Mapping[str, Path], units: Mapping[str, float], kept: int
) -> tuple[list[Need], dict[str, Path]]:
    """What each item still asks for, and a folder that stands on each disk."""
    needs: list[Need] = []
    volumes: dict[str, Path] = {}
    for row in profile["items"]:
        if row["place"] not in places:
            continue
        place = places[row["place"]]
        standing = _standing(place)
        volume = str(os.stat(standing).st_dev)
        volumes.setdefault(volume, standing)
        spared = kept if row["per"] == "scene" else 0
        needs.append(need(row, units, volume, _have(row, place), spared))
    return needs, volumes


def _disks(needs: list[Need], volumes: Mapping[str, Path], reserve: int) -> list[dict[str, Any]]:
    rows = []
    for volume, peak in peaks(needs).items():
        free = shutil.disk_usage(volumes[volume]).free
        verdict, short = disk_verdict(peak, free, reserve)
        where = volumes[volume]
        rows.append({
            "disk": where.anchor if sys.platform == "win32" else str(where),
            "free_bytes": free, "reserve_bytes": reserve, **peak,
            "verdict": verdict, "missing_bytes": short,
            "items": [
                {"id": n.item, "likely_bytes": n.likely, "high_bytes": n.high,
                 "have_bytes": n.have, "stays": n.stays}
                for n in needs if n.volume == volume
            ],
        })  # fmt: skip
    return rows


def _memory(profile: Mapping[str, Any], places: Mapping[str, Path]) -> dict[str, Any]:
    total, available = memory()
    steps = [
        {
            "step": s["step"],
            "likely_bytes": int(s["bytes"][0]),
            "high_bytes": int(s["bytes"][1]),
            "verdict": memory_verdict(s, total, available),
        }
        for s in profile["memory"]
        if s["place"] in places
    ]
    return {"total_bytes": total, "available_bytes": available, "steps": steps,
            "verdict": worst(s["verdict"] for s in steps)}  # fmt: skip


def _made(photos: Path, options: Mapping[str, Any]) -> dict[str, Any]:
    raw = Path(options["profile"])
    profile = parse_budget_profile(json.loads(raw.read_text(encoding="utf-8")))
    places = {name: Path(options[name]) for name in PLACES if options.get(name)}
    if not places:
        raise MosaicError("diga ao menos uma etapa: --search, --analysis, --scenes ou --cascade")
    given = options.get("reserve_gb")
    reserve = float(profile["reserve_gb"] if given is None else given)
    if not 0 <= reserve <= 10_000:
        raise MosaicError("--reserve-gb entre 0 e 10000")
    placed = _placed(options.get("positions"))
    rows, unread = _photos(photos, None if placed is None else set(placed))
    pixels = [r["width"] * r["height"] for r in rows]
    units = {
        "pixel": sum(pixels),
        "sample": sum(p * r["bands"] for p, r in zip(pixels, rows, strict=True)),
        "photo": len(rows),
        "scene": _scenes(rows, placed, options, float(profile["scene_km"])),
        "lot": 1,
    }
    kept = _kept(placed, options, float(profile["scene_km"]))
    needs, volumes = _needs(profile, places, units, kept)
    disks, told = _disks(needs, volumes, int(reserve * GB)), _memory(profile, places)
    return {
        "schema_version": PREFLIGHT_VERSION,
        "role": "admission",
        "profile": {"profile_id": profile["profile_id"], "sha256": sha256_of(raw)},
        "photos": len(rows), "unreadable": unread, "units": units,
        "disks": disks, "memory": told,
        "verdict": worst([*(d["verdict"] for d in disks), told["verdict"]]),
    }  # fmt: skip


def preflight_file(photos: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, search, analysis, scenes, cascade, positions, gsd_m, reserve_gb, out,
    and grounds, the boxes of the scenes already kept."""
    try:
        made = _made(photos, options)
        if options.get("out"):
            write_json(Path(options["out"]), made)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    ok = made["verdict"] != "does_not_fit"
    return {"ok": ok, **made}, OK if ok else SHORT
