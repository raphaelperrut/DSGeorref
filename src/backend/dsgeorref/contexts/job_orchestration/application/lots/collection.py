"""Every lot that ended: searched, page by page, and as a list to take away (EPIC-037, ADR-089).

The administrator sees the lots of every project, with their address, and the photos only of the
projects that are open to them. The database answers; no image is read.
"""

import base64
import binascii
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.job_orchestration.domain.lots.searching import Search, search

from .keeping import LotKeeper
from .ports import LotAuthorizer, LotUnitOfWork, Project, Record
from .results import reviewed

HISTORY, EVERY_LOT, CHANGE = "lot_history:read", "lot_history:read_all", "lot:create"
MOST, AT_ONCE = 100, 50


def _cursor(lot: Record) -> str:
    return base64.urlsafe_b64encode(
        f"{lot['finished_at'].isoformat()} {lot['id']}".encode()
    ).decode()


def _after(cursor: str | None) -> tuple[datetime, UUID] | None:
    if cursor is None:
        return None
    try:
        when, lot = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii").split(" ")
        found = datetime.fromisoformat(when), UUID(lot)
    except (binascii.Error, ValueError):
        raise LotError("invalid_input", "cursor") from None
    if found[0].tzinfo is None:
        raise LotError("invalid_input", "cursor")
    return found


@dataclass(frozen=True)
class LotCollection:
    uow: LotUnitOfWork
    access: LotAuthorizer
    names: Callable[[Sequence[UUID]], Mapping[UUID, str]]
    keeper: LotKeeper

    def _projects(self, credential: Any) -> list[Project]:
        self.access.authorize(credential, HISTORY, None, mutation=False)
        with self.uow() as store:
            every = store.finished_projects()
        may = {p: self.access.permitted(credential, p, ["lot:read", EVERY_LOT, CHANGE])
               for p in every}  # fmt: skip
        seen = [p for p in every if may[p] & {"lot:read", EVERY_LOT}]
        names = self.names(sorted(seen))
        return [Project(p, names.get(p, ""), "lot:read" in may[p], CHANGE in may[p]) for p in seen]

    def _page(
        self, seen: Sequence[Project], asked: Search | None, after: Any, limit: int
    ) -> list[Record]:
        with self.uow() as store:
            lots = store.search(seen, asked, after, limit)
        kept, of = self.keeper.of(lots), {p.id: p for p in seen}
        return [
            {
                "lot": lot,
                "project": of[lot["project_id"]],
                "path": str(Path(lot["output_path"]) / "entrega"),
                **kept[lot["id"]],
            }
            for lot in lots
        ]

    def page(
        self, credential: Any, text: str | None, cursor: str | None, limit: int = AT_ONCE
    ) -> Record:
        """The last lot that ended first."""
        seen, asked, after = self._projects(credential), search(text), _after(cursor)
        if not 1 <= limit <= MOST:
            raise LotError("invalid_input", "limit")
        rows = self._page(seen, asked, after, limit + 1)
        with self.uow() as store:
            total = store.count(seen, asked)
        more = len(rows) > limit
        return {
            "lots": rows[:limit],
            "total": total,
            "next": _cursor(rows[limit - 1]["lot"]) if more else None,
        }

    def listed(self, credential: Any, text: str | None) -> Iterator[Record]:
        """The same lots, each with its photos as people left them; read as they are taken."""
        seen, asked = self._projects(credential), search(text)

        def every() -> Iterator[Record]:
            after = None
            while rows := self._page(seen, asked, after, AT_ONCE):
                yield from (row | {"photos": self._photos(row)} for row in rows)
                after = rows[-1]["lot"]["finished_at"], rows[-1]["lot"]["id"]

        return every()

    def _photos(self, row: Record) -> list[Record]:
        """`shape`: where each one is, or None."""
        if not row["project"].opens or row["found"] is None:
            return []
        with self.uow() as store:
            kept = store.kept_photos(row["lot"]["id"])
            decided = {r["photo"]: r for r in store.reviews(row["lot"]["id"])}
        photos = reviewed([k["facts"] for k in kept], decided)
        return [p | {"shape": k["shape"]} for p, k in zip(photos, kept, strict=True)]
