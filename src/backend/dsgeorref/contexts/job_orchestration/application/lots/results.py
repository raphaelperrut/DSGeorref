"""What a finished lot delivered, and its files (EPIC-034, ADR-085).

Who may read a lot sees its result and takes its files; all of them are in `collection.py`.
When the output folder is not there, the copy in the database answers (EPIC-037, ADR-089).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.formats import REFUSED
from dsgeorref.contexts.job_orchestration.domain.lots import review
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .keeping import LotKeeper
from .ports import LotAuthorizer, LotUnitOfWork, Record

PICTURES = "mapa/fotos"
HEAT = "mapa-de-calor.html"
BESIDE = "fotos vizinhas do lote"  # the reference of a photo placed by the ones beside it
ORIGINALS = "originais"  # their folder in what is downloaded


class Delivery(Protocol):
    def folder(self, output: str | None) -> Path | None: ...
    def standing(self, output: str | None, *, whole: bool = True) -> str | None: ...
    def photos(self, output: str | None) -> list[Record] | None: ...
    def files(self, output: str | None) -> list[tuple[str, int]] | None: ...
    def originals(self, output: str | None, came_from: str) -> dict[str, Path]: ...


def reviewed(photos: list[Record], decided: Mapping[str, Record]) -> list[Record]:
    """The photos as people left them, before the output folder follows. One that the photos
    beside it placed is to be looked at again when one of those was refused."""
    state = {review.APPROVED: "ready", review.REFUSED: "refused"}
    refused = {p["name"]: p["ground"] for p in photos if p["name"] in decided
               and decided[p["name"]]["decision"] == review.REFUSED and p["ground"]}  # fmt: skip
    placed = {p["name"]: p["ground"] for p in photos if p["reference"] == BESIDE and p["ground"]
              and p["name"] not in refused}  # fmt: skip
    leaning = review.leaning(refused, placed)
    return [
        photo
        | {
            "state": state[row["decision"]] if row and photo["file"] else photo["state"],
            "reason": "refused" if row and row["decision"] == review.REFUSED else photo["reason"],
            "review": row,
            "leans_on": leaning.get(photo["name"], []),
        }
        for photo in photos
        for row in (decided.get(photo["name"]),)
    ]


@dataclass(frozen=True)
class LotResults:
    uow: LotUnitOfWork
    access: LotAuthorizer
    delivery: Delivery
    names: Callable[[Sequence[UUID]], Mapping[UUID, str]]
    pictures: Callable[[Path, Path, bool], Path | None]
    keeper: LotKeeper
    packed: Callable[[Path, str], tuple[Record, list[tuple[str, Path | bytes]]]]
    marks: Callable[[Record], Mapping[str, Record]]  # which result of each photo counts

    def _lot(self, credential: Any, lot_id: UUID) -> Record:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        return lot

    def photos(self, credential: Any, lot_id: UUID) -> Record | None:
        """None while the lot has not ended, or when its folder is gone and nothing was kept of
        it; no photo when this version of the system does not open what is in it."""
        lot = self._lot(credential, lot_id)
        if lot["state"] != "succeeded":
            return None
        kept = self.keeper.of([lot])[lot_id]
        opens = self.delivery.standing(lot["output_path"])
        found = [] if opens == REFUSED else self.delivery.photos(lot["output_path"])
        missing = opens is None or found is None
        if missing:
            opens, found = kept["format"], self.keeper.photos(lot_id)
        if opens is None or found is None:
            return None
        with self.uow() as store:
            decided = {row["photo"]: row for row in store.reviews(lot_id)}
        marks = self.marks(lot)
        told = [p | {"current": marks.get(p["name"])} for p in reviewed(found, decided)]
        where = None if missing else self.delivery.folder(lot["output_path"])
        heat = where is not None and (where / HEAT).is_file()
        return {"format": opens, "missing": missing, "heat_map": heat, "photos": told}

    def picture(self, credential: Any, lot_id: UUID, name: str, *, large: bool = False) -> Path:
        """A georeferenced photo, small, made when someone looks and kept with the lot."""
        lot = self._lot(credential, lot_id)
        where, found = self._there(lot)
        rows = self.delivery.photos(lot["output_path"]) or []
        file = next((row["file"] for row in rows if row["name"] == name and row["file"]), None)
        made = None
        if file in dict(found):
            kept = PICTURES + "/grandes" if large else PICTURES
            out = Path(lot["output_path"]) / kept / f"{name}.webp"
            made = self.pictures(where / file, out, large)
        if made is None:
            raise LotError("lot_not_found")
        return made

    def files(self, credential: Any, lot_id: UUID) -> Record:
        lot = self._lot(credential, lot_id)
        where, found = self._there(lot)
        came = self.delivery.originals(lot["output_path"], lot["photos_path"])
        return {
            "path": str(where),
            "files": found,
            "originals": {
                "path": lot["photos_path"],
                "files": [(f"{ORIGINALS}/{n}", p.stat().st_size) for n, p in came.items()],
            },
        }

    def _there(self, lot: Record) -> tuple[Path, list[tuple[str, int]]]:
        where = self.delivery.folder(lot["output_path"])
        found = self.delivery.files(lot["output_path"])
        if lot["state"] != "succeeded" or where is None or found is None:
            raise LotError("lot_not_found")
        return where, found

    def _all(self, lot: Record, originals: bool) -> dict[str, Path]:
        """Only what the lists above have: a name that is not in them opens nothing."""
        where, found = self._there(lot)
        paths = {name: where / name for name, _ in found}
        if originals:
            came = self.delivery.originals(lot["output_path"], lot["photos_path"])
            paths |= {f"{ORIGINALS}/{name}": path for name, path in came.items()}
        return paths

    def file(self, credential: Any, lot_id: UUID, name: str) -> Path:
        path = self._all(self._lot(credential, lot_id), originals=True).get(name)
        if path is None:
            raise LotError("lot_not_found")
        return path

    def every_file(
        self, credential: Any, lot_id: UUID, *, originals: bool
    ) -> tuple[str, list[tuple[str, Path]]]:
        """What the lot is called, and its files to be sent together."""
        lot = self._lot(credential, lot_id)
        project = self.names([lot["project_id"]]).get(lot["project_id"], "")
        return f"{project} {lot['name']}".strip(), list(self._all(lot, originals).items())

    def reproduction(
        self, credential: Any, lot_id: UUID
    ) -> tuple[str, Record, list[tuple[str, Path | bytes]]]:
        """What the photos were made from, to do them again without any image (ADR-090 D4): the
        title, what is in it and what is left out, and its files. No file without photos."""
        lot = self._lot(credential, lot_id)
        self._there(lot)
        project = self.names([lot["project_id"]]).get(lot["project_id"], "")
        title = f"{project} {lot['name']}".strip()
        told, items = self.packed(Path(lot["output_path"]), title)
        return title, told, items
