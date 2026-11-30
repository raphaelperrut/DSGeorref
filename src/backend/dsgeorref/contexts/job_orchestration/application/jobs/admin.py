"""Authorized instance administration of BC-010 (EPIC-019, EPIC-068, EPIC-069).

The Resource Governor, the project quotas, the scheduler metrics and the scheduler bundles
(EPIC-104) belong to the machine,
not to a project: only administrator accounts read or change them, through instance
actions decided by BC-002 (`admin_governor:read`, `project_quota:update`).
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from .quotas import Quotas
from .surface import Authorizer

Record = dict[str, Any]


class AdminSurface:
    def __init__(
        self,
        access: Authorizer,
        governor: Callable[[], Record] | None = None,
        quotas: Quotas | None = None,
        metrics: Callable[[], Record] | None = None,
        slos: Callable[[], Record] | None = None,
        bundle: Callable[[UUID], Record] | None = None,
    ) -> None:
        self.access, self.governor_state, self.quotas = access, governor, quotas
        self.metrics_source, self.slos_source, self.bundle_source = metrics, slos, bundle

    def governor(self, credential: Any) -> Record:
        """EPIC-019: the Resource Governor of the machine."""
        self.access.authorize_instance(credential, "admin_governor:read")
        return _available(self.governor_state)()

    def metrics(self, credential: Any) -> Record:
        """EPIC-069: the scheduler's aggregated metrics, with labels from closed sets only."""
        self.access.authorize_instance(credential, "admin_governor:read")
        return _available(self.metrics_source)()

    def slos(self, credential: Any) -> Record:
        """EPIC-069: the scheduler's SLOs per class and what violates them now."""
        self.access.authorize_instance(credential, "admin_governor:read")
        return _available(self.slos_source)()

    def scheduler_bundle(self, credential: Any, job_id: UUID) -> Record:
        """EPIC-104: a job's scheduler decisions, redacted and signed (ADR-061). It shows
        other projects' waiting stages under pseudonyms: administrators only."""
        self.access.authorize_instance(credential, "admin_governor:read")
        return _available(self.bundle_source)(job_id)

    def quota(self, credential: Any, project: UUID) -> Record:
        """EPIC-068: a project's quota and its latest changes."""
        self.access.authorize_instance(credential, "admin_governor:read")
        return _available(self.quotas).get(project)

    def set_quota(
        self,
        credential: Any,
        project: UUID,
        share: float | None,
        max_stages: int | None,
        key: str,
    ) -> Record:
        """EPIC-068: only an administrator sets a project's quota (decision 4 of #232)."""
        actor = self.access.authorize_instance(credential, "project_quota:update", mutation=True)
        return _available(self.quotas).set(actor, project, share, max_stages, key)


def _available[Port](port: Port | None) -> Port:
    if port is None:
        raise JobError("authority_unavailable")
    return port
