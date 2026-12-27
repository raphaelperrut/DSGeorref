"""The queue of lots as people use it (EPIC-113 Lote 3, ADR-081).

Everybody signed in sees the queue; a lot of a project that is not theirs is only a place in
it. Who may change the project starts, stops and continues its lots; an administrator may stop
any. Nobody changes the order.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from dsgeorref.contexts.job_orchestration.domain.lots.estimate import RECENT, Now, Times, remaining
from dsgeorref.contexts.job_orchestration.domain.lots.model import (
    MIN_PHOTOS,
    WAITING,
    LotError,
    LotRequest,
    move,
)
from dsgeorref.contexts.job_orchestration.domain.lots.stages import SEARCH

from .checking import photos_of
from .ports import LotAuthorizer, LotStore, LotUnitOfWork, Record, Surroundings

CREATE, CANCEL, RESUME = (
    "post_projects_projectid_lots",
    "post_lots_lotid_cancel",
    "post_lots_lotid_resume",
)
CANCEL_ANY = "lot_queue:cancel"


@dataclass(frozen=True)
class Lots:
    uow: LotUnitOfWork
    access: LotAuthorizer
    around: Surroundings
    times: Mapping[bool, Times]  # the reference, with and without a graphics card

    def create(self, credential: Any, project: UUID, key: str, given: Mapping[str, Any]) -> Record:
        request = LotRequest.parse(given)
        actor = self.access.authorize(credential, "lot:create", project, mutation=True)
        payload = {**given, "project": str(project)}
        with self.uow() as store:
            earlier = store.replay(CREATE, actor, key, payload)
            if earlier is not None:
                return self._shown(store, _found(store, earlier))
        if project not in self.around.names([project]):  # deleted a moment ago
            raise LotError("project_not_found")
        photos = self.around.folder(credential, request.folder_entry)
        count, _size = photos_of(photos)
        if count < MIN_PHOTOS:
            raise LotError("few_photos")
        if self.around.inpe_email(actor) is None:
            raise LotError("inpe_email_missing")
        place = self.around.region(request.region) if request.region else None
        if place is not None and not place["sheets"]:
            raise LotError("region_unknown")
        with self.uow() as store:
            now = store.now()
            lot = store.insert(
                {
                    "id": uuid4(),
                    "project_id": project,
                    "name": request.name,
                    "photos_path": str(photos),
                    "photos": count,
                    "gsd_m": request.gsd_m,
                    "decade": request.decade,
                    "photo_type": request.photo_type,
                    "region": place["label"] if place else None,
                    "region_sheets": place["sheets"] if place else [],
                    "proceed": request.proceed,
                    "created_by": actor,
                    "created_at": now,
                    "updated_at": now,
                    "state": "queued",
                    "arrival": store.next_arrival(),
                    "revision": 1,
                }
            )
            store.remember(CREATE, actor, key, payload, lot["id"])
            return self._shown(store, lot)

    def of_project(self, credential: Any, project: UUID) -> list[Record]:
        self.access.authorize(credential, "lot:read", project, mutation=False)
        with self.uow() as store:
            return [self._shown(store, lot) for lot in store.of_project(project)]

    def get(self, credential: Any, lot_id: UUID) -> Record:
        with self.uow() as store:
            lot = self._seen(credential, store, lot_id)
            return self._shown(store, lot)

    def _seen(self, credential: Any, store: LotStore, lot_id: UUID) -> Record:
        self.access.authenticate(credential)
        lot = _found(store, lot_id)
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        return lot

    def queue(self, credential: Any) -> list[Record]:
        self.access.authorize(credential, "lot_queue:read", None, mutation=False)
        with self.uow() as store:
            waiting = store.waiting()
        projects = {lot["project_id"] for lot in waiting}
        mine = {p for p in projects if self.access.permitted(credential, p, ["lot:read"])}
        names, places = self.around.names(sorted(mine)), []
        for place, lot in enumerate(waiting):
            seen = lot["project_id"] in mine
            places.append(
                {
                    "state": lot["state"],
                    "position": place + (0 if waiting[0]["state"] == "running" else 1),
                    "photos": lot["photos"] if seen else None,
                    "lot": lot if seen else None,
                    "project_name": names.get(lot["project_id"]) if seen else None,
                }
            )
        return places

    def cancel(self, credential: Any, lot_id: UUID, key: str) -> Record:
        """At once when it waits; a running one stops within seconds and keeps its files."""
        self.access.authenticate(credential)
        with self.uow() as store:
            project = _found(store, lot_id)["project_id"]
        may = self.access.permitted(credential, project, ["lot:cancel", CANCEL_ANY])
        action = "lot:cancel" if "lot:cancel" in may or not may else CANCEL_ANY
        scope = project if action == "lot:cancel" else None
        actor = self.access.authorize(credential, action, scope, mutation=True)
        payload = {"lot": str(lot_id)}
        with self.uow() as store:
            lot = _found(store, lot_id, lock=True)
            if store.replay(CANCEL, actor, key, payload) is None:
                if lot["state"] == "running":
                    lot = store.update(lot, {"cancel_requested": True})
                else:
                    done = {"state": move(lot["state"], "cancelled"), "finished_at": store.now()}
                    lot = store.update(lot, done)
                store.remember(CANCEL, actor, key, payload, lot_id)
            return self._shown(store, lot)

    def resume(self, credential: Any, lot_id: UUID, key: str) -> Record:
        """At the end of the queue. The search and the downloads already done are kept."""
        self.access.authenticate(credential)
        with self.uow() as store:
            project = _found(store, lot_id)["project_id"]
        actor = self.access.authorize(credential, "lot:create", project, mutation=True)
        payload = {"lot": str(lot_id)}
        with self.uow() as store:
            lot = _found(store, lot_id, lock=True)
            if store.replay(RESUME, actor, key, payload) is None:
                again = {
                    "state": move(lot["state"], "queued"),
                    "arrival": store.next_arrival(),
                    "finished_at": None,
                    "failure_code": None,
                    "failure_text": None,
                    "cancel_requested": False,
                }
                lot = store.update(lot, again)
                store.remember(RESUME, actor, key, payload, lot_id)
            return self._shown(store, lot)

    def _shown(self, store: LotStore, lot: Record) -> Record:
        """The lot with its place in the queue and the time it still takes."""
        waiting = store.waiting() if lot["state"] in WAITING else []
        ahead = [w["id"] for w in waiting]
        place = ahead.index(lot["id"]) if lot["id"] in ahead else None
        if place is not None and waiting[0]["state"] != "running":
            place += 1
        left = None
        if lot["state"] == "running" and not lot["cancel_requested"]:
            start, near = self.times[bool(lot["progress"].get("gpu"))], bool(lot["region_sheets"])
            last = history(store.last_finished(RECENT), near=near)
            start = start.around_a_region() if near else start
            left = remaining(lot["photos"], now_of(lot, store.now()), last, start)
        return {**lot, "position": place if lot["state"] == "queued" else None, "remaining": left}


def _found(store: LotStore, lot_id: UUID, *, lock: bool = False) -> Record:
    lot = store.get(lot_id, lock=lock)
    if lot is None:
        raise LotError("lot_not_found")
    return lot


def now_of(lot: Record, now: datetime) -> Now:
    progress, stages = lot["progress"], lot["stages"]
    begun = datetime.fromisoformat(stages[-1]["startedAt"]) if stages else lot["started_at"]
    # the count of the best sheets begins again, and says nothing of the time of the whole search
    count = (
        (None, None) if progress.get("checking") else (progress.get("done"), progress.get("total"))
    )
    return Now(progress.get("stage"), max((now - begun).total_seconds(), 0.0), *count)


def history(
    finished: Sequence[Record], *, near: bool = False
) -> list[tuple[int, dict[str, float]]]:
    """Seconds of each stage of the last lots, the newest first. A stage that a lot found
    already done from an earlier try took no time and says nothing; a search of the whole
    country says nothing of one around a region (`near`), nor the other way."""
    found = []
    for lot in finished:
        times = {}
        for stage in lot["stages"]:
            if stage["stage"] == SEARCH and bool(lot["region_sheets"]) is not near:
                continue
            if stage.get("finishedAt") and not stage.get("again"):
                begun, ended = (
                    datetime.fromisoformat(stage[k]) for k in ("startedAt", "finishedAt")
                )
                times[stage["stage"]] = (ended - begun).total_seconds()
        found.append((lot["photos"], times))
    return found
