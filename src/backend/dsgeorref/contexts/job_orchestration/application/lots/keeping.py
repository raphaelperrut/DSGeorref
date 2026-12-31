"""What a finished lot delivered, kept in the database (EPIC-037, ADR-089).

The output folder is the origin. While it is there, it is what counts: when it changes, the copy
is made again. When it was moved or deleted, the copy still says how many photos there were, where
they are and how good each one is. No image is kept, and nothing of the folder is changed.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.formats import REFUSED
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .ports import LotUnitOfWork, Record

LOG = logging.getLogger(__name__)
Places = Callable[[Path, float], tuple[list[Record], list[str]]]


class KeptDelivery(Protocol):
    def fingerprint(self, output: str | None) -> str | None: ...
    def standing(self, output: str | None, *, whole: bool = True) -> str | None: ...
    def photos(self, output: str | None) -> list[Record] | None: ...
    def summary(self, output: str | None) -> Record | None: ...


@dataclass(frozen=True)
class LotKeeper:
    uow: LotUnitOfWork
    delivery: KeptDelivery
    places: Places

    def of(self, lots: Sequence[Record]) -> dict[UUID, Record]:
        """By lot: `missing`, whether its folder is not there; `format`, whether what it has opens
        here; and `found`, what it delivered, from the copy when the folder is missing."""
        with self.uow() as store:
            kept = store.results([lot["id"] for lot in lots])
        return {lot["id"]: self._one(lot, kept.get(lot["id"])) for lot in lots}

    def _one(self, lot: Record, kept: Record | None) -> Record:
        now = self.delivery.fingerprint(lot["output_path"])
        if now is not None and (kept is None or kept["fingerprint"] != now):
            opens = self.delivery.standing(lot["output_path"], whole=False)
            if opens == REFUSED:
                return {"missing": False, "format": REFUSED, "found": None}
            if opens is not None:
                kept = self._try(lot, now, opens) or kept
        if kept is None:
            return {"missing": now is None, "format": None, "found": None}
        found = {k: kept[k] for k in ("georeferenced", "others", "sheets", "inom", "outline")}
        return {"missing": now is None, "format": kept["format"], "found": found}

    def _try(self, lot: Record, fingerprint: str, opens: str) -> Record | None:
        """Nobody is kept from seeing a lot because it could not be copied."""
        try:
            return self._keep(lot, fingerprint, opens)
        except (LotError, OSError, KeyError, IndexError, TypeError, ValueError):
            LOG.warning("o resultado de um lote não foi guardado", exc_info=True)
            return None

    def _keep(self, lot: Record, fingerprint: str, opens: str) -> Record | None:
        """None when it could not be read whole: it changed in the middle, and the next look
        finds it."""
        output = str(lot["output_path"])
        photos, summary = self.delivery.photos(output), self.delivery.summary(output)
        if photos is None or summary is None:
            return None
        shown, left = self.places(Path(output), lot["gsd_m"])
        shapes: dict[str, Any] = {p["name"]: p for p in shown}
        result = {**summary, "fingerprint": fingerprint, "format": opens}
        with self.uow() as store:
            if store.get(lot["id"], lock=True) is None:
                return None
            if not shapes:  # only the files of the search are gone: where each one is stays
                before = store.kept_photos(lot["id"])
                shapes = {p["facts"]["name"]: p["shape"] for p in before if p["shape"]}
                left = (store.results([lot["id"]]).get(lot["id"]) or {}).get("without_place", [])
            rows = [{"facts": p, "shape": shapes.get(p["name"])} for p in photos]
            kept: Record = store.keep(lot["id"], result | {"without_place": left}, rows)
        return kept

    def photos(self, lot_id: UUID) -> list[Record]:
        """Of the copy: each photo as the folder told it."""
        with self.uow() as store:
            return [row["facts"] for row in store.kept_photos(lot_id)]

    def ground(self, lot_id: UUID) -> tuple[list[Record], list[str]]:
        """Of the copy: the outline of each photo, and the ones without a place."""
        with self.uow() as store:
            kept = store.results([lot_id]).get(lot_id)
            rows = store.kept_photos(lot_id)
        found = sorted((r["shape"] for r in rows if r["shape"]), key=lambda p: str(p["name"]))
        return found, list(kept["without_place"]) if kept else []

    def lot(self, lot_id: UUID) -> None:
        """Copies one lot now, when it ends and when its folder follows a review."""
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is not None and lot["state"] == "succeeded":
            self.of([lot])

    def every(self) -> None:
        """The lots that ended before there was a copy, or while the server was off."""
        try:
            with self.uow() as store:
                lots = store.finished()
        except LotError:
            LOG.warning("os resultados dos lotes ficam para a próxima vez")
            return
        for lot in lots:
            try:
                self.of([lot])
            except (LotError, OSError):  # its disk or the database is off: on to the next
                LOG.warning("o resultado de um lote não foi guardado", exc_info=True)
