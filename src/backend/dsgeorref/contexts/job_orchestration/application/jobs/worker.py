"""One execution core for the direct runner and the Celery worker (EPIC-015 Lote 2).

REQ-TOP-001: both modes go through `Worker`, which wraps the same `Engine` and `Runner`;
only how a unit is found differs (polling PostgreSQL or a delivered TaskEnvelope).
REQ-WORKER-010: while BC-002 reports an active drain no new unit is admitted, and
`DrainReconciler` moves the drain forward once no unit is running. BC-002 remains the
only drain authority; an unreachable authority counts as draining (fail closed).
"""

import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    RESOURCE_CLASSES,
    JobError,
    check_envelope,
)

from .runner import Runner

LOG = logging.getLogger("dsgeorref.jobs.worker")


class DrainAuthority(Protocol):
    """BC-002 drain operations seen from BC-010 (`DrainReports`)."""

    def active(self) -> dict[str, str] | None: ...
    def transition(self, drain_id: UUID, target: str) -> dict[str, str]: ...


class RunningStore(Protocol):
    def now(self) -> datetime: ...
    def running_units(self) -> int: ...


def admission_open(drain: DrainAuthority) -> bool:
    try:
        return drain.active() is None
    except Exception:  # any failure of the authority closes admission
        LOG.warning("drain authority unavailable; admission closed")
        return False


class Worker:
    """Admission, validation and execution shared by both modes."""

    def __init__(self, runner: Runner, drain: DrainAuthority) -> None:
        self.runner, self.drain = runner, drain

    def deliver(self, envelope: Any) -> str:
        """Worker mode. Returns ran, duplicate, draining or invalid.

        `invalid` means the message must be rejected without requeue (quarantine);
        every other outcome is acknowledged, since PostgreSQL keeps the unit.
        """
        try:
            message = check_envelope(envelope)
        except JobError:
            LOG.warning("invalid task message quarantined")
            return "invalid"
        if not admission_open(self.drain):
            # Not claimed: the unit stays pending and recover() offers it again later.
            return "draining"
        lease = self.runner.engine.claim(message)
        if lease is None:
            return "duplicate"
        self.runner.execute(lease)
        return "ran"

    def poll(self, classes: Sequence[str] = tuple(RESOURCE_CLASSES)) -> bool:
        """Direct mode: run one ready unit; False when idle or draining."""
        return admission_open(self.drain) and self.runner.run_once(classes)

    def ready(self) -> dict[str, bool]:
        """Readiness for health checks: admission state and database reachability."""
        open_ = admission_open(self.drain)
        try:
            self.runner.engine.recover(limit=0)  # one round trip, no rows touched
            database = True
        except Exception:  # readiness reports, never raises
            database = False
        return {"ready": open_ and database, "admission": open_, "database": database}


class DrainReconciler:
    """Report draining, then drained when nothing runs, or failed after the deadline."""

    def __init__(
        self,
        drain: DrainAuthority,
        uow: Callable[[], AbstractContextManager[RunningStore]],
    ) -> None:
        self.drain, self.uow = drain, uow

    def reconcile(self) -> str | None:
        current = self.drain.active()
        if current is None:
            return None
        operation = UUID(current["operationId"])
        if current["state"] == "accepted":
            current = self.drain.transition(operation, "draining")
        with self.uow() as store:
            running, now = store.running_units(), store.now()
        if running == 0:
            return self.drain.transition(operation, "drained")["state"]
        if now >= datetime.fromisoformat(current["deadline"]):
            return self.drain.transition(operation, "failed")["state"]
        return current["state"]
