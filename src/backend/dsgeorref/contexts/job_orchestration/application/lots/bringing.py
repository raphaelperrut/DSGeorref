"""A lot that was made outside the server enters its history, already finished (ADR-091)."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError, LotRequest

from .ports import LotUnitOfWork, Record


def free(uow: LotUnitOfWork, project: UUID, given: Mapping[str, Any], output: str) -> None:
    """Refused before anything is written: a value that no lot has, a folder that is already a
    lot, or a name that is taken."""
    name = LotRequest.parse({**given, "folder_entry": "-"}).name
    with uow() as store:
        if store.at(output) is not None:
            raise LotError("transition_not_allowed")
        if name in {lot["name"] for lot in store.of_project(project)}:
            raise LotError("duplicate")


def enter(
    uow: LotUnitOfWork, lot_id: UUID, project: UUID, actor: UUID, given: Mapping[str, Any]
) -> Record:
    """`given`: what a person would say of a new lot, and `photos_path`, `photos`, `output_path`,
    `positioned`, `delivered` and `ended_at`. It never waits, runs, nor tells how long it took."""
    asked = LotRequest.parse({**given, "folder_entry": "-"})
    ended: datetime = given["ended_at"]
    same = ("photos_path", "photos", "output_path", "positioned", "delivered")
    with uow() as store:
        now = store.now()
        return store.insert(
            {
                **{name: given[name] for name in same},
                "id": lot_id,
                "project_id": project,
                "name": asked.name,
                "gsd_m": asked.gsd_m,
                "decade": asked.decade,
                "photo_type": asked.photo_type,
                "region_sheets": [],
                "created_by": actor,
                "created_at": now,
                "updated_at": now,
                "finished_at": ended,
                "state": "succeeded",
                "arrival": store.next_arrival(),
                "revision": 1,
            }
        )
