"""Checkpoints of the running attempt (EPIC-016, EPIC-066, ADR-038, REQ-BEX-006).

The Engine mixes this in. A checkpoint is written only by the running attempt of its unit,
under the lease, and is bound to the unit spec. Its compatibility digest is not chosen by
the handler: the server derives it from the declared manifest (domain/jobs/checkpoints.py)
and stores the canonical text beside it, so PostgreSQL can check one against the other.
The handler also gives the SHA-256 of the checkpoint content, which the Runner compares
before any reuse. Rows written before jobs_v13 have no manifest and are never reused.

Every restore leaves evidence (Lote 2, jobs_v14). `checkpoint` records `none`,
`incompatible` and `released` itself, in the transaction that looked; when it finds a
compatible candidate, the Runner reads the content outside any transaction and records the
outcome with `checkpoint_decided`, which records `released` instead if the checkpoint was
released in between.

Lifecycle (Lote 3, jobs_v15): saving a checkpoint releases the unit's older ones
(`superseded`); `release_checkpoints`, on the recover beat, releases those of closed units,
of jobs terminal past the retention, and those written before jobs_v13. Every release is a
CheckpointReleased job event {checkpointId, unitId, ref, reason}, for BC-013, which owns the
content: BC-010 never deletes it.
"""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import (
    canonical,
    check_manifest,
    compat_digest,
    mismatch,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JobError,
    check_digest,
    check_ref,
)

from . import transitions as tx

if TYPE_CHECKING:
    from .engine import EngineStore, Lease, UnitOfWork

Record = dict[str, Any]
# What the Runner may record about a candidate it read (the rest the Engine records).
VERIFIED = frozenset({"reused", "digest_mismatch", "unverified"})


class Checkpointing:
    uow: "UnitOfWork"
    checkpoint_retention: int
    _fenced: Callable[["EngineStore", "Lease"], tuple[Record, Record, datetime]]

    def save_checkpoint(self, lease: "Lease", manifest: Any, ref: str, content: str) -> None:
        """Record a resumable point of the running attempt (fenced, append-only)."""
        text = canonical(check_manifest(manifest))
        ref, content = check_ref(ref), check_digest(content)
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            saved = store.new_id()
            store.insert(
                "checkpoints",
                {
                    "id": saved,
                    "work_unit_id": unit["id"],
                    "attempt_id": lease.attempt_id,
                    "spec_digest": unit["spec_digest"],
                    "compat_digest": compat_digest(text),
                    "ref": ref,
                    "created_at": now,
                    "manifest": text,
                    "content_digest": content,
                },
            )
            for older in store.unreleased(unit["id"], saved):
                _release(store, job["id"], older, "superseded", now)

    def checkpoint(self, lease: "Lease", manifest: Any) -> Record | None:
        """The latest compatible checkpoint ({id, ref, content_digest, compat_digest}) to
        verify, or None after recording why there is none."""
        declared = check_manifest(manifest)
        compat = compat_digest(canonical(declared))
        with self.uow() as store:
            _job, unit, now = self._fenced(store, lease)
            row = store.latest_checkpoint(unit["id"], unit["spec_digest"], compat)
            if row is not None and not row["released"]:
                return {"compat_digest": compat, **{k: row[k] for k in _FOUND}}
            if row is not None:
                _decide(store, lease, now, compat, row, "released", [])
                return None
            latest = store.latest_declared(unit["id"], unit["spec_digest"])
            fields = [] if latest is None else _differences(declared, latest["manifest"])
            outcome = "none" if latest is None else "incompatible"
            _decide(store, lease, now, compat, latest, outcome, fields)
        return None

    def checkpoint_decided(self, lease: "Lease", found: Record, outcome: str) -> str:
        """Record what the Runner concluded about a candidate `checkpoint` returned, and
        return what was recorded: `released` if it was released since."""
        if outcome not in VERIFIED:
            raise JobError("invalid_input")
        with self.uow() as store:
            _job, _unit, now = self._fenced(store, lease)
            if store.get("checkpoint_releases", {"checkpoint_id": found["id"]}) is not None:
                outcome = "released"
            _decide(store, lease, now, found["compat_digest"], found, outcome, [])
        return outcome

    def release_checkpoints(self, limit: int = 100) -> int:
        """Release up to `limit` checkpoints no longer needed; how many were released."""
        released = 0
        with self.uow() as store:
            now = store.now()
            before = now - timedelta(seconds=self.checkpoint_retention)
            for row in store.releasable(before, limit):
                tx.locked_job(store, row["job_id"])
                released += _release(store, row["job_id"], row, row["reason"], now)
        return released


_FOUND = ("id", "ref", "content_digest")


def _release(
    store: "EngineStore", job_id: Any, checkpoint: Record, reason: str, now: datetime
) -> bool:
    """Release once, under the job lock; the event goes out only with the first release."""
    if not store.release(checkpoint["id"], reason, now):
        return False
    payload = {
        "checkpointId": str(checkpoint["id"]),
        "unitId": str(checkpoint["work_unit_id"]),
        "ref": checkpoint["ref"],
        "reason": reason,
    }
    tx.event(store, job_id, "CheckpointReleased", payload, now)
    return True


def _differences(declared: Record, stored: str) -> list[str]:
    try:
        return mismatch(declared, check_manifest(json.loads(stored)))
    except (JobError, ValueError):
        return ["manifest"]  # unreadable: it cannot match anything declared now


def _decide(
    store: "EngineStore",
    lease: "Lease",
    now: datetime,
    compat: str,
    checkpoint: Record | None,
    outcome: str,
    fields: list[str],
) -> None:
    store.insert(
        "checkpoint_decisions",
        {
            "id": store.new_id(),
            "attempt_id": lease.attempt_id,
            "work_unit_id": lease.unit_id,
            "checkpoint_id": None if checkpoint is None else checkpoint["id"],
            "compat_digest": compat,
            "outcome": outcome,
            "mismatch": fields,
            "decided_at": now,
        },
    )
