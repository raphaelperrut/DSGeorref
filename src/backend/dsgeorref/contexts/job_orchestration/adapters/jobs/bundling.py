"""The scheduler bundle of a job, signed (EPIC-104 Lote 4, REQ-SRP-004, ADR-061).

Built on demand for an administrator and never stored: so there is nothing to retain here;
keeping bundles, and their retention, belongs to BC-013 (EPIC-073). The bundle carries the
profiles its snapshots name when this version has them.
"""

import os
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.domain.jobs.bundle import (
    MAX_SNAPSHOTS,
    assemble,
    pseudonym,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref
from psycopg.rows import dict_row

from .runtime import contract_document, resource_document
from .signing import sign, signer_from

JOB = "SELECT *, clock_timestamp() AS now FROM jobs.jobs WHERE id = %s"
SNAPSHOTS = """SELECT snapshot FROM jobs.scheduler_decisions WHERE job_id = %s
 ORDER BY decided_at, id LIMIT %s"""
Record = dict[str, Any]


def profile_documents() -> list[Record]:
    """This version's profiles, as a bundle carries them."""
    contract = contract_document()
    return [
        {"kind": "resource", "document": resource_document()},
        {"kind": "retry", "document": {"version": contract["version"], "retry": contract["retry"]}},
    ]


def build_bundle_source(dsn: str, env: Mapping[str, str] | None = None) -> Callable[[UUID], Record]:
    def bundle(job_id: UUID) -> Record:
        key = signer_from(os.environ if env is None else env)
        if key is None:
            raise JobError("signing_unavailable")  # ADR-061: no bundle leaves unsigned
        with psycopg.connect(dsn, row_factory=dict_row) as connection:
            job = connection.execute(JOB, (job_id,)).fetchone()
            if job is None:
                raise JobError("job_not_found")
            rows = connection.execute(SNAPSHOTS, (job_id, MAX_SNAPSHOTS + 1)).fetchall()
        snapshots = [row["snapshot"] for row in rows]
        named = {
            ref["digest"]
            for snapshot in snapshots
            for ref in snapshot.get("profiles", {}).values()
            if isinstance(ref, Mapping)
        }
        carried = [p for p in profile_documents() if profile_ref(p["document"])["digest"] in named]
        document = assemble(job, snapshots, carried, pseudonym(os.urandom(32)), job["now"])
        return sign(document, key)

    return bundle
