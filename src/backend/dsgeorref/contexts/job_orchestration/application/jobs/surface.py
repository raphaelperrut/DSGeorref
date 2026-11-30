"""Authorized job operations for the HTTP surface (EPIC-017 Lote 1, #202; EPIC-018/019 Lote 3).

The instance administration (governor, quotas, metrics) is in admin.py (EPIC-069).

The job services receive an actor that is already authorized (#173). Here every call
is decided by BC-002 on the project of the job, through the `Authorizer` port: the caller
is authenticated first (unauthorized), then the job is read (absent: `job_not_found`),
then the caller's role on its project decides (forbidden).
Commands keep the persistent idempotency of `Jobs` (REQ-RUN-007).
"""

from collections.abc import Callable, Iterable
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.diagnosis import PERMISSIONS
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from .service import MAX_PAGE, Jobs
from .stream import Source

Record = dict[str, Any]


class Authorizer(Protocol):
    def authorize(
        self, credential: Any, operation: str, project: UUID, *, mutation: bool
    ) -> UUID: ...
    def authorize_instance(
        self, credential: Any, operation: str, *, mutation: bool = False
    ) -> UUID: ...
    def authenticate(self, credential: Any) -> UUID: ...
    def permitted(
        self, credential: Any, project: UUID, actions: Iterable[str]
    ) -> frozenset[str]: ...


class JobSurface:
    def __init__(
        self,
        jobs: Jobs,
        access: Authorizer,
        progress: Callable[[UUID], Record] | None = None,
        diagnosis: Callable[[UUID, frozenset[str]], Record] | None = None,
    ) -> None:
        self.jobs, self.access = jobs, access
        self.progress_of, self.diagnosis_of = progress, diagnosis

    def diagnose(self, credential: Any, job_id: UUID) -> Record:
        """EPIC-069: why the job does not progress and the safe actions the caller's role
        permits on it now; whoever reads the job reads its diagnosis."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job:read", job["project_id"], mutation=False)
        if self.diagnosis_of is None:
            raise JobError("authority_unavailable")
        permitted = self.access.permitted(credential, job["project_id"], PERMISSIONS)
        return self.diagnosis_of(job_id, permitted)

    def progress(self, credential: Any, job_id: UUID) -> Record:
        """EPIC-069: the job's progress per stage and its ETA, for whoever reads the job."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job:read", job["project_id"], mutation=False)
        if self.progress_of is None:
            raise JobError("authority_unavailable")
        return self.progress_of(job_id)

    def create(self, credential: Any, project: UUID, key: str, plan_id: UUID, mode: str) -> Record:
        actor = self.access.authorize(credential, "job:create", project, mutation=True)
        return self.jobs.create(actor, project, key, plan_id, mode)

    def get(self, credential: Any, job_id: UUID) -> Record:
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job:read", job["project_id"], mutation=False)
        return job

    def cancel(self, credential: Any, job_id: UUID, key: str) -> Record:
        actor = self._actor(credential, "job:cancel", job_id)
        return self.jobs.request_cancel(actor, job_id, key)

    def resume(self, credential: Any, job_id: UUID, key: str) -> Record:
        actor = self._actor(credential, "job:resume", job_id)
        return self.jobs.resume(actor, job_id, key)

    def pause(self, credential: Any, job_id: UUID, key: str) -> Record:
        actor = self._actor(credential, "job:pause", job_id)
        return self.jobs.pause(actor, job_id, key)

    def items(
        self, credential: Any, job_id: UUID, start: int, limit: int
    ) -> tuple[list[Record], int | None]:
        """Images from `start`, at most MAX_PAGE of them whatever larger `limit` was asked."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job_item:list", job["project_id"], mutation=False)
        return self.jobs.items(job_id, start, min(limit, MAX_PAGE))

    def cancel_item(self, credential: Any, job_id: UUID, item_id: UUID, key: str) -> Record:
        """The image after the request, so the transport can tell if it ended at once."""
        actor = self._actor(credential, "job_item:cancel", job_id)
        self.jobs.cancel_item(actor, job_id, item_id, key)
        return self.jobs.item(job_id, item_id)

    def set_priority(self, credential: Any, job_id: UUID, priority: str, key: str) -> Record:
        """EPIC-068: only an administrator sets a job's priority (decision 1 of #232). The
        caller is authorized before the job is read, so a non-administrator learns nothing
        about job ids."""
        actor = self.access.authorize_instance(credential, "job_priority:update", mutation=True)
        self.jobs.set_priority(actor, job_id, priority, key)
        return self.jobs.get(job_id)

    def pause_item(self, credential: Any, job_id: UUID, item_id: UUID, key: str) -> Record:
        """EPIC-067: whoever may pause the job may pause one of its images (job:pause)."""
        actor = self._actor(credential, "job:pause", job_id)
        self.jobs.pause_item(actor, job_id, item_id, key)
        return self.jobs.item(job_id, item_id)

    def resume_item(self, credential: Any, job_id: UUID, item_id: UUID, key: str) -> Record:
        actor = self._actor(credential, "job:resume", job_id)
        self.jobs.resume_item(actor, job_id, item_id, key)
        return self.jobs.item(job_id, item_id)

    def attempts(
        self, credential: Any, job_id: UUID, start: int, limit: int
    ) -> tuple[list[Record], int | None]:
        """EPIC-069: the job's attempts by start time, its timeline; whoever follows its
        events may read it (job_event:list). At most MAX_PAGE whatever larger was asked."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job_event:list", job["project_id"], mutation=False)
        return self.jobs.attempts(job_id, start, min(limit, MAX_PAGE))

    def events(self, credential: Any, job_id: UUID, after: int, limit: int) -> list[Record]:
        """Events after `after`, at most MAX_PAGE of them whatever larger `limit` was asked."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job_event:list", job["project_id"], mutation=False)
        return self.jobs.events(job_id, after, min(limit, MAX_PAGE))

    def follow(self, credential: Any, job_id: UUID) -> Source:
        """Authorize once and return what a stream reads: `after -> (job state, events)`.

        Each read is one transaction: the job state, then the events (Jobs.page)."""
        job = self._job(credential, job_id)
        self.access.authorize(credential, "job_event:list", job["project_id"], mutation=False)

        def source(after: int) -> tuple[str, list[Record]]:
            return self.jobs.page(job_id, after, MAX_PAGE)

        return source

    def _job(self, credential: Any, job_id: UUID) -> Record:
        """The caller is authenticated before the job is read, so an unknown job id
        tells nothing to an unauthenticated caller (EPIC-020 finding, #179)."""
        self.access.authenticate(credential)
        return self.jobs.get(job_id)

    def _actor(self, credential: Any, operation: str, job_id: UUID) -> UUID:
        job = self._job(credential, job_id)
        return self.access.authorize(credential, operation, job["project_id"], mutation=True)
