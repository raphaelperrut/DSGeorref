"""Checkpoints of the running attempt (EPIC-016, EPIC-066 Lote 1, ADR-038, REQ-BEX-006).

The Engine mixes this in. A checkpoint is written only by the running attempt of its unit,
under the lease, and is bound to the unit spec. Its compatibility digest is not chosen by
the handler: the server derives it from the declared manifest (domain/jobs/checkpoints.py)
and stores the canonical text beside it, so PostgreSQL can check one against the other.
The handler also gives the SHA-256 of the checkpoint content, which the Runner compares
before any reuse. Rows written before jobs_v13 have no manifest and are never reused.
"""

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import (
    canonical,
    check_manifest,
    compat_digest,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import check_digest, check_ref

if TYPE_CHECKING:
    from .engine import EngineStore, Lease, UnitOfWork

Record = dict[str, Any]
REUSED = ("ref", "content_digest")


class Checkpointing:
    uow: "UnitOfWork"
    _fenced: Callable[["EngineStore", "Lease"], tuple[Record, Record, datetime]]

    def save_checkpoint(self, lease: "Lease", manifest: Any, ref: str, content: str) -> None:
        """Record a resumable point of the running attempt (fenced, append-only)."""
        text = canonical(check_manifest(manifest))
        ref, content = check_ref(ref), check_digest(content)
        with self.uow() as store:
            _job, unit, now = self._fenced(store, lease)
            store.insert(
                "checkpoints",
                {
                    "id": store.new_id(),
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

    def checkpoint(self, lease: "Lease", manifest: Any) -> Record | None:
        """The latest checkpoint this attempt may reuse ({ref, content_digest}), or None."""
        compat = compat_digest(canonical(check_manifest(manifest)))
        with self.uow() as store:
            _job, unit, _now = self._fenced(store, lease)
            row = store.latest_checkpoint(unit["id"], unit["spec_digest"], compat)
        return None if row is None else {key: row[key] for key in REUSED}
