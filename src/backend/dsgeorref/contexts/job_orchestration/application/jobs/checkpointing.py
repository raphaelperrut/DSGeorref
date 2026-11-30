"""Checkpoints of the running attempt (EPIC-016, EPIC-066, ADR-038, REQ-BEX-006).

The Engine mixes this in. A checkpoint is written only by the running attempt of its unit,
under the lease, and is bound to the unit spec. Its compatibility digest is not chosen by
the handler: the server derives it from the declared manifest (domain/jobs/checkpoints.py)
and stores the canonical text beside it, so PostgreSQL can check one against the other.
The handler also gives the SHA-256 of the checkpoint content, which the Runner compares
before any reuse. Rows written before jobs_v13 have no manifest and are never reused.

Every restore leaves evidence (Lote 2, jobs_v14). `checkpoint` records `none` and
`incompatible` itself, in the transaction that looked; when it finds a compatible
candidate, the Runner reads the content outside any transaction and records the outcome
with `checkpoint_decided`.
"""

import json
from collections.abc import Callable
from datetime import datetime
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

if TYPE_CHECKING:
    from .engine import EngineStore, Lease, UnitOfWork

Record = dict[str, Any]
# What the Runner may record about a candidate it read (the rest the Engine records).
VERIFIED = frozenset({"reused", "digest_mismatch", "unverified"})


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
        """The latest compatible checkpoint ({id, ref, content_digest, compat_digest}) to
        verify, or None after recording why there is none."""
        declared = check_manifest(manifest)
        compat = compat_digest(canonical(declared))
        with self.uow() as store:
            _job, unit, now = self._fenced(store, lease)
            row = store.latest_checkpoint(unit["id"], unit["spec_digest"], compat)
            if row is not None:
                return {"compat_digest": compat, **{k: row[k] for k in _FOUND}}
            latest = store.latest_declared(unit["id"], unit["spec_digest"])
            fields = [] if latest is None else _differences(declared, latest["manifest"])
            outcome = "none" if latest is None else "incompatible"
            _decide(store, lease, now, compat, latest, outcome, fields)
        return None

    def checkpoint_decided(self, lease: "Lease", found: Record, outcome: str) -> None:
        """Record what the Runner concluded about a candidate `checkpoint` returned."""
        if outcome not in VERIFIED:
            raise JobError("invalid_input")
        with self.uow() as store:
            _job, _unit, now = self._fenced(store, lease)
            _decide(store, lease, now, found["compat_digest"], found, outcome, [])


_FOUND = ("id", "ref", "content_digest")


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
