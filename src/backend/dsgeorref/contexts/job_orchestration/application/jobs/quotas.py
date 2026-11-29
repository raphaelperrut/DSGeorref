"""EPIC-068 Lote 3: an administrator's quota on a project (decision 4 of #232, REQ-SCH-004).

A quota has a share cap, never above the global project share, and a maximum of concurrent
non-interactive stages; a null limit is the global policy. The Resource Governor applies
it at admission (fairness.py). Every change is appended to `project_quota_changes`, which
the database keeps append-only, and setting the limits a project already has is refused.

BC-010 does not own projects: a quota is keyed by the project id the administrator gives.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from .requests import checked_key, idempotent

Record = dict[str, Any]
MAX_STAGES = 1024
CHANGES_SHOWN = 20  # the latest changes GET /admin/projects/{projectId}/quota shows


class QuotaStore(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def insert(self, table: str, record: Record) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...
    def quota_changes(self, project_id: UUID, limit: int) -> list[Record]: ...


def _number(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


class Quotas:
    def __init__(
        self, uow: Callable[[], AbstractContextManager[QuotaStore]], profile: ResourceProfile
    ) -> None:
        self.uow, self.global_share = uow, profile.fairness.project_share

    def get(self, project_id: UUID) -> Record:
        with self.uow() as store:
            return self._read(store, project_id)

    def set(
        self,
        actor: UUID,
        project_id: UUID,
        share: float | None,
        max_stages: int | None,
        key: str,
    ) -> Record:
        self._validate(share, max_stages)
        request = {"project": str(project_id), "share": share, "maxStages": max_stages}
        return idempotent(
            self.uow,
            "put_admin_projects_projectid_quota",
            actor,
            checked_key(key),
            request,
            lambda store: self._set(store, actor, project_id, share, max_stages),
            self._read,
            outcome="project_id",
        )

    def _validate(self, share: float | None, max_stages: int | None) -> None:
        if share is not None and (
            isinstance(share, bool)
            or not isinstance(share, int | float)
            or not 0 < share <= self.global_share
        ):
            raise JobError("invalid_input")  # a quota never grants more than the global share
        if max_stages is not None and (
            isinstance(max_stages, bool)
            or not isinstance(max_stages, int)
            or not 1 <= max_stages <= MAX_STAGES
        ):
            raise JobError("invalid_input")

    def _set(
        self,
        store: QuotaStore,
        actor: UUID,
        project_id: UUID,
        share: float | None,
        max_stages: int | None,
    ) -> Record:
        now, key = store.now(), {"project_id": project_id}
        current = store.get("project_quotas", key, lock=True)
        before = (None, None) if current is None else (current["share"], current["max_stages"])
        if (_number(before[0]), before[1]) == (share, max_stages):
            raise JobError("transition_not_allowed")  # nothing would change
        revision = 1 if current is None else current["revision"] + 1
        limits = {"share": share, "max_stages": max_stages, "updated_by": actor, "updated_at": now}
        if current is None:
            store.insert("project_quotas", {**key, **limits, "revision": revision})
        else:
            store.update(
                "project_quotas",
                {**key, "revision": current["revision"]},
                limits | {"revision": revision},
            )
        store.insert(
            "project_quota_changes",
            {
                "id": store.new_id(),
                "project_id": project_id,
                "revision": revision,
                "share_from": before[0],
                "share_to": share,
                "max_stages_from": before[1],
                "max_stages_to": max_stages,
                "actor": actor,
                "changed_at": now,
            },
        )
        return self._read(store, project_id)

    def _read(self, store: QuotaStore, project_id: Any) -> Record:
        row = store.get("project_quotas", {"project_id": project_id})
        changes = store.quota_changes(project_id, CHANGES_SHOWN)
        return {
            "project_id": project_id,
            "share": None if row is None else _number(row["share"]),
            "max_stages": None if row is None else row["max_stages"],
            "revision": 0 if row is None else row["revision"],
            "updated_at": None if row is None else row["updated_at"],
            "global_share": self.global_share,
            "changes": changes,
        }
