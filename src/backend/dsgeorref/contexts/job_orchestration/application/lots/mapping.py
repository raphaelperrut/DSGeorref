"""The photos of a lot on the ground, while it runs and after it (EPIC-032, ADR-083).

Who may read the lot sees its map. Everything comes from what the scripts leave in the lot's
output folder; nothing about it is kept in the database.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .ports import LotAuthorizer, LotUnitOfWork, Record, Server


class Backdrop(Protocol):
    def look(self, output: Path, outlines: Sequence[Any], mosaic: Path) -> Record: ...


Area = Callable[[Path], list[float] | None]
Photos = Callable[[Path, float], tuple[list[Record], list[str]]]
Picture = Callable[[Path, str], Path | None]
Search = Callable[[Path, list[str]], Record | None]


@dataclass(frozen=True)
class LotMaps:
    uow: LotUnitOfWork
    access: LotAuthorizer
    server: Callable[[], Server]
    photos: Photos
    area: Area
    backdrop: Backdrop
    picture: Picture
    search: Search

    def _lot(self, credential: Any, lot_id: UUID) -> Record:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        return lot

    def look(self, credential: Any, lot_id: UUID) -> Record:
        lot = self._lot(credential, lot_id)
        if not lot["output_path"]:  # it still waits for its turn
            return {
                "photos": [],
                "without_place": [],
                "image": None,
                "coming": False,
                "area": None,
            }
        output = Path(lot["output_path"])
        photos, left = self.photos(output, lot["gsd_m"])
        mosaic = Path(self.server().paths["mosaic"])
        behind = self.backdrop.look(output, [p["outline"] for p in photos], mosaic)
        return {"photos": photos, "without_place": left, "area": self.area(output), **behind}

    def searched(self, credential: Any, lot_id: UUID) -> Record | None:
        """The sheets the search has seen, or None when it has not begun."""
        lot = self._lot(credential, lot_id)
        if not lot["output_path"]:
            return None
        return self.search(Path(lot["output_path"]), lot["region_sheets"])

    def image(self, credential: Any, lot_id: UUID, source: str) -> Path:
        lot = self._lot(credential, lot_id)
        found = self.picture(Path(lot["output_path"]), source) if lot["output_path"] else None
        if found is None:
            raise LotError("lot_not_found")
        return found
