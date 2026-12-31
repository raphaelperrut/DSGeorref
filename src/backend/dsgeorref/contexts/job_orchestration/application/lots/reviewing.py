"""The review of the photos the verifier left for a person (EPIC-035, EPIC-064, ADR-086).

Whoever may change the project decides, one photo at a time, and every decision is kept with who
made it and when. The output folder follows: it is made again, by the script that made it, with
the refused photos out of the georeferenced ones. No file is deleted and no verdict is changed.
A lot made by a later version of the system is only looked at (EPIC-105, ADR-088 D2).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.formats import READABLE, REFUSED
from dsgeorref.contexts.job_orchestration.domain.lots import review
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .ports import LotAuthorizer, LotStore, LotUnitOfWork, Record, Server

DECIDE = "post_lots_lotid_review"
AHEAD = 4  # photos whose satellite image is made before the person gets to them


class ReviewedDelivery(Protocol):
    def standing(self, output: str | None, *, whole: bool = True) -> str | None: ...
    def facts(self, output: str | None) -> dict[str, Mapping[str, Any]] | None: ...
    def verdict(self, output: str | None, name: str) -> Any: ...


class Images(Protocol):
    def near(self, output: Path, name: str, ground: Any, mosaic: Path) -> Record: ...
    def picture(self, output: Path, name: str) -> Path | None: ...


class Folder(Protocol):
    """The output folder, made again apart from the request."""

    def state(self, lot: Record, last: int | None) -> str:
        """`ready`, `updating` or `outdated`; asks for it to be made again when it is not."""
        ...

    def follow(self, lot: Record, decisions: Mapping[str, Record]) -> None: ...


def latest(store: LotStore, lot_id: UUID) -> dict[str, Record]:
    """The last decision on each photo."""
    return {row["photo"]: row for row in store.reviews(lot_id)}


def corners(ground: Sequence[float]) -> list[list[float]]:
    west, south, east, north = ground
    return [[west, south], [east, south], [east, north], [west, north]]


def last_of(decisions: Mapping[str, Record]) -> int | None:
    return max((d["number"] for d in decisions.values()), default=None)


@dataclass(frozen=True)
class LotReviews:
    uow: LotUnitOfWork
    access: LotAuthorizer
    delivery: ReviewedDelivery
    folder: Folder
    images: Images
    server: Callable[[], Server]
    person: Callable[[UUID], str]
    neighbours_m: float  # from which a photo disagrees with the ones beside it

    def _lot(self, store: LotStore, lot_id: UUID, *, lock: bool = False) -> Record:
        lot = store.get(lot_id, lock=lock)
        if lot is None:
            raise LotError("lot_not_found")
        return lot

    def queue(self, credential: Any, lot_id: UUID) -> Record:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot, decisions = self._lot(store, lot_id), latest(store, lot_id)
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        rows = []
        for name, known in self._facts(lot).items():
            verdict = self.delivery.verdict(lot["output_path"], name)
            if review.reviewable(verdict):
                why = review.doubts(verdict, known.get("neighbours_m"), self.neighbours_m)
                rows.append({"name": name, **why, "neighbours_m": known.get("neighbours_m"),
                             "review": decisions.get(name)})  # fmt: skip
        photos = review.queue(rows)
        self._ahead(lot, [row["name"] for row in photos if row["review"] is None][:AHEAD])
        opens = self.delivery.standing(lot["output_path"]) == READABLE
        folder = self.folder.state(lot, last_of(decisions)) if opens else "ready"
        return {"photos": photos, "folder": folder}

    def _ahead(self, lot: Record, names: list[str]) -> None:
        """Each image takes a while: the next ones are asked for while a person looks at one."""
        facts, mosaic = self._facts(lot), Path(self.server().paths["mosaic"])
        for name in names:
            if ground := facts[name].get("ground"):
                self.images.near(Path(lot["output_path"]), name, corners(ground), mosaic)

    def _facts(self, lot: Record) -> dict[str, Mapping[str, Any]]:
        output = lot["output_path"] if lot["state"] == "succeeded" else None
        found = self.delivery.facts(output)
        if found is None or self.delivery.standing(output) == REFUSED:
            raise LotError("lot_not_found")
        return found

    def _photo(self, credential: Any, lot_id: UUID, name: str) -> tuple[Path, list[float]]:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = self._lot(store, lot_id)
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        ground = self._facts(lot).get(name, {}).get("ground")
        if ground is None:
            raise LotError("lot_not_found")
        return Path(lot["output_path"]), ground

    def ground(self, credential: Any, lot_id: UUID, name: str) -> Record:
        """The satellite image under one photo, and whether it is still being made."""
        output, ground = self._photo(credential, lot_id, name)
        mosaic = Path(self.server().paths["mosaic"])
        return self.images.near(output, name, corners(ground), mosaic)

    def ground_image(self, credential: Any, lot_id: UUID, name: str) -> Path:
        output, _ = self._photo(credential, lot_id, name)
        found = self.images.picture(output, name)
        if found is None:
            raise LotError("lot_not_found")
        return found

    def decide(self, credential: Any, lot_id: UUID, key: str, given: Mapping[str, Any]) -> Record:
        """`given`: photo, decision and `seen`, the last one on it the person had seen."""
        self.access.authenticate(credential)
        with self.uow() as store:
            project = self._lot(store, lot_id)["project_id"]
        actor = self.access.authorize(credential, "lot:review", project, mutation=True)
        name = str(given["photo"])
        payload = {"lot": str(lot_id), **{k: given[k] for k in ("photo", "decision", "seen")}}
        with self.uow() as store:
            lot = self._lot(store, lot_id, lock=True)
            if store.replay(DECIDE, actor, key, payload) is None:
                if name not in self._facts(lot):
                    raise LotError("not_reviewable")
                if self.delivery.standing(lot["output_path"]) != READABLE:
                    raise LotError("format_newer")
                before = latest(store, lot_id).get(name)
                verdict = self.delivery.verdict(lot["output_path"], name)
                last = None if before is None else int(before["number"])
                decision = review.allowed(given["decision"], verdict, given["seen"], last)
                store.review(
                    {"lot_id": lot_id, "photo": name, "decision": decision, "decided_by": actor,
                     "reviewer": self.person(actor), "verdict_sha256": verdict["sha256"]}
                )  # fmt: skip
                store.remember(DECIDE, actor, key, payload, lot_id)
            decisions = latest(store, lot_id)
        self.folder.follow(lot, decisions)
        return decisions[name]
