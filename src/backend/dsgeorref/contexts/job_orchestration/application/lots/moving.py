"""The output folder of a finished lot that a person moved (EPIC-037, ADR-089 D7).

They say where it is now. It is only taken when it is the folder of this very lot, with every
file it delivered, each with its SHA-256. Nothing in it is changed.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .checking import address_of
from .keeping import LotKeeper
from .ports import LotAuthorizer, LotUnitOfWork, Record, Surroundings

MOVE = "post_lots_lotid_folder"


class MovedDelivery(Protocol):
    def folder(self, output: str | None) -> Path | None: ...
    def moved(self, chosen: Path, lot_id: UUID) -> Path:
        """The folder of the lot, whole; or a refusal that says why not."""
        ...


@dataclass(frozen=True)
class LotMoves:
    uow: LotUnitOfWork
    access: LotAuthorizer
    around: Surroundings
    delivery: MovedDelivery
    keeper: LotKeeper

    def _missing(self, lot: Record | None) -> Record:
        if lot is None:
            raise LotError("lot_not_found")
        if lot["state"] != "succeeded" or self.delivery.folder(lot["output_path"]) is not None:
            raise LotError("transition_not_allowed")
        return lot

    def move(self, credential: Any, lot_id: UUID, key: str, given: Mapping[str, Any]) -> Path:
        """`given`: address, as it is written, or folder_entry, chosen in the list."""
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        actor = self.access.authorize(credential, "lot:create", lot["project_id"], mutation=True)
        payload = {"lot": str(lot_id), **{k: given.get(k) for k in ("address", "folder_entry")}}
        with self.uow() as store:
            if store.replay(MOVE, actor, key, payload) is not None:
                return Path(lot["output_path"])
        self._missing(lot)
        address, entry = address_of(given)
        if address:
            entry = self.around.entry(credential, address)
        if not entry:
            raise LotError("invalid_input", "folderPath")
        # the files are read here, out of any transaction: a large lot takes a while
        output = self.delivery.moved(self.around.folder(credential, entry), lot_id)
        with self.uow() as store:
            now = self._missing(store.get(lot_id, lock=True))
            store.update(now, {"output_path": str(output)})
            store.remember(MOVE, actor, key, payload, lot_id)
        self.keeper.lot(lot_id)
        return output
