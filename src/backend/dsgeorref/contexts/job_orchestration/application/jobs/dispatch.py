"""Outbox dispatcher (REQ-WORKER-007, REQ-DBSCHEMA-009).

No lock is held while the transport is called (lock-and-queue policy: no network I/O
while a lock is held): the row is read, published with broker confirmation, and only
then marked published in a short transaction. If the transport fails, the row stays
unpublished and is offered again: delivery is at least once, and consumers deduplicate
(job events by event_id, tasks by claim). Two dispatchers may both publish a row.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

Record = dict[str, Any]
Publish = Callable[[str, dict[str, Any]], None]


class OutboxStore(Protocol):
    def now(self) -> datetime: ...
    def next_outbox(self, now: datetime, skip: list[UUID]) -> Record | None: ...
    def mark_published(self, outbox_id: UUID, now: datetime) -> bool: ...


class Dispatcher:
    def __init__(
        self, uow: Callable[[], AbstractContextManager[OutboxStore]], publish: Publish
    ) -> None:
        self.uow, self.publish = uow, publish

    def run_once(self, batch: int = 100) -> int:
        sent, seen = 0, list[UUID]()
        for _ in range(batch):
            with self.uow() as store:
                row = store.next_outbox(store.now(), seen)
            if row is None:
                break
            seen.append(row["id"])
            self.publish(row["kind"], row["payload"])
            with self.uow() as store:
                store.mark_published(row["id"], store.now())
            sent += 1
        return sent
