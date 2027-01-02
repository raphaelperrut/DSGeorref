"""Deleting a lot, and the lots of a project that is deleted (EPIC-113 Lote 6, ADR-084).

Only one that is stopped. It leaves every screen at once; its files stay on the disk unless the
person says otherwise, and the photographs are never touched. A folder in use is left as it is.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import WAITING, LotError

from .ports import LotAuthorizer, LotStore, LotUnitOfWork, Record


@dataclass(frozen=True)
class Removal:
    uow: LotUnitOfWork
    access: LotAuthorizer
    measure: Callable[[str | None], tuple[int, int] | None]  # what comes back, what stays
    remove: Callable[[Record, Sequence[str]], bool]

    def _project(self, credential: Any, lot_id: UUID) -> UUID:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        return UUID(str(lot["project_id"]))

    def files(self, credential: Any, lot_id: UUID) -> Record:
        """What deleting its files would give back, and where they are."""
        project = self._project(credential, lot_id)
        self.access.authorize(credential, "lot:delete", project, mutation=False)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        size = self.measure(lot["output_path"])
        if size is None:  # the folder was brought: the lot leaves the screens, and only that
            return {"path": None, "bytes": 0, "kept": 0}
        return {"path": lot["output_path"], "bytes": size[0], "kept": size[1]}

    def lot(self, credential: Any, lot_id: UUID, *, files: bool) -> bool:
        """True when nothing of what was to be deleted was left."""
        project = self._project(credential, lot_id)
        actor = self.access.authorize(credential, "lot:delete", project, mutation=True)
        with self.uow() as store:
            lot = store.get(lot_id, lock=True)
            if lot is None:
                raise LotError("lot_not_found")
            if lot["state"] in WAITING:
                raise LotError("lots_in_progress")
            photos = store.photo_folders()
            _leave(store, lot, actor)
        return not files or self.remove(lot, photos)

    def project(self, project: UUID, actor: UUID, files: bool) -> bool:
        """The caller has already asked BC-002 about the project itself."""
        with self.uow() as store:
            found = [store.get(lot["id"], lock=True) for lot in store.of_project(project)]
            lots = [lot for lot in found if lot is not None]
            if any(lot["state"] in WAITING for lot in lots):
                raise LotError("lots_in_progress")
            photos = store.photo_folders()
            for lot in lots:
                _leave(store, lot, actor)
        left = [lot for lot in lots if files and not self.remove(lot, photos)]
        return not left


def _leave(store: LotStore, lot: Record, actor: UUID) -> None:
    store.forget(lot["id"])
    store.update(lot, {"deleted_at": store.now(), "deleted_by": actor})
    store.drop_results(lot["id"])
