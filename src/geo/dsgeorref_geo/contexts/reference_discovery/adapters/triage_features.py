"""What a matcher says of each sheet, kept between searches (EPIC-112 Lote 3, ADR-074).

Brazil does not change from one lot to the next: half of the time of a search is the matcher
analysing the same sheets again. A matcher that can analyse one image alone (`Describer`)
gives here arrays that are stored once per sheet, in a folder of the operator's (`--features`),
and compared with any lot later. Only what ranks the sheets is kept, in half precision
(LoFTR: 5.4 MB a sheet, 16 GB for Brazil); a match found this way is good to one coarse cell,
and the next matcher of the profile, which sees only the best sheets, places it better.

The folder of a run is named by what the arrays depend on (the national raster, the pack, the
pixel and the margin), so another mosaic of Brazil never reads the wrong ones. A file is
written whole or not at all; one that cannot be read, or is of another sheet, is made again.
"""

import hashlib
import json
import os
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import numpy as np
from numpy.typing import NDArray

from .triage import Sheet

Arrays = Mapping[str, NDArray[Any]]
PREPARED = 1  # changes when triage_images.prepared does


@runtime_checkable
class Describer(Protocol):
    """A matcher that analyses one image alone and compares two analyses. Points in pixels,
    pixel 0 centred at 0.0."""

    def describe(self, image: Any, mask: Any) -> Arrays: ...

    def match_described(
        self, target: Arrays, reference: Arrays
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]: ...


class FeatureStore:
    def __init__(self, folder: Path, matcher_id: str, parts: Mapping[str, Any]) -> None:
        content = {"matcher_id": matcher_id, "prepared": PREPARED, **parts}
        text = json.dumps(content, sort_keys=True, ensure_ascii=False)
        key = hashlib.sha256(text.encode()).hexdigest()[:16]
        self.folder = folder / f"{matcher_id}-{key}"
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "conteudo.json").write_text(text + "\n", encoding="utf-8")
        self.made = 0

    def _read(self, path: Path, bounds: NDArray[np.float64]) -> Arrays | None:
        try:
            with np.load(path) as stored:
                found = {name: stored[name] for name in stored.files}
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            return None
        same = found.pop("bounds", np.zeros(0))
        return found if np.array_equal(same, bounds) else None

    def of(self, sheet: Sheet, make: Callable[[], Arrays]) -> Arrays:
        """The sheet's arrays, made and stored the first time."""
        path = self.folder / f"{sheet['fid']}.npz"
        bounds = np.asarray(sheet["bounds"], np.float64)
        if path.exists() and (found := self._read(path, bounds)) is not None:
            return found
        arrays, part = make(), path.with_suffix(".parte")
        with part.open("wb") as file:
            np.savez(file, bounds=bounds, **dict(arrays))  # type: ignore[arg-type]
        os.replace(part, path)
        self.made += 1
        return arrays
