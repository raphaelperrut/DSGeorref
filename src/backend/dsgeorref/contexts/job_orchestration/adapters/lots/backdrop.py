"""The satellite image behind the photos of a lot, made when someone looks (EPIC-032, ADR-083).

`ops lot-backdrop` draws it apart from the server, one at a time, from what the lot already
has: the national Landsat mosaic first, and its CBERS scenes when they arrive. The image is
kept in the lot's folder (`mapa/`) and drawn again only when a photo falls outside of it.
"""

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.lots.outline import Corners, around, holds

from .output import scenes

ROOT = Path(__file__).resolve().parents[7]
LOG = logging.getLogger(__name__)
FOLDER, LANDSAT, CBERS = "mapa", "landsat", "cbers"
MARGIN, LONGEST_PX, LIMIT_S = 0.25, 4096, 900
BESIDE, ONE = 0.05, "foto-"  # around a photo that is being reviewed, and its file
LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)  # the lot comes first


def command(bounds: Sequence[float], rasters: Sequence[Path], out: Path) -> list[str]:
    given = [x for raster in rasters for x in ("--raster", str(raster))]
    return [sys.executable, "-m", "dsgeorref", "ops", "lot-backdrop", "--bounds",
            *(f"{v:.6f}" for v in bounds), *given, "--out", str(out),
            "--longest-px", str(LONGEST_PX)]  # fmt: skip


def run(asked: list[str]) -> bool:
    # another program may have left its own projections in the environment (PostgreSQL does)
    foreign = ("DSGEOREF_", "PROJ_LIB", "PROJ_DATA", "GDAL_DATA")
    kept = {k: v for k, v in os.environ.items() if not k.upper().startswith(foreign)}
    try:
        done = subprocess.run(  # nosec B603
            asked, cwd=ROOT, env={**kept, "PYTHONUTF8": "1"}, capture_output=True,
            timeout=LIMIT_S, check=False, creationflags=LOW,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


class Backdrops:
    def __init__(self, make: Callable[[list[str]], bool] = run) -> None:
        self.make = make
        self._lock, self._one = threading.Lock(), threading.Lock()
        self._asked: dict[tuple[str, ...], bool] = {}  # being made, or False: it did not work

    def look(self, output: Path, outlines: Sequence[Corners], mosaic: Path) -> dict[str, Any]:
        """The best image there is now, and whether a better one is on the way."""
        photos, wanted = around(outlines, 0.0), around(outlines, MARGIN)
        if photos is None or wanted is None:
            return {"image": None, "coming": False}
        national = [mosaic] if mosaic.is_file() else []
        near = scenes(output)
        choices = [(CBERS, [*near, *national])] if near else []
        choices += [(LANDSAT, national)] if national else []
        coming, fallback = False, None
        for source, rasters in choices:
            image = drawn(output, source)
            if image is not None and holds(image["bounds"], photos):
                return {"image": image, "coming": coming}
            fallback = fallback or image
            coming = coming or self._ask(output, source, wanted, rasters)
        return {"image": fallback, "coming": coming}

    def near(self, output: Path, name: str, ground: Corners, mosaic: Path) -> dict[str, Any]:
        """The same images over one photo only, as sharp as they are, to compare the two."""
        source = f"{ONE}{name}"
        image, wanted = drawn(output, source), around([ground], BESIDE)
        if image is not None or wanted is None:
            return {"image": image, "coming": False}
        rasters = [*scenes(output), *([mosaic] if mosaic.is_file() else [])]
        coming = bool(rasters) and self._ask(output, source, wanted, rasters)
        return {"image": None, "coming": coming}

    def _ask(
        self, output: Path, source: str, bounds: Sequence[float], rasters: Sequence[Path]
    ) -> bool:
        asked = tuple(command(bounds, rasters, output / FOLDER / f"{source}.jpg"))
        with self._lock:
            if asked in self._asked:
                return self._asked[asked]
            self._asked[asked] = True
        threading.Thread(target=self._make, args=(asked,), daemon=True).start()
        return True

    def _make(self, asked: tuple[str, ...]) -> None:
        with self._one:
            made = self.make(list(asked))
        with self._lock:
            if made:
                del self._asked[asked]
            else:
                LOG.warning("o fundo do mapa não foi feito")
                self._asked[asked] = False


def picture(output: Path, source: str) -> Path | None:
    path = output / FOLDER / f"{source}.jpg"
    known = source in (LANDSAT, CBERS) or source.startswith(ONE)
    return path if known and path.is_file() else None


class OnePhoto:
    """What the review needs of the images: only the ones of a single photo."""

    def __init__(self, backdrops: Backdrops) -> None:
        self.near = backdrops.near

    def picture(self, output: Path, name: str) -> Path | None:
        return picture(output, f"{ONE}{name}")


def drawn(output: Path, source: str) -> dict[str, Any] | None:
    path = output / FOLDER / f"{source}.json"
    try:
        told = json.loads(path.read_text(encoding="utf-8"))
        changed = path.with_suffix(".jpg").stat().st_mtime_ns
        bounds, extent = ([float(v) for v in told[k]] for k in ("bounds", "extent"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {"source": source, "bounds": bounds, "extent": extent, "version": f"{changed:x}"}
