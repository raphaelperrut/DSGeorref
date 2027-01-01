"""The results of the same photograph in the lots of a project (EPIC-070, ADR-092).

Nothing is copied, moved nor deleted: a lot keeps all of its photos, and this only says which of
the results counts, why, and how they came to be. Who may read the lot sees it; who may review it
chooses another.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots import current
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .keeping import LotKeeper
from .ports import LotAuthorizer, LotUnitOfWork, Record

CHOOSE = "post_lots_lotid_photo_choice"


def _result(row: Record, missing: bool) -> current.Result:
    return current.Result(
        lot_id=row["lot_id"],
        photo=row["photo"],
        standing=current.standing(row["state"], row["decision"]),
        error_m=row["facts"]["error_m"],
        ended_at=row["finished_at"],
        missing=missing,
    )


def _key(choice: Record | None) -> tuple[UUID, str] | None:
    return (choice["lot_id"], choice["photo"]) if choice and choice["chosen"] else None


def _history(made: Iterable[Record], decided: Iterable[Record], chosen: Iterable[Record],
             names: Mapping[UUID, str]) -> list[Record]:  # fmt: skip
    blank = {"by": None, "state": None, "error_m": None, "file_sha256": None}
    found = [
        *({**blank, "kind": "processed", "state": r["state"], "error_m": r["facts"]["error_m"],
           "file_sha256": r["file_sha256"], "row": r} for r in made),
        *({**blank, "kind": r["decision"], "by": r["reviewer"], "row": r} for r in decided),
        *({**blank, "kind": "chosen" if r["chosen"] else "released", "by": r["person"], "row": r}
          for r in chosen if r["lot_id"] in names),
    ]  # fmt: skip
    told = [
        {**event, "at": row["at"], "lot_id": row["lot_id"], "photo": row["photo"],
         "lot_name": names[row["lot_id"]]}
        for event in found for row in (event.pop("row"),)
    ]  # fmt: skip
    return sorted(told, key=lambda e: e["at"])


@dataclass(frozen=True)
class PhotoComparison:
    uow: LotUnitOfWork
    access: LotAuthorizer
    keeper: LotKeeper
    person: Callable[[UUID], str]
    same_within_m: float

    def _missing(self, rows: Sequence[Record]) -> dict[UUID, bool]:
        """Which folders are gone. Only the lots that share a photograph are looked at."""
        wanted = {row["lot_id"] for row in rows}
        with self.uow() as store:
            lots = [lot for i in wanted if (lot := store.get(i)) is not None]
        return {i: bool(known["missing"]) for i, known in self.keeper.of(lots).items()}

    def marks(self, lot: Record) -> dict[str, Record]:
        """By photo of the lot, which result counts; only of the ones that another has too."""
        with self.uow() as store:
            rows = store.sharing(lot["project_id"], lot["id"])
            choices = {c["photograph_sha256"]: c for c in store.choices(lot["project_id"])}
        if not rows:
            return {}
        missing, found = self._missing(rows), {}
        for sha256, same in groupby(rows, key=lambda r: r["photograph_sha256"]):
            group = list(same)
            results = [_result(r, missing.get(r["lot_id"], True)) for r in group]
            picked, why = current.best(results, _key(choices.get(sha256)), self.same_within_m)
            names = {r["lot_id"]: r["lot_name"] for r in group}
            told = {"why": why, "total": len(group),
                    "lot_id": picked and picked.lot_id, "photo": picked and picked.photo,
                    "lot_name": names[picked.lot_id] if picked else None}  # fmt: skip
            for one in results:
                if one.lot_id == lot["id"]:
                    found[one.photo] = told | {"is_current": one is picked}
        return found

    def _lot(self, credential: Any, lot_id: UUID) -> Record:
        self.access.authenticate(credential)
        with self.uow() as store:
            lot = store.get(lot_id)
        if lot is None:
            raise LotError("lot_not_found")
        return lot

    def photo(self, credential: Any, lot_id: UUID, name: str) -> Record:
        lot = self._lot(credential, lot_id)
        self.access.authorize(credential, "lot:read", lot["project_id"], mutation=False)
        return self._told(lot, name)

    def _told(self, lot: Record, name: str) -> Record:
        project = lot["project_id"]
        with self.uow() as store:
            sha256 = store.photograph(lot["id"], name)
            if sha256 is None:
                raise LotError("lot_not_found")
            rows, choices = store.same(project, sha256), store.choices(project, sha256)
            keys = [(r["lot_id"], r["photo"]) for r in rows]
            made, decided = store.made(keys), store.decided(keys)
        missing = self._missing(rows)
        results = [_result(r, missing.get(r["lot_id"], True)) for r in rows]
        last = choices[-1] if choices else None
        picked, why = current.best(results, _key(last), self.same_within_m)
        told = [
            {**row["facts"], "lot_id": one.lot_id, "lot_name": row["lot_name"],
             "ended_at": one.ended_at, "photo": one.photo, "standing": one.standing,
             "missing": one.missing, "is_current": one is picked}
            for row, one in zip(rows, results, strict=True)
        ]  # fmt: skip
        ground = next((t["ground"] for t in told if t["is_current"]), None)
        for one in told:
            one["from_current_m"] = None if one["is_current"] else (
                current.apart(one["ground"], ground))  # fmt: skip
        names = {r["lot_id"]: r["lot_name"] for r in rows}
        return {"why": why, "results": told, "choice": last if last and last["lot_id"] in names
                else None, "history": _history(made, decided, choices, names)}  # fmt: skip

    def choose(self, credential: Any, lot_id: UUID, key: str, given: Mapping[str, Any]) -> Record:
        """`given`: photo, chosen (false: back to the rule) and `seen`."""
        lot = self._lot(credential, lot_id)
        project = lot["project_id"]
        actor = self.access.authorize(credential, "lot:review", project, mutation=True)
        name = str(given["photo"])
        payload = {"lot": str(lot_id), **{k: given[k] for k in ("photo", "chosen", "seen")}}
        with self.uow() as store:
            sha256 = store.photograph(lot_id, name)
            if sha256 is None:
                raise LotError("lot_not_found")
            store.one_at_a_time(project, sha256)
            if store.replay(CHOOSE, actor, key, payload) is None:
                rows, before = store.same(project, sha256), store.choices(project, sha256)
                names = {r["lot_id"] for r in rows}
                last = before[-1] if before and before[-1]["lot_id"] in names else None
                current.same(given["seen"], last)
                current.choosable([_result(r, False) for r in rows], (lot_id, name))
                store.choose(
                    {"project_id": project, "photograph_sha256": sha256, "lot_id": lot_id,
                     "photo": name, "chosen": given["chosen"], "decided_by": actor,
                     "person": self.person(actor)}
                )  # fmt: skip
                store.remember(CHOOSE, actor, key, payload, lot_id)
        return self._told(lot, name)
