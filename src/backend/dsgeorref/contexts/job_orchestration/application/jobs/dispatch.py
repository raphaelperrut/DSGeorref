"""Outbox dispatcher (REQ-WORKER-007, REQ-DBSCHEMA-009).

One row per transaction: the row is locked with SKIP LOCKED, handed to the transport
and marked published in the same transaction. If the transport fails, the transaction
rolls back and the row is offered again: delivery is at least once, and consumers
deduplicate (job events by event_id, tasks by claim).
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol

Record = dict[str, Any]
Publish = Callable[[str, dict[str, Any]], None]


class OutboxStore(Protocol):
    def now(self) -> datetime: ...
    def next_outbox(self, now: datetime) -> Record | None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...


class Dispatcher:
    def __init__(
        self, uow: Callable[[], AbstractContextManager[OutboxStore]], publish: Publish
    ) -> None:
        self.uow, self.publish = uow, publish

    def run_once(self, batch: int = 100) -> int:
        sent = 0
        for _ in range(batch):
            with self.uow() as store:
                now = store.now()
                row = store.next_outbox(now)
                if row is None:
                    break
                self.publish(row["kind"], row["payload"])
                store.update("outbox", {"id": row["id"]}, {"published_at": now})
            sent += 1
        return sent
